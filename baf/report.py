"""Build a Markdown BAF comparison from real-model JSONL runs."""
import argparse
from collections import Counter, defaultdict
import json
import math
from pathlib import Path
from statistics import median

from baf.runner import task_directories


def load(paths):
    pairs = defaultdict(lambda: defaultdict(list))
    for path in paths:
        for line in Path(path).read_text().splitlines():
            row = json.loads(line)
            if row["mode"] != "quality" or row["usage_source"] != "provider":
                raise ValueError(f"{path}: expected a live quality run")
            config = row["configuration"]
            pair = (config["model"], config["memory_turns"], config.get("system_suffix", ""))
            pairs[pair][row["task"]].append(row)
    if not pairs:
        raise ValueError("no run data")
    return pairs


def cell(rows, expected):
    if not rows:
        return "—"
    scores = [row for row in rows if row["status"] != "transport_error"]
    successful = sum(row["passed"] for row in scores)
    tokens = sum(u.get("total_tokens", 0) for row in rows for u in row["usage"])
    times = sorted(row["duration_ms"] / 1000 for row in scores)
    timing = f"{median(times):.2f}/{times[math.ceil(.95 * len(times)) - 1]:.2f} с" if times else "—"
    return f"{successful}/{len(scores)} из {expected} · {tokens} токенов · {timing}"


def check_complete(pairs, tasks, repeat):
    expected = Counter((task, attempt) for task in tasks for attempt in range(1, repeat + 1))
    fingerprints = defaultdict(set)
    for pair, by_task in pairs.items():
        actual = Counter()
        for task, rows in by_task.items():
            for row in rows:
                actual[task, row["repeat"]] += 1
                fingerprint = row.get("task_sha256")
                if not fingerprint:
                    raise ValueError(f"{pair[0]}: missing fingerprint for {task}")
                fingerprints[task].add(fingerprint)
        if actual != expected:
            raise ValueError(f"{pair[0]}: {sum((expected - actual).values())} missing and "
                             f"{sum((actual - expected).values())} extra or duplicate attempts")
    changed = sorted(task for task, values in fingerprints.items() if len(values) != 1)
    if changed:
        raise ValueError("fixture, checker or prompt changed for: " + ", ".join(changed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("files", nargs="+")
    parser.add_argument("--repeat", type=int, default=1, help="Expected attempts per task")
    parser.add_argument("--require-complete", action="store_true",
                        help="Require every attempt exactly once and compare task fingerprints")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    try:
        pairs = load(args.files)
        suites = {row.get("suite", "local") for by_task in pairs.values()
                  for rows in by_task.values() for row in rows}
        if len(suites) != 1 or not suites <= {"full", "local"}:
            raise ValueError("mixed or unknown quality suites")
        suite = suites.pop()
        tasks = [path.name for path in task_directories("quality", suite)]
        if args.require_complete:
            check_complete(pairs, tasks, args.repeat)
    except ValueError as error:
        parser.error(str(error))
    groups = sorted({task.split(".")[0] for task in tasks})
    print("Ячейка: успехи / оценённые попытки из запланированных · токены · медиана / p95.")
    print("Сбои транспорта учитываются отдельно. При одном замере p95 совпадает с медианой.\n")
    labels = [f"`{model}` (память {memory})" + (f" `{suffix}`" if suffix else "")
              for model, memory, suffix in pairs]
    print("| БАФ | " + " | ".join(labels) + " |")
    print("| --- |" + " --- |" * len(pairs))
    for group in groups:
        selected = [task for task in tasks if task.split(".")[0] == group]
        cells = [cell([row for task in selected for row in rows.get(task, [])],
                      len(selected) * args.repeat) for rows in pairs.values()]
        print(f"| {group} | " + " | ".join(cells) + " |")
    print("\nСбои транспорта:")
    for label, rows in zip(labels, pairs.values()):
        failures = [task for task in rows for row in rows[task] if row["status"] == "transport_error"]
        print(f"- {label} — {len(failures)}. " + ", ".join(failures))
    if suite == "full":
        print("\nСводка:")
        for label, by_task in zip(labels, pairs.values()):
            attempts = [row for rows in by_task.values() for row in rows]
            usages = [usage for row in attempts for usage in row["usage"]]
            tokens = sum(usage.get("total_tokens", 0) for usage in usages)
            duration = sum(row["duration_ms"] for row in attempts) / 1000
            cost = sum(usage.get("cost") or 0 for usage in usages)
            print(f"- {label} — {sum(row['passed'] for row in attempts)}/{len(attempts)} · "
                  f"{tokens} токенов · {duration:.1f} с · ${cost:.4f} по usage.")


if __name__ == "__main__":
    main()
