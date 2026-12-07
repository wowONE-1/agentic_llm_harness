"""Desktop and headless client for the agent runtime."""
import argparse
import json
import os
import time
import uuid
from urllib.error import HTTPError, URLError

from services.http import request


class Client:
    def __init__(self, url, token, session):
        self.url, self.token, self.session = url.rstrip("/"), token, session

    def call(self, operation, *, request_timeout=45, **fields):
        return request(self.url, f"/v0/{operation}",
                       dict(session_id=self.session, **fields), self.token, timeout=request_timeout)

    def connect(self):
        self.call("connect")
        return self.call("session")

    def tool(self, tool, **arguments):
        return self.call("tool", operation_id=uuid.uuid4().hex,
                         tool=tool, arguments=arguments, timeout=10)

    def watch(self, run_id, after=0, timeout=240, emit=print, stopped=None):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if stopped is not None and stopped.is_set():
                raise InterruptedError("event polling stopped")
            try:
                events = self.call("events", after=after, request_timeout=3)["events"]
            except HTTPError:
                raise
            except (URLError, TimeoutError, ConnectionError):
                time.sleep(0.5)  # Polling is read-only: safe to retry after an outage.
                continue
            for event in events:
                after = event["seq"]
                if run_id is None or event["run_id"] == run_id:
                    emit(json.dumps(event, ensure_ascii=False))
                    if event["type"] == "result":
                        return event
            time.sleep(0.1)
        raise TimeoutError("watch timed out; reconnect with events, or cancel")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default="http://localhost:8000")
    parser.add_argument("--token", default=os.getenv("GATEWAY_TOKEN", "dev-gateway-change-me"))
    parser.add_argument("--session", default="demo")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("connect")
    chat = sub.add_parser("chat")
    chat.add_argument("prompt")
    chat.add_argument("--request-id", default=None)
    events = sub.add_parser("events")
    events.add_argument("--after", type=int, default=0)
    events.add_argument("--run-id")
    sub.add_parser("cancel")
    sub.add_parser("release")
    mount = sub.add_parser("mount", help="Export a local folder and start a mounted session")
    mount.add_argument("folder")
    mount.add_argument("--prompt", help="Run one chat turn and disconnect")
    mount.add_argument("--rw", action="store_true", help="Allow writing to the local folder")
    gui = sub.add_parser("gui", help="Open the desktop client")
    for form in (mount, gui):
        form.add_argument("--ssh-host", required=form is mount, help="SSH target, e.g. ubuntu@192.0.2.10")
        form.add_argument("--server-dir", default="/home/ubuntu/runtime-demo")
        form.add_argument("--authorized-keys", default="~/.ssh/cp2-files.pub")
        form.add_argument("--identity", help="Client SSH private key or use ~/.ssh/config")
        form.add_argument("--sftp-identity", help="Absolute path of the SFTP private key on the server")
        form.add_argument("--local-port", type=int, default=18080)
        form.add_argument("--gateway-port", type=int, default=8000)
        form.add_argument("--sftp-port", type=int, default=2022)
        form.add_argument("--reverse-port", type=int, default=22022)
    args = parser.parse_args()
    client = Client(args.url, args.token, args.session)
    if args.command == "gui":
        try:
            from client.desktop import launch
        except ImportError:
            parser.exit(1, "Для GUI нужен Python с Tkinter. Проверь: python3 -m tkinter\n")
        launch(args)
    elif args.command == "mount":
        try:
            run_mount(args)
        except KeyboardInterrupt:
            parser.exit(130)
        except (OSError, ValueError, RuntimeError) as error:
            parser.exit(1, f"{error}\n")
    elif args.command == "connect":
        print(json.dumps(client.connect()))
    elif args.command == "chat":
        client.connect()
        final = chat_once(client, args.prompt, args.request_id)
        if final["status"] != "ok":
            raise SystemExit(1)
    elif args.command == "events":
        client.watch(args.run_id, after=args.after)
    else:
        print(json.dumps(client.call(args.command)))


def chat_once(client, prompt, request_id=None):
    result = client.call("message", prompt=prompt, request_id=request_id or uuid.uuid4().hex)
    print(json.dumps(result), flush=True)
    try:
        return client.watch(result["run_id"], emit=lambda line: print(line, flush=True))
    except KeyboardInterrupt:
        client.call("cancel")
        return client.watch(result["run_id"], emit=lambda line: print(line, flush=True))


def mount_options(args):
    return {name: getattr(args, name) for name in
            ("server_dir", "authorized_keys", "identity", "sftp_identity",
             "local_port", "gateway_port", "sftp_port", "reverse_port")}


def run_mount(args):
    from client.mount import mounted

    with mounted(args.folder, args.ssh_host, rw=args.rw, **mount_options(args)) as (url, export, tunnel):
        client = Client(url, args.token, args.session)
        client.connect()
        print(json.dumps({"url": url, "session_id": args.session, "mode": "rw" if args.rw else "ro"}),
              flush=True)
        try:
            if args.prompt:
                if chat_once(client, args.prompt)["status"] != "ok":
                    raise SystemExit(1)
            else:
                while export.poll() is None and tunnel.poll() is None:
                    time.sleep(.25)
                raise RuntimeError("Соединение с рабочей папкой прервано")
        except KeyboardInterrupt:
            pass
        finally:
            try:
                client.call("release")
            except OSError:
                pass  # The SSH wrapper also destroys the mounted sandbox.


