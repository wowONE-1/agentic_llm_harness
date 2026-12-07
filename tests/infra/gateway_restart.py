import os
import sys
import time
from urllib.error import HTTPError

from client.cli import Client


def main():
    client = Client("http://127.0.0.1:8000", os.environ["GATEWAY_TOKEN"], "restart-check")
    client.connect()
    operation = dict(operation_id="restart-command", tool="RunCommand", timeout=10,
                     arguments={"command": "echo started >> restart-started; sleep 20; touch restart-leaked"})
    if sys.argv[1] == "start":
        client.call("tool", **operation)
        raise AssertionError("gateway should be stopped mid-operation")
    deadline = time.monotonic() + 15
    while True:
        try:
            result = client.call("tool", **operation)
            break
        except HTTPError as error:
            error.close()
            if error.code != 409 or time.monotonic() >= deadline:
                raise
            time.sleep(.2)
    assert result["status"] == "timeout", result
    assert client.tool("ReadFile", path="restart-started")["output"] == "started\n"
    assert client.tool("ReadFile", path="restart-leaked")["status"] == "sandbox_error"
    client.call("release")
    print("Gateway restart: sandbox enforced deadline; operation was not replayed")


if __name__ == "__main__":
    main()
