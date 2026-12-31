"""Runs the real app for the tests, with a clock and service addresses they control.

Nothing here can be reached from a normal start: `python -m tourtape` has no such options.
"""

import json
import socket
import sys
from datetime import UTC, datetime
from pathlib import Path
from threading import Event

from tourtape.app import create_app
from tourtape.runtime import Runtime
from tourtape.server import serve


class FileClock:
    """Reads the time from a file that the test writes."""

    def __init__(self, path: str):
        self.path = Path(path)

    def now(self) -> datetime:
        return datetime.fromtimestamp(float(self.path.read_text()), UTC)

    def wait_until(self, moment: datetime, wake: Event | None = None) -> None:
        wake = wake or Event()
        while self.now() < moment and not wake.wait(0.01):
            pass


class TestRuntime(Runtime):
    def service_url(self, name: str, default: str) -> str:
        # A service without a fake gets a dead address, never the real one.
        return self.service_urls.get(name, "http://127.0.0.1:1")


def main() -> None:
    options = json.loads(sys.argv[1])
    runtime = TestRuntime(
        data_dir=Path(options["data_dir"]),
        clock=FileClock(options["clock"]),
        timeout_seconds=options["timeout_seconds"],
        service_urls=options["service_urls"],
        setlistfm_requests_a_day=options["setlistfm_requests_a_day"],
        host_names=options["host_names"],
        version=options["version"],
        commit=options["commit"],
        changes=options["changes"],
    )
    if options["migrations_dir"]:
        runtime.migrations_dir = Path(options["migrations_dir"])
    app = create_app(runtime)
    listener = socket.create_server(("127.0.0.1", 0))
    print(listener.getsockname()[1], flush=True)
    serve(app, listener)


if __name__ == "__main__":
    main()
