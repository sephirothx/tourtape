"""Runs the real app for the tests, with a clock and service addresses they control.

Every test gets a new process, but loading Python and the app takes longer than most tests do. So
one process loads them once and then makes a copy of itself for each start, before anything ran.

Nothing here can be reached from a normal start: `python -m tourtape` has no such options.
"""

import json
import os
import signal
import socket
import sys
import time
import traceback
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from threading import Event, current_thread

from tourtape import pages
from tourtape.app import create_app
from tourtape.outside import http_client
from tourtape.runtime import Runtime
from tourtape.server import serve


class FileClock:
    """Reads the time from a file that the test writes, and writes down when the thread of the
    checks has nothing more to do at that time."""

    def __init__(self, path: str):
        self.path = Path(path)
        self.done = self.path.with_suffix(".done")

    def now(self) -> datetime:
        return datetime.fromtimestamp(float(self.path.read_text()), UTC)

    def wait_until(self, moment: datetime, wake: Event | None = None) -> None:
        wake = wake or Event()
        checks, told = current_thread().name == "checks", None
        while float(now := self.path.read_text()) < moment.timestamp():
            if checks and now != told and not wake.is_set():
                new = self.done.with_suffix(".new-done")
                new.write_text(now)
                new.replace(self.done)
                told = now
            if wake.wait(0.01):
                return


class TestRuntime(Runtime):
    def service_url(self, name: str, default: str) -> str:
        # A service without a fake gets a dead address, never the real one.
        return self.service_urls.get(name, "http://127.0.0.1:1")


def run(options: dict) -> None:
    """The app itself, in its own process."""
    log = os.open(options["log_file"], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o644)
    os.dup2(log, sys.stderr.fileno())
    os.environ["TZ"] = options["time_zone"]
    time.tzset()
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
    listener.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # Else 40 ms a page on Linux.
    print(listener.getsockname()[1], flush=True)
    serve(app, listener)


running: set[int] = set()


def start(options: dict) -> dict:
    """Port 0 means that the app ended before it listened."""
    reading, writing = os.pipe()
    pid = os.fork()
    if pid == 0:
        try:
            os.dup2(writing, sys.stdout.fileno())
            os.dup2(os.open(os.devnull, os.O_RDONLY), sys.stdin.fileno())
            os.closerange(3, 256)
            run(options)
        except BaseException:
            traceback.print_exc()
        finally:
            sys.stderr.flush()
            os._exit(0)  # Never goes on as another process that starts apps.
    running.add(pid)
    os.close(writing)
    with os.fdopen(reading) as said:
        return {"pid": pid, "port": int(said.readline() or 0)}


def stop(pid: int) -> None:
    """Asks the app to end, and ends it if it doesn't."""
    with suppress(ProcessLookupError, ChildProcessError):  # It may have crashed before.
        os.kill(pid, signal.SIGTERM)
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if os.waitpid(pid, os.WNOHANG)[0]:
                running.discard(pid)
                return
            time.sleep(0.005)
    kill(pid)


def kill(pid: int) -> None:
    running.discard(pid)
    with suppress(ProcessLookupError, ChildProcessError):  # It may have crashed before.
        os.kill(pid, signal.SIGKILL)
        os.waitpid(pid, 0)


def freeze(pid: int) -> None:
    os.kill(pid, signal.SIGSTOP)
    os.waitpid(pid, os.WUNTRACED)  # Until it really stands still.


def main() -> None:
    """Does what the harness asks for, one line each. Only this process can wait for the apps."""
    pages.discover()
    http_client(1, {}).close()  # Some modules are only loaded when it is first used.
    for name in pages._templates.env.list_templates(extensions=["html"]):
        pages._templates.env.get_template(name)
    do = {"start": start, "stop": stop, "kill": kill, "freeze": freeze}
    try:
        for line in sys.stdin:
            name, *arguments = json.loads(line)
            print(json.dumps(do[name](*arguments)), flush=True)
    finally:
        for pid in list(running):  # The tests were cut off.
            kill(pid)


if __name__ == "__main__":
    main()
