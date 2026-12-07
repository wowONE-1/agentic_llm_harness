"""Run from the gateway container against real Docker limits."""
import json
import os
import threading
import time
import unittest

from client.cli import Client


class ContainerChecks(unittest.TestCase):
    def setUp(self):
        self.client = Client("http://127.0.0.1:8000", os.environ["GATEWAY_TOKEN"], "container-checks")
        self.client.connect()
        self.addCleanup(self.client.call, "release")

    def command(self, command):
        return self.client.tool("RunCommand", command=command)

    def output(self, command):
        result = self.command(command)
        self.assertEqual(result["status"], "ok", result)
        return result["output"].strip()

    def test_isolation_and_secret_boundary(self):
        facts = json.loads(self.output("""python - <<'PY'
import json, os, socket
from pathlib import Path

def accessible(path):
    try:
        Path(path).read_bytes()
        return True
    except OSError:
        return False

sock = socket.socket(socket.AF_UNIX)
try:
    sock.connect('/control/sandbox.sock')
    control_access = True
except OSError:
    control_access = False

status = dict(line.split(':', 1) for line in Path('/proc/self/status').read_text().splitlines())
try:
    socket.create_connection(('192.0.2.1', 443), timeout=.5).close()
    network_blocked = False
except OSError:
    network_blocked = True
active_interfaces = sorted(name for _, name in socket.if_nameindex()
                           if int(Path('/sys/class/net', name, 'flags').read_text(), 16) & 1)
print(json.dumps(dict(uid=os.getuid(), cwd=os.getcwd(), network_blocked=network_blocked,
     active_interfaces=active_interfaces,
     control_access=control_access, supervisor_env=accessible('/proc/1/environ'),
     root_read_only=bool(os.statvfs('/').f_flag & os.ST_RDONLY),
     caps=int(status['CapEff'], 16), nnp=int(status['NoNewPrivs']),
     gateway_secret='GATEWAY_TOKEN' in os.environ, model_secret='OPENROUTER_API_KEY' in os.environ)))
PY"""))
        self.assertEqual(facts, dict(uid=10001, cwd="/work", network_blocked=True,
                                     active_interfaces=["lo"],
                                     control_access=False, supervisor_env=False, root_read_only=True,
                                     caps=0, nnp=1, gateway_secret=False, model_secret=False))

    def test_resource_limits(self):
        cpu, period, memory, pids = map(int, self.output(
            "cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/pids.max").split())
        self.assertEqual(cpu / period, .5)
        self.assertEqual(memory, 128 * 1024**2)
        self.assertEqual(pids, 32)
        self.assertEqual(self.output("""python - <<'PY'
from pathlib import Path
import time

def throttled():
    return int(dict(line.split() for line in Path('/sys/fs/cgroup/cpu.stat').read_text().splitlines())['nr_throttled'])

before = throttled()
end = time.process_time() + .25
while time.process_time() < end:
    pass
print(throttled() > before)
PY"""), "True")
        self.assertEqual(self.command("python -c 'data = bytearray(160 * 1024**2)'")["status"],
                         "command_error")
        self.assertEqual(self.output("""python - <<'PY'
import errno
import subprocess

children = []
try:
    for _ in range(32):
        children.append(subprocess.Popen(['sleep', '10']))
except OSError as error:
    print(error.errno == errno.EAGAIN)
finally:
    for child in children:
        child.terminate()
        child.wait()
PY"""), "True")
        disk = self.command("dd if=/dev/zero of=quota.bin bs=1M count=40")
        self.assertEqual(disk["status"], "command_error", disk)
        self.assertLessEqual(int(self.output("wc -c < quota.bin")), 32 * 1024**2)
        result = self.client.call("tool", operation_id="timeout", tool="RunCommand",
                                  arguments={"command": "sleep 5"}, timeout=.15)
        self.assertEqual(result["status"], "timeout")
        self.assertLess(result["duration_ms"], 2000)

    def test_cancel_and_release(self):
        self.output('touch "$TMPDIR/session-scratch"')
        results = []
        job = threading.Thread(target=lambda: results.append(self.command(
            """python -c 'import subprocess; subprocess.Popen(["sleep", "60"], start_new_session=True); import time; time.sleep(60)'""")))
        job.start()
        try:
            time.sleep(.5)
            self.client.call("cancel")
        finally:
            job.join(12)
        self.assertFalse(job.is_alive())
        self.assertEqual(results[0]["status"], "cancelled")
        self.client.call("release")
        self.client.connect()
        self.output('test ! -e "$TMPDIR/session-scratch"')
        self.assertEqual(self.output("ps_count=0; for p in /proc/[0-9]*/comm; do "
                                     'read name < "$p" && [ "$name" = sleep ] && ps_count=$((ps_count+1)); '
                                     'done; echo "$ps_count"'), "0")


if __name__ == "__main__":
    unittest.main()
