"""One session, one active run. Durable JSONL events, polling transport v0."""
import json
import http.client
import os
from pathlib import Path
import threading
import time
import uuid
import sys
from urllib.error import HTTPError, URLError

from services.harness import loop as harness
from services.http import APIError, server, unix_request
from services.llm_proxy.replay import ReplayMismatch


class SandboxUnavailable(APIError):
    def __init__(self):
        super().__init__(503, "sandbox unavailable")


class Gateway:
    def __init__(self, execute, trace_root):
        self.execute = execute
        self.trace_root = Path(trace_root)
        self.trace_root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.session = None
        self.turns = []
        self.events = []
        self.runs = {}
        self.active = None
        self.tool_active = False
        self.cancelled = threading.Event()
        self.started = None

    def emit(self, kind, **fields):
        with self.lock:
            event = dict(seq=len(self.events) + 1, trace_id=self.session,
                         run_id=self.active, time=time.time(), type=kind, **fields)
            # Keep metadata in JSONL. The live client still gets the final answer.
            trace = {key: value for key, value in event.items() if key != "answer"}
            if kind == "tool_result":
                event["result"] = {k: v for k, v in fields["result"].items()
                                   if k not in {"output", "error"}}
                trace["result"] = event["result"]
            try:
                with (self.trace_root / f"{self.session}.jsonl").open("a") as stream:
                    stream.write(json.dumps(trace, ensure_ascii=False) + "\n")
            except OSError as error:
                print(f"Trace write failed: {type(error).__name__}", file=sys.stderr)
            self.events.append(event)

    def worker(self, prompt):
        try:
            status, answer = harness.run(
                self.turns, prompt,
                lambda tool, args, op: self.execute("exec", dict(
                    session_id=self.session, operation_id=op, tool=tool,
                    arguments=args, timeout=10)),
                self.emit, self.cancelled)
        except ReplayMismatch as error:
            status, answer = "error", str(error)
        except HTTPError as error:
            status, answer = "transport_error", f"Upstream HTTP {error.code}; no automatic command retry"
            error.close()
        except SandboxUnavailable:
            status, answer = "transport_error", "Sandbox unavailable"
        except APIError as error:
            status, answer = "sandbox_error", f"Sandbox HTTP {error.status}"
        except (URLError, OSError, http.client.HTTPException):
            status, answer = "transport_error", "Transport failed; no automatic command retry"
        except Exception:
            status, answer = "error", "Run failed; check server configuration"
        with self.lock:
            if self.cancelled.is_set():
                status, answer = "cancelled", ""
            self.emit("result", status=status, answer=answer,
                      duration_ms=round((time.monotonic() - self.started) * 1000))
            self.active = None

    def dispatch(self, method, path, data):
        if method == "GET" and path == "/health":
            return {"ok": True, "version": "v0"}
        if method != "POST":
            raise APIError(404, "unknown operation")
        with self.lock:
            if path == "/v0/connect":
                config = {"version": "v0", "session_model": "single",
                          "backend": os.getenv("LLM_BACKEND", "mock"),
                          "model": os.getenv("LLM_MODEL", ""),
                          "memory_turns": int(os.getenv("MEMORY_TURNS", "2"))}
                if suffix := os.getenv("SYSTEM_SUFFIX"):
                    config["system_suffix"] = suffix
                return config
            if path == "/v0/session":
                sid = data["session_id"]
                if self.session is not None and self.session != sid:
                    raise APIError(409, "one session supported")
                result = self.execute("provision", {"session_id": sid})
                if self.session is None:
                    self.session = sid
                    self.turns, self.events, self.runs = [], [], {}
                return result
            if path == "/v0/release" and self.session is None:
                return {"released": True}
            if data.get("session_id") != self.session or self.session is None:
                raise APIError(404, "session missing")
            if path == "/v0/events":
                after = int(data.get("after", 0))
                if after < 0:
                    raise ValueError("invalid cursor")
                return {"events": [e for e in self.events if e["seq"] > after]}
            if path == "/v0/message":
                rid, prompt = data["request_id"], data["prompt"]
                if not isinstance(rid, str) or not isinstance(prompt, str) or not rid or len(prompt) > 65536:
                    raise ValueError("invalid message")
                if rid in self.runs:
                    old_prompt, run_id = self.runs[rid]
                    if old_prompt != prompt:
                        raise APIError(409, "request id reused")
                    return {"run_id": run_id}
                if self.active or self.tool_active:
                    raise APIError(409, "run active")
                self.execute("resume", {"session_id": self.session})
                self.active = uuid.uuid4().hex
                self.started = time.monotonic()
                self.runs[rid] = (prompt, self.active)
                self.cancelled.clear()
                run_id = self.active
                self.emit("run_start", backend=os.getenv("LLM_BACKEND", "mock"),
                          model=os.getenv("LLM_MODEL", ""),
                          memory_turns=int(os.getenv("MEMORY_TURNS", "2")))
                threading.Thread(target=self.worker, args=(prompt,), daemon=True).start()
                return {"run_id": run_id}
            if path == "/v0/cancel":
                self.cancelled.set()
                return self.execute("cancel", {"session_id": self.session})
            if path == "/v0/release":
                if self.active or self.tool_active:
                    raise APIError(409, "cancel and wait for result before release")
                result = self.execute("release", {"session_id": self.session})
                self.session = None
                self.turns, self.events, self.runs = [], [], {}
                return result
            if path == "/v0/tool":
                if self.active or self.tool_active:
                    raise APIError(409, "run active")
                self.tool_active = True
            else:
                raise APIError(404, "unknown operation")
        try:
            return self.execute("exec", data)
        finally:
            with self.lock:
                self.tool_active = False


def main():
    def execute(operation, data):
        try:
            return unix_request("/control/sandbox.sock", f"/v0/{operation}", data)
        except (OSError, http.client.HTTPException) as error:
            raise SandboxUnavailable() from error

    gateway = Gateway(execute, os.getenv("TRACE_ROOT", "/traces"))
    server(("0.0.0.0", 8000), gateway.dispatch, os.environ["GATEWAY_TOKEN"]).serve_forever()


if __name__ == "__main__":
    main()
