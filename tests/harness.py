"""What tests use to run Tourtape and to visit it as a browser would."""

import json
import os
import shutil
import signal
import subprocess
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from functools import cache, cached_property
from pathlib import Path
from threading import Lock
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx2
from bs4 import BeautifulSoup, Tag

from tourtape import __version__

ROOT = Path(__file__).parent.parent


class Clock:
    """The app's clock. It stands still until a test moves it."""

    def __init__(self, path: Path):
        self.path = path
        self.set(datetime(2026, 7, 1, 12, tzinfo=UTC))

    def set(self, moment: datetime) -> None:
        self.moment = moment
        # Replaced in one step, so that the app never reads half a file.
        new = self.path.with_suffix(".new")
        new.write_text(str(moment.timestamp()))
        new.replace(self.path)

    def advance(self, **duration: float) -> None:
        self.set(self.moment + timedelta(**duration))

    def app_is_done(self, patience_seconds: float) -> bool:
        """Waits until Tourtape has done in the background all that is due at this time. It never
        is if it waits for a service that hangs."""
        deadline = time.monotonic() + patience_seconds
        done = self.path.with_suffix(".done")
        while not (done.exists() and done.read_text() == self.path.read_text()):
            if time.monotonic() > deadline:
                return False
            time.sleep(0.002)
        return True


@cache
def _starter() -> subprocess.Popen:
    """Starts and stops the apps, see serve.py. It ends with this process, whose pipe it reads."""
    return subprocess.Popen(
        [sys.executable, "-m", "tests.serve"],
        cwd=ROOT,
        # Reading the certificates of all authorities takes longer than the rest of a start, and
        # no fake has one, so tests trust none. And macOS can't be asked for its proxies in a
        # copy of a process.
        env={"PATH": os.environ["PATH"], "SSL_CERT_DIR": str(ROOT), "NO_PROXY": "*"},
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        text=True,
        start_new_session=True,  # Ctrl+C is for this process, which then stops the apps.
    )


_asking = Lock()  # Fakes answer in threads of their own, and a test may stop the app from one.


def _ask(*request: Any) -> Any:
    with _asking:
        starter = _starter()
        starter.stdin.write(json.dumps(request) + "\n")
        starter.stdin.flush()
        answer = starter.stdout.readline()
    assert answer, "What starts the apps has ended"
    return json.loads(answer)


class Tourtape:
    """The app in its own process, on its own port, with its own data folder."""

    def __init__(self, folder: Path, clock: Clock, service_urls: dict[str, str]):
        self.data_dir = folder / "data"
        self.log_file = folder / "log.txt"
        self.clock = clock
        self.service_urls = service_urls
        self.migrations_dir: Path | None = None
        self.timeout_seconds = 10.0  # Long, as a busy computer makes the fakes slow.
        self.setlistfm_requests_a_day = 1440
        self.host_names: list[str] = []
        self.version = __version__
        self.commit = ""
        self.changes = 0
        self.time_zone = "UTC"
        self.pid: int | None = None
        self.url = ""

    def start(self) -> None:
        options = {
            "log_file": str(self.log_file),
            "time_zone": self.time_zone,
            "data_dir": str(self.data_dir),
            "clock": str(self.clock.path),
            "service_urls": self.service_urls,
            "timeout_seconds": self.timeout_seconds,
            "setlistfm_requests_a_day": self.setlistfm_requests_a_day,
            "host_names": self.host_names,
            "version": self.version,
            "commit": self.commit,
            "changes": self.changes,
            "migrations_dir": str(self.migrations_dir) if self.migrations_dir else None,
        }
        self.clock.path.with_suffix(".done").unlink(missing_ok=True)  # That was the last one.
        started = _ask("start", options)
        assert started["port"], f"Tourtape did not start:\n{self.log}"
        self.pid = started["pid"]
        self.url = f"http://127.0.0.1:{started['port']}"

    def stop(self) -> None:
        self._end("stop")

    def kill(self) -> None:
        """Ends it at once, as when the power fails."""
        self._end("kill")

    def _end(self, how: str) -> None:
        # Forgotten first, as a test may restart the app while a fake's thread still ends it.
        pid, self.pid = self.pid, None
        if pid:
            _ask(how, pid)

    def restart(self) -> None:
        self.stop()
        self.start()

    def replace_data(self, database: Path) -> None:
        """Goes on with this database, as after copying one back."""
        self.stop()
        shutil.rmtree(self.data_dir)
        self.data_dir.mkdir()
        shutil.copy(database, self.data_dir / "tourtape.db")
        self.start()

    def stored(self) -> bytes:
        """All that is in the data folder now. The app is frozen meanwhile, as the files next to
        the database come and go."""
        _ask("freeze", self.pid)
        try:
            files = [path for path in self.data_dir.rglob("*") if path.is_file()]
            return b"".join(path.read_bytes() for path in files)
        finally:
            os.kill(self.pid, signal.SIGCONT)

    @property
    def log(self) -> str:
        return self.log_file.read_text()


