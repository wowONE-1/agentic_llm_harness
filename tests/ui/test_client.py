from contextlib import contextmanager, redirect_stdout
from http.client import RemoteDisconnected
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError, URLError

from baf.runner import upload_fixture
from client.cli import Client, main as client_main
from services.gateway.app import Gateway
from services.http import request, server, unix_request
from services.sandbox_manager.supervisor import Sandbox


class ProtocolTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {"LLM_BACKEND": "mock", "MAX_STEPS": "8", "MEMORY_TURNS": "2"})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.box = Sandbox(Path(self.tmp.name) / "work", ephemeral=True)
        sandbox_url = self.start_server(self.box.dispatch, "sandbox-test-token")
        self.gateway = Gateway(lambda op, data: request(sandbox_url, "/v0/" + op, data, "sandbox-test-token"),
                               Path(self.tmp.name) / "traces")
        self.url = self.start_server(self.gateway.dispatch, "test-token")
        self.client = Client(self.url, "test-token", "test")

    def start_server(self, dispatch, token):
        httpd = server(("127.0.0.1", 0), dispatch, token)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        def close():
            httpd.shutdown()
            httpd.server_close()
            thread.join(2)
        self.addCleanup(close)
        return f"http://127.0.0.1:{httpd.server_port}"

    def test_auth_session_conflict_reconnect_and_single_result(self):
        with self.assertRaises(HTTPError) as caught:
            Client(self.url, "wrong", "test").connect()
        self.assertEqual(caught.exception.code, 401)
        caught.exception.close()
        self.client.connect()
        with self.assertRaises(HTTPError) as caught:
            Client(self.url, "test-token", "second").connect()
        self.assertEqual(caught.exception.code, 409)
        caught.exception.close()
        result = self.client.call("message", request_id="stable", prompt="hello")
        self.assertEqual(result, self.client.call("message", request_id="stable", prompt="hello"))
        reconnect = Client(self.url, "test-token", "test")
        reconnect.connect()
        final = reconnect.watch(result["run_id"], emit=lambda _: None)
        events = reconnect.call("events", after=0)["events"]
        self.assertEqual(sum(e["type"] == "result" for e in events), 1)
        self.assertEqual(reconnect.call("events", after=final["seq"])["events"], [])
        trace = Path(self.tmp.name, "traces", "test.jsonl").read_text()
        self.assertIn('"trace_id": "test"', trace)
        self.assertNotIn("test-token", trace)

    def test_cli_connect_chat_events_release(self):
        base = [sys.executable, "-m", "client", "--url", self.url,
                "--token", "test-token", "--session", "cli"]
        for args in [["connect"], ["chat", "hello"], ["events"], ["cancel"], ["release"]]:
            result = subprocess.run(base + args, capture_output=True, text=True, timeout=10)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(result.stdout.strip())

    def test_cli_mount_selects_folder_and_writes_through_mounted_session(self):
        folder = Path(self.tmp.name, "client")
        folder.mkdir()
        (folder / "input").write_text("client")
        box = Sandbox(folder)
        self.gateway.execute = lambda operation, data: box.dispatch("POST", f"/v0/{operation}", data)
        mounted_folders = []

        @contextmanager
        def mount(selected, target, *, rw, **options):
            mounted_folders.append((Path(selected), target, rw))
            yield self.url, None, None

        message = "MOCK " + json.dumps({"tool": "RunCommand", "arguments": {"command": "cp input output"}})
        argv = ["client", "--token", "test-token", "mount", str(folder), "--ssh-host",
                "fixture-host", "--rw", "--prompt", message]
        output = StringIO()
        with patch("client.mount.mounted", mount), patch.object(sys, "argv", argv), redirect_stdout(output):
            client_main()
        self.assertEqual(mounted_folders, [(folder, "fixture-host", True)])
        self.assertEqual((folder / "output").read_text(), "client")
        self.assertEqual(json.loads(output.getvalue().splitlines()[-1])["type"], "result")
        self.assertIsNone(box.session)

    def test_fixture_upload_preserves_cp1251_and_crlf(self):
        self.client.connect()
        fixture = "товар;цена\r\nбук;99\r\n".encode("cp1251") * 2500
        upload_fixture(self.client, "input/цены с пробелом.csv", fixture)
        self.assertEqual((self.box.root / "input/цены с пробелом.csv").read_bytes(), fixture)

    def test_watch_resumes_after_polling_failure(self):
        self.client.connect()
        run = self.client.call("message", request_id="reconnect", prompt="hello")
        first = self.client.call("events", after=0)["events"][0]
        real_call = self.client.call
        reconnect_attempts = []
        def call(operation, **fields):
            reconnect_attempts.append(fields["after"])
            if len(reconnect_attempts) == 1:
                raise URLError("temporary outage")
            if len(reconnect_attempts) == 2:
                raise RemoteDisconnected("connection dropped before response")
            return real_call(operation, **fields)
        received = []
        with patch.object(self.client, "call", side_effect=call):
            final = self.client.watch(run["run_id"], after=first["seq"], emit=received.append)
        self.assertEqual(reconnect_attempts, [first["seq"]] * 3)
        self.assertEqual([json.loads(item)["seq"] for item in received], list(range(first["seq"] + 1, final["seq"] + 1)))
        trace = Path(self.tmp.name, "traces", "test.jsonl").read_text()
        self.assertNotIn('"answer"', trace)

    def test_upstream_http_error_is_visible_without_secret(self):
        self.client.connect()
        error = HTTPError("https://provider.invalid", 429, "private-provider-detail", {}, None)
        with patch("services.harness.loop.complete", side_effect=error):
            run_id = self.client.call("message", request_id="rate-limit", prompt="hello")["run_id"]
            final = self.client.watch(run_id, emit=lambda _: None)
        self.assertEqual(final["status"], "transport_error")
        self.assertIn("429", final["answer"])
        self.assertNotIn("private-provider-detail", final["answer"])

    def test_stopping_event_polling_does_not_send_another_request(self):
        stopped = threading.Event()
        stopped.set()
        with patch.object(self.client, "call") as call, self.assertRaises(InterruptedError):
            self.client.watch("old-run", stopped=stopped)
        call.assert_not_called()

    def test_http_and_unix_transport_deadlines(self):
        unblock = threading.Event()
        def stalled(method, path, data):
            unblock.wait(2)
            return {}
        url = self.start_server(stalled, "test-token")
        with tempfile.TemporaryDirectory(dir="/tmp") as path:
            socket_path = str(Path(path, "test.sock"))
            with server(socket_path, stalled) as httpd:
                thread = threading.Thread(target=httpd.serve_forever, daemon=True)
                thread.start()
                try:
                    with self.assertRaises(TimeoutError):
                        Client(url, "test-token", "deadline").call("session", request_timeout=.1)
                    with self.assertRaises(TimeoutError):
                        unix_request(socket_path, "/v0/collect", {}, timeout=.1)
                finally:
                    unblock.set()
                    httpd.shutdown()
                    thread.join(2)


if __name__ == "__main__":
    unittest.main()
