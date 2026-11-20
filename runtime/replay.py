"""Store real model responses and match them to deterministic harness requests."""
import hashlib
import json
from pathlib import Path

RECORDINGS = Path(__file__).resolve().parent.parent / "baf" / "recordings.json"
RECORD_OUTPUT = Path("/tmp/baf-recordings.json")

class ReplayMismatch(ValueError):
    pass


def digest(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(encoded.encode()).hexdigest()


def request_keys(messages, tools):
    # Session/command durations and UUIDs change on every execution.
    normalized = []
    for message in messages:
        if message["role"] == "tool":
            result = json.loads(message["content"])
            result.pop("duration_ms", None)
            result.pop("operation_id", None)
            message = dict(message, content=result)
        normalized.append(message)
    prompt = next(m["content"] for m in reversed(messages) if m["role"] == "user")
    return prompt, digest({"messages": normalized, "tools": tools})


def replay(messages, tools):
    prompt, key = request_keys(messages, tools)
    recordings = json.loads(RECORDINGS.read_text()) if RECORDINGS.is_file() else {}
    if prompt not in recordings:
        raise ReplayMismatch("No recorded response for this prompt")
    recording = recordings[prompt]
    for step in recording["steps"]:
        if step["request_sha256"] == key:
            return step["message"], dict(step["usage"], recorded_model=recording["model"])
    raise ReplayMismatch("Recorded request differs from the current context or tool output")


def record(messages, tools, model, message, usage):
    prompt, key = request_keys(messages, tools)
    # A recording gateway serves a single run. Seed from shipped recordings so
    # that re-recording one task also preserves the other tasks when exported.
    source = RECORD_OUTPUT if RECORD_OUTPUT.exists() else RECORDINGS
    recordings = json.loads(source.read_text()) if source.is_file() else {}
    if messages[-1]["role"] == "user":
        recordings[prompt] = {"provider": "openrouter", "model": model, "steps": []}
    recordings[prompt]["steps"].append({"request_sha256": key, "message": message, "usage": usage})
    temp = RECORD_OUTPUT.with_suffix(".tmp")
    temp.write_text(json.dumps(recordings, indent=2, ensure_ascii=False) + "\n")
    temp.replace(RECORD_OUTPUT)