class Page:
    def __init__(self, response: httpx2.Response):
        self.response = response
        self.status = response.status_code
        self.url = str(response.url)
        self.path = urlsplit(self.url).path

    @cached_property
    def html(self) -> BeautifulSoup:
        """Only read when a test looks at it, as that takes longer than getting the page."""
        return BeautifulSoup(self.response.text, "html.parser")

    @property
    def text(self) -> str:
        return " ".join(self.html.get_text(" ").split())

    @property
    def title(self) -> str:
        return self.html.h1.get_text(" ", strip=True)

    def all(self, selector: str) -> list[Tag]:
        return self.html.select(selector)

    def one(self, selector: str) -> Tag:
        found = self.all(selector)
        assert len(found) == 1, f"{len(found)} of {selector} on {self.url}: {self.text}"
        return found[0]

    def form(self, button: str) -> Tag:
        """The form that the button with this text belongs to."""
        forms = [
            form
            for form in self.all("form")
            if any(b.get_text(" ", strip=True) == button for b in self.controls(form, "button"))
        ]
        assert len(forms) == 1, f"{len(forms)} forms with {button!r} on {self.url}: {self.text}"
        return forms[0]

    def controls(self, form: Tag, selector: str) -> list[Tag]:
        """Those in the form, and those elsewhere on the page that say they belong to it."""
        outside = self.all(f"{selector}[form='{form['id']}']") if form.get("id") else []
        return [*form.select(selector), *outside]


class Browser:
    """Keeps cookies, follows redirects within Tourtape and sends an Origin with each form."""

    def __init__(self, app: Tourtape):
        self.app = app
        self.http = httpx2.Client(timeout=10, trust_env=False)
        self.pages: list[Page] = []
        self.patience_seconds = 20  # For work in the background.

    def _send(self, method: str, url: str, **options) -> Page:
        response = self.http.request(method, url, **options)
        self.pages.append(Page(response))
        while response.is_redirect:
            target = urljoin(url, response.headers["location"])
            if not target.startswith(self.app.url):
                break  # Another site: the test decides what happens there.
            response = self.http.get(target)
            self.pages.append(Page(response))
        return self.pages[-1]

    def open(self, path: str, headers: dict[str, str] | None = None) -> Page:
        return self._send("GET", urljoin(self.app.url, path), headers=headers)

    def post(self, path: str, **fields: str) -> Page:
        """Sends a form that no page offered."""
        origin = {"Origin": self.app.url}
        return self._send("POST", urljoin(self.app.url, path), data=fields, headers=origin)

    def submit(self, page: Page, button: str, **fields: str) -> Page:
        """Fills in the form with this button and presses it, as far as a browser would allow."""
        form = page.form(button)
        data = {}
        for control in form.select("input[name]"):
            kind = control.get("type", "text")
            if kind not in ("radio", "checkbox") or control.has_attr("checked"):
                data[control["name"]] = control.get("value", "")
        for control in form.select("select[name]"):
            chosen = control.select("option[selected]") or control.select("option:not([disabled])")
            data[control["name"]] = chosen[0]["value"]
        for pressed in page.controls(form, "button[name]"):
            if pressed.get_text(" ", strip=True) == button:
                data[pressed["name"]] = pressed["value"]
        for name, value in fields.items():
            controls = form.select(f"[name='{name}']")
            assert controls, f"no field {name!r} in the form with {button!r}"
            if controls[0].get("type") == "radio":
                choices = [c["value"] for c in controls if not c.has_attr("disabled")]
                assert value in choices, f"no choice {value!r}"
            if controls[0].name == "select":
                options = [o["value"] for o in controls[0].select("option:not([disabled])")]
                assert value in options, f"no option {value!r}"
            data[name] = value
        return self._send(
            form["method"].upper(),
            urljoin(page.url, form.get("action", "")),
            headers={"Origin": self.app.url},
            **({"params": data} if form["method"] == "get" else {"data": data}),
        )

    def wait_for(self, path: str, condition: Callable[[Page], bool]) -> Page:
        """Reopens a page until work in the background shows on it."""
        deadline = time.monotonic() + self.patience_seconds
        while True:
            page = self.open(path)
            if condition(page):
                return page
            assert time.monotonic() < deadline, f"still waiting for {path}: {page.text}"
            time.sleep(0.02)
