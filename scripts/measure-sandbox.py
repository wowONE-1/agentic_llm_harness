"""Measure a fresh sandbox container and minimal tool calls on the local Docker host."""
import argparse
import json
import math
import os
from pathlib import Path
from statistics import median
import subprocess
import time


def summary(values):
    return {"n": len(values), "median": round(median(values), 2),
            "p95": round(sorted(values)[math.ceil(.95 * len(values)) - 1], 2)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18096)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    project = f"harness-measure-{os.getpid()}"
    env = dict(os.environ, WORKDIR_MODE="ephemeral", GATEWAY_PORT=str(args.port), LLM_BACKEND="mock")

    def compose(*command):
        return subprocess.check_output(
            ["docker", "compose", "--env-file", "/dev/null", "-p", project, *command],
            cwd=root, env=env, text=True)

    start_ms, mem_mib, exec_ms = [], [], []
    try:
        compose("build")
        for _ in range(10):
            start = time.monotonic()
            compose("up", "--wait", "--force-recreate", "sandbox")
            start_ms.append((time.monotonic() - start) * 1000)
            mem_mib.append(int(compose("exec", "-T", "sandbox", "cat",
                                       "/sys/fs/cgroup/memory.current")) / 1024**2)
        compose("up", "--wait", "gateway")
        text = compose("exec", "-T", "gateway", "python", "-c", """
import json, os, time
from client.cli import Client
client = Client("http://127.0.0.1:8000", os.environ["GATEWAY_TOKEN"], "measure")
client.connect()
elapsed = []
for _ in range(10):
    start = time.monotonic()
    result = client.tool("RunCommand", command="true")
    assert result["status"] == "ok", result
    elapsed.append((time.monotonic() - start) * 1000)
client.call("release")
print(json.dumps(elapsed))
""")
        exec_ms = json.loads(text)
    finally:
        compose("down", "-v", "--rmi", "local")
    print(json.dumps({"cold_start_ms": summary(start_ms), "container_mib": summary(mem_mib),
                      "exec_roundtrip_ms": summary(exec_ms)}, indent=2))


if __name__ == "__main__":
    main()
