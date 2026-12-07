"""Two-machine smoke test. Run with python -m tests.infra.mount_demo."""
import argparse
from pathlib import Path
import shlex
import tempfile
from urllib.error import URLError
import uuid

from client.cli import Client
from client.mount import mounted


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ssh-host", required=True)
    parser.add_argument("--server-dir", required=True)
    parser.add_argument("--identity")
    parser.add_argument("--ssh-config")
    parser.add_argument("--authorized-keys", default="~/.ssh/cp2-files.pub")
    parser.add_argument("--sftp-identity")
    parser.add_argument("--sftp-host-key")
    parser.add_argument("--sftp-known-hosts")
    parser.add_argument("--sftp-port", type=int, default=2022)
    parser.add_argument("--reverse-port", type=int, default=22022)
    parser.add_argument("--local-port", type=int, default=18080)
    parser.add_argument("--gateway-port", type=int, default=8000)
    parser.add_argument("--token", default="dev-gateway-change-me")
    parser.add_argument("--measure", action="store_true")
    parser.add_argument("--drop-ssh", action="store_true", help="Cut the SSH tunnel before remounting")
    args = vars(parser.parse_args())
    target, token = args.pop("ssh_host"), args.pop("token")
    measure = args.pop("measure")
    drop_ssh = args.pop("drop_ssh")
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        nonce = uuid.uuid4().hex
        with mounted(work, target, rw=True, **args) as (url, export, tunnel):
            client = Client(url, token, "mount-test")
            client.connect()
            (work / "client.txt").write_text(nonce)
            read = client.tool("ReadFile", path="client.txt")
            assert read["status"] == "ok" and read["output"] == nonce, read
            write = client.tool("WriteFile", path="agent.txt", content=nonce)
            assert write["status"] == "ok" and (work / "agent.txt").read_text() == nonce, write
            if measure:
                script = Path(__file__).with_name("measure_fs.py").read_text()
                measured = client.call("tool", operation_id="measure-fs", tool="RunCommand",
                                       arguments={"command": "python3 -c " + shlex.quote(script)}, timeout=30)
                assert measured["status"] == "ok", measured
                print(measured["output"].strip(), flush=True)
            export.terminate()
            export.wait(timeout=5)
            disconnected = client.tool("ReadFile", path="client.txt")
            assert disconnected["status"] in {"sandbox_error", "timeout"}, disconnected
            if drop_ssh:
                tunnel.terminate()
                tunnel.wait(timeout=5)
                try:
                    client.call("events", request_timeout=2, after=0)
                except (URLError, ConnectionError, TimeoutError):
                    pass
                else:
                    raise AssertionError("gateway remained reachable after tunnel exit")
            else:
                client.call("release")
        assert (work / "client.txt").read_text() == (work / "agent.txt").read_text() == nonce
        print("RW: оба направления, отказ чтения после обрыва, клиентские файлы сохранены", flush=True)

        (work / ".git").mkdir()
        (work / ".git/config").write_text("private fixture")
        (work / ".runtime").mkdir()
        with mounted(work, target, **args) as (url, _, _):
            client = Client(url, token, "mount-test-ro")
            client.connect()
            read = client.tool("ReadFile", path="client.txt")
            assert read["status"] == "ok" and read["output"] == nonce, read
            command = client.tool("RunCommand",
                                  command="test ! -e .git && test ! -e .runtime && ! touch readonly.txt")
            assert command["status"] == "ok", command
            client.call("release")
        assert not (work / "readonly.txt").exists()
        print("RO: чтение, отказ записи и скрытие служебных папок", flush=True)
        if drop_ssh:
            print("SSH: новая сессия открылась после обрыва, клиентские файлы сохранились", flush=True)


if __name__ == "__main__":
    main()
