"""Commands run here, never in the gateway. One session at a time in v0."""
import ctypes
import json
import math
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time

from services.http import APIError, server


WORKLOAD = Path(__file__).with_name("workload.py").resolve()
HOUSEKEEPING_TIMEOUT = 10


class Sandbox:
    def __init__(self, root, *, ephemeral=False, isolated=False):
        self.root = Path(root).resolve()
        self.ephemeral = ephemeral
        if ephemeral:
            self.root.mkdir(parents=True, exist_ok=True)
        elif not self.root.is_dir():
            raise ValueError("client workdir must already exist")
        self.client_workdir_released = False
        self.isolated = isolated
        self.broken = False
        self.scratch = "/scratch" if isolated else ""
        if isolated:
            libc = ctypes.CDLL(None, use_errno=True)
            # Adopt orphaned grandchildren even when the supervisor is not PID 1.
            if libc.prctl(36, 1, 0, 0, 0) != 0:  # PR_SET_CHILD_SUBREAPER
                raise OSError(ctypes.get_errno(), "prctl")
        self.session = None
        self.lock = threading.RLock()
        self.process = None
        self.cancelled = False
        self.results = {}
        self.busy = False

    def dispatch(self, method, path, data):
        if method == "GET" and path == "/health":
            return {"ok": True, "version": "v0"}
        if method != "POST" or not path.startswith("/v0/"):
            raise APIError(404, "unknown operation")
        operation = path.rsplit("/", 1)[-1]
        sid = data["session_id"]
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", sid):
            raise ValueError("session id")
        with self.lock:
            if self.broken:
                raise APIError(503, "sandbox needs restart")
            if operation == "provision":
                if self.client_workdir_released:
                    raise APIError(409, "replace the released client mount and recreate the sandbox")
                if self.session not in (None, sid):
                    raise APIError(409, "v0 supports one session")
                if self.session is None:
                    self.session, self.cancelled = sid, False
                    self.results.clear()
                return {"session_id": sid, "workdir": "/work"}
            if operation == "release" and self.session is None:
                return {"released": True}
            if self.session != sid:
                raise APIError(404, "session missing")
            if operation == "resume":
                if self.busy:
                    raise APIError(409, "operation in progress")
                self.cancelled = False
                return {"resumed": True}
            if operation == "cancel":
                self.cancelled = True
                self.kill()
                return {"cancelled": True}
            if operation == "release":
                if self.busy:
                    raise APIError(409, "cancel and await result before release")
                self.busy = True
            elif operation == "collect":
                if self.busy:
                    raise APIError(409, "operation in progress")
                self.busy = True
            elif operation != "exec":
                raise APIError(404, "unknown operation")
            else:
                key = data["operation_id"]
                if not isinstance(key, str) or not key or len(key) > 128:
                    raise ValueError("operation id")
                if key in self.results:
                    old_data, result = self.results[key]
                    if old_data != data:
                        raise APIError(409, "operation id reused with different payload")
                    return result
                if self.busy:
                    raise APIError(409, "operation in progress")
                self.busy = True
        if operation in {"release", "collect"}:
            try:
                if operation == "collect":
                    result = self.invoke("Collect", {}, HOUSEKEEPING_TIMEOUT)
                    if "files" not in result:
                        raise APIError(503, "collect failed")
                    return result
                result = self.invoke("Clear", {"ephemeral": self.ephemeral, "scratch": self.scratch},
                                     HOUSEKEEPING_TIMEOUT,
                                     cwd=self.root if self.ephemeral else "/")
                if result:
                    raise APIError(503, "workdir cleanup failed")
                with self.lock:
                    self.client_workdir_released = not self.ephemeral
                    self.session = None
                    self.results.clear()
                    self.cancelled = False
                return {"released": True}
            finally:
                with self.lock:
                    self.busy = False
        return self.execute(key, data)

    def execute(self, key, data):
        start = time.monotonic()
        result = {"type": "result", "operation_id": key, "status": "ok"}
        try:
            timeout = float(data.get("timeout", 10))
            if not math.isfinite(timeout):
                raise ValueError("invalid timeout")
            timeout = min(30, max(0.1, timeout))
            tool, args = data["tool"], data["arguments"]
            required = {"ReadFile": {"path"}, "WriteFile": {"path", "content"},
                        "RunCommand": {"command"}}.get(tool)
            if required is None or not isinstance(args, dict) or set(args) != required:
                raise ValueError("invalid tool arguments")
            if any(not isinstance(value, str) for value in args.values()):
                raise ValueError("string arguments required")
            result.update(self.invoke(tool, args, timeout))
        except (OSError, ValueError, KeyError, TypeError) as e:
            result.update(status="sandbox_error", error=type(e).__name__)
        finally:
            result["duration_ms"] = round((time.monotonic() - start) * 1000)
            with self.lock:
                self.results[key] = (data.copy(), result)
                self.busy = False
        return result

    def invoke(self, tool, args, timeout, *, cwd=None):
        shell = tool == "RunCommand"
        directory = str(cwd or self.root)
        command = ["/bin/sh", "-c", 'cd "$1" && exec /bin/sh -c "$2"', "workload",
                   directory, args["command"]] if shell else [sys.executable, "-I", str(WORKLOAD), tool, directory]
        identity = {"user": 10001, "group": 10001, "extra_groups": []} if self.isolated else {}
        home = self.scratch or "/tmp"
        # Files avoid unbounded PIPE buffers. Docker gives the supervisor a separate tmpfs.
        with tempfile.TemporaryFile() as output, tempfile.TemporaryFile() as inputs:
            if not shell:
                inputs.write(json.dumps(args).encode())
                inputs.seek(0)
            with self.lock:
                if self.cancelled and tool != "Clear":
                    return {"status": "cancelled"}
                process = self.process = subprocess.Popen(
                    command, cwd="/", stdin=inputs,
                    stdout=output, stderr=subprocess.STDOUT, start_new_session=True,
                    env={"PATH": "/usr/local/bin:/usr/bin:/bin", "HOME": home, "TMPDIR": home,
                         "LANG": "C.UTF-8", "PYTHONDONTWRITEBYTECODE": "1"}, **identity)
            timed_out = False
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
            finally:
                with self.lock:
                    self.kill()
                    try:
                        process.wait(timeout=2)
                        if self.isolated:
                            self.reap_children()
                    except (TimeoutError, subprocess.TimeoutExpired, OSError):
                        self.broken = True
                    self.process = None
                    cancelled = self.cancelled and tool != "Clear"
            if timed_out or self.broken:
                return {"status": "timeout"}
            output.seek(0)
            if shell:
                raw = output.read(32769)
                status = "cancelled" if cancelled else "ok" if code == 0 else "command_error"
                return {"exit_code": code, "status": status, "output": raw[:32768].decode(errors="replace"),
                        "truncated": len(raw) > 32768}
            if cancelled:
                return {"status": "cancelled"}
            if code != 0:
                return {"status": "sandbox_error"}
            return json.loads(output.read(512_000))

    def reap_children(self):
        deadline = time.monotonic() + 2
        while time.monotonic() < deadline:
            try:
                pid, _ = os.waitpid(-1, os.WNOHANG)
            except ChildProcessError:
                return
            if pid:
                continue
            for listing in Path("/proc/self/task").glob("*/children"):
                try:
                    child_ids = listing.read_text().split()
                except FileNotFoundError:
                    continue
                for child in child_ids:
                    try:
                        os.kill(int(child), signal.SIGKILL)
                    except ProcessLookupError:
                        pass
            time.sleep(.01)
        raise TimeoutError("workload cleanup timed out")

    def kill(self):
        if self.process is not None:
            try:
                os.killpg(self.process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass


def configured_sandbox(*, isolated=False):
    root = Path(os.getenv("WORK_ROOT", "/work")).resolve()
    mode = os.getenv("WORKDIR_MODE", "client")
    if mode == "client" and not isolated:
        return Sandbox(root, isolated=isolated)
    if mode not in {"ephemeral", "client"}:
        raise ValueError("WORKDIR_MODE must be client or ephemeral")
    # Compose gives this container a private tmpfs and private mount propagation.
    # Refuse a stale ephemeral setting if someone replaces /work with a bind or SSHFS.
    mounts = Path("/proc/self/mountinfo").read_text().splitlines()
    work_mounts = []
    for line in mounts:
        mount, filesystem = line.split(" - ", 1)
        fields = mount.split()
        target = Path(re.sub(r"\\([0-7]{3})", lambda m: chr(int(m[1], 8)), fields[4]))
        if target.is_relative_to(root):
            work_mounts.append((target, fields[3], filesystem.split()[0]))
    filesystem = "tmpfs" if mode == "ephemeral" else "fuse.sshfs"
    if work_mounts != [(root, "/", filesystem)]:
        raise ValueError(f"{mode} workdir requires a dedicated {filesystem} without nested mounts")
    return Sandbox(root, ephemeral=mode == "ephemeral", isolated=isolated)


if __name__ == "__main__":
    address = Path("/control/sandbox.sock")
    address.unlink(missing_ok=True)
    os.umask(0o117)  # root:10002 socket, mode 0660; workload is uid/gid 10001.
    sandbox = configured_sandbox(isolated=True)
    httpd = server(str(address), sandbox.dispatch)
    os.umask(0o077)
    httpd.serve_forever()
