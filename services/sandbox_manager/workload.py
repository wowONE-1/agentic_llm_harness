"""Small filesystem worker. In Docker it runs with the same uid as shell commands."""
import json
import os
from pathlib import Path
import shutil
import stat
import sys


PROTECTED = {".git", ".runtime", ".env"}


def work_path(name):
    root = Path.cwd()
    relative = Path(name)
    if relative.is_absolute() or ".." in relative.parts or PROTECTED.intersection(relative.parts):
        raise ValueError("invalid workdir path")
    target = (root / relative).resolve()
    if not target.is_relative_to(root) or target == root:
        raise ValueError("path outside workdir")
    if PROTECTED.intersection(target.relative_to(root).parts):
        raise ValueError("protected path")
    return target


def clear(directory):
    for child in directory.iterdir():
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()


def run(tool, args):
    if tool == "Clear":
        if args["ephemeral"]:
            clear(Path.cwd())
        if args["scratch"]:
            clear(Path(args["scratch"]))
        return {}
    if tool == "Collect":
        files = []
        size = 0
        for directory, dirs, names in os.walk(".", followlinks=False):
            dirs[:] = [name for name in dirs if name not in PROTECTED]
            for name in names:
                path = Path(directory, name)
                if name in PROTECTED or path.is_symlink() or not path.is_file():
                    continue
                size += len(os.fsencode(path)) + 6
                if size > 32768:
                    raise ValueError("too many files")
                files.append(str(path))
        return {"files": sorted(files)}
    target = work_path(args["path"])
    if target.exists() and not stat.S_ISREG(target.stat().st_mode):
        raise ValueError("regular file required")
    if tool == "ReadFile":
        with target.open("rb") as stream:
            raw = stream.read(32769)
        return {"output": raw[:32768].decode(errors="replace"), "truncated": len(raw) > 32768}
    content = args["content"].encode()
    if len(content) > 262144:
        raise ValueError("file too large")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(content)
    return {"output": "written"}


if __name__ == "__main__":
    try:
        os.chdir(sys.argv[2])
        print(json.dumps(run(sys.argv[1], json.load(sys.stdin))))
    except (OSError, ValueError, RuntimeError) as error:
        print(json.dumps({"status": "sandbox_error", "error": type(error).__name__}))
