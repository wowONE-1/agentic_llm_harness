"""Run inside the sandbox to measure operations on its current workdir."""
import json
import math
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
import time


def measure(operation):
    times = []
    for _ in range(10):
        start = time.monotonic()
        operation()
        times.append((time.monotonic() - start) * 1000)
    return {"median_ms": round(median(times), 2), "p95_ms": round(sorted(times)[math.ceil(.95 * len(times)) - 1], 2)}


with TemporaryDirectory(dir=".") as name:
    directory = Path(name)
    paths = [directory / f"{i}.txt" for i in range(16)]
    for path in paths:
        path.write_bytes(b"test" * 256)
    large = directory / "large.bin"
    large.write_bytes(bytes(1024 * 1024))
    target = directory / "out.bin"
    data = bytes(1024 * 1024)
    print(json.dumps({
        "stat": measure(paths[0].stat),
        "walk_17_files": measure(lambda: list(directory.rglob("*"))),
        "read_16_x_1kib": measure(lambda: [path.read_bytes() for path in paths]),
        "read_1mib": measure(large.read_bytes),
        "write_1mib": measure(lambda: target.write_bytes(data)),
    }))
