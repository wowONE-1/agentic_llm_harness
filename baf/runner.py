"""Run fixtures through the public gateway protocol; never score mock as LLM quality."""
import argparse
from base64 import b64encode
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
import time
import uuid

from baf.course_tasks import materialize
from client.cli import Client


def upload_fixture(client, path, data):
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        text = None
    result = client.tool("WriteFile", path=path, content="" if text is None else text)
    if result["status"] != "ok":
        raise RuntimeError(f"fixture upload: {path}: {result['status']}")
    if text is not None:
        return
    if len(data) > 262144:
        raise ValueError(f"fixture too large: {path}")
    script = "import base64, sys; open(sys.argv[1], 'ab').write(base64.b64decode(sys.argv[2]))"
    for offset in range(0, len(data), 48000):
        encoded = b64encode(data[offset:offset + 48000]).decode("ascii")
        result = client.tool("RunCommand", command=shlex.join(["python3", "-c", script, path, encoded]))
        if result["status"] != "ok":
            raise RuntimeError(f"fixture upload: {path}: {result['status']}")


def run_task(client, directory, mode):
    task = json.loads((directory / "task.yaml").read_text())  # JSON is valid YAML 1.2.
    config = client.call("connect")
    backend = {"smoke": "replay", "record": "record", "quality": "openrouter"}[mode]
    if config["backend"] != backend:
        raise ValueError(f"{mode} requires {backend}")
    start = time.monotonic()
    client.connect()
    try:
        fixture = directory / "fixture"
        for source in fixture_files(fixture):
            relative = source.relative_to(fixture)
            upload_fixture(client, relative.as_posix(), source.read_bytes())
        prompt = task["prompt"]
        rid = client.call("message", request_id=uuid.uuid4().hex, prompt=prompt)["run_id"]
        events = []
        try:
            final = client.watch(rid, timeout=task["timeout"], emit=lambda raw: events.append(json.loads(raw)))
        except TimeoutError:
            final = {"status": "timeout", "answer": "Task deadline exceeded"}
        spec = importlib.util.spec_from_file_location("checker", directory / "check.py")
        checker = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(checker)
        checked_files = {}
        def read(path):
            result = client.tool("ReadFile", path=path)
            checked_files[path] = result
            if result["status"] != "ok" or result.get("truncated"):
                raise AssertionError(f"cannot read complete {path}")
            return result["output"]
        try:
            passed = final["status"] == "ok"
            if passed and hasattr(checker, "check_command"):
                passed = checker.check_command(lambda cmd: client.tool("RunCommand", command=cmd))
            elif passed:
                passed = bool(checker.check(read))
        except (AssertionError, ValueError, KeyError):
            passed = False
        usage = [e["usage"] for e in events if e["type"] == "llm"]
        if mode == "smoke" and usage:
            config["model"] = usage[0]["recorded_model"]
        return dict(task=task["id"], mode=mode, configuration=config, passed=passed, status=final["status"],
                    failure=None if passed else {"answer": final["answer"], "files": checked_files},
                    duration_ms=round((time.monotonic() - start) * 1000),
                    usage=usage, usage_source="recording" if mode == "smoke" else "provider")
    finally:
        # If watch failed while a run is active, cancel and wait before deleting workdir.
        try:
            client.call("release")
        except Exception:
            client.call("cancel")
            client.watch(locals().get("rid"), timeout=90, emit=lambda _: None)
            client.call("release")


BAF_ROOT = Path(__file__).resolve().parent


def fixture_files(fixture):
    for source in sorted(fixture.rglob("*")):
        relative = source.relative_to(fixture)
        if not source.is_symlink() and source.is_file() and "__pycache__" not in relative.parts and source.name != ".DS_Store":
            yield source


def task_fingerprint(directory):
    digest = sha256()
    for path in (directory / "task.yaml", directory / "check.py", *fixture_files(directory / "fixture")):
        name = path.relative_to(directory).as_posix().encode()
        content = path.read_bytes()
        for part in (name, content):
            digest.update(len(part).to_bytes(8, "big"))
            digest.update(part)
    return digest.hexdigest()


def task_directories(mode, suite="full", generated_root=None):
    catalog = json.loads((BAF_ROOT / "catalog.yaml").read_text())
    if mode != "quality":
        entries = catalog["smoke"]
    else:
        entries = ([*catalog["course"].values()] if suite == "full" else catalog["checkpoint"]) + catalog["own"]
    return [(generated_root if generated_root is not None and name.startswith("course/") else BAF_ROOT) / name
            for name in entries]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--token", default=os.getenv("GATEWAY_TOKEN", "dev-gateway-change-me"))
    parser.add_argument("--mode", choices=["smoke", "quality", "record"], default="smoke")
    parser.add_argument("--task", help="Run a single catalog task by ID")
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--output", default="results/baf.jsonl")
    args = parser.parse_args()
    if args.repeat < 1:
        parser.error("--repeat must be positive")
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    success = True
    with TemporaryDirectory() as scratch:
        root = Path(scratch)
        directories = task_directories(args.mode, generated_root=root)
        if args.task:
            directories = [directory for directory in directories if directory.name == args.task]
        if not directories:
            parser.error("no tasks matched this suite")
        materialize(root / "course", [directory.name for directory in directories if directory.is_relative_to(root)])
        fingerprints = {directory: task_fingerprint(directory) for directory in directories}
        with output.open("w") as stream:
            for repeat in range(args.repeat):
                for directory in directories:
                    client = Client(args.url, args.token, "baf-" + uuid.uuid4().hex)
                    result = run_task(client, directory, args.mode)
                    result.update(repeat=repeat + 1, task_sha256=fingerprints[directory], suite="full")
                    row = json.dumps(result)
                    stream.write(row + "\n")
                    stream.flush()
                    print(row, flush=True)
                    success &= result["passed"]
    raise SystemExit(0 if success else 1)


if __name__ == "__main__":
    main()
