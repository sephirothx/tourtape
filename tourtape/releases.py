"""Which version this is, and whether a newer one was released.

An image can't know the name it was pulled by, as a release is published as `edge` too. It knows
how many changes it has since the release of its number. With any, it is from `edge`, or that
change's own `sha-` image.

GitHub is asked only if the user turned that on: at once, and then once a day by the thread of the
checks (see checks.py).
"""

import logging
import re
import sqlite3
from datetime import datetime, timedelta

import httpx2

from tourtape import settings
from tourtape.database import Database
from tourtape.outside import http_client
from tourtape.runtime import Runtime

log = logging.getLogger(__name__)

LOOKS = "looks_for_releases"  # Whether the user turned it on.
FOUND = "newest_release"  # Forgotten when the user turns it off.
LOOK_AGAIN_AFTER = timedelta(days=1)
TRY_AGAIN_AFTER = timedelta(hours=1)
PAGES = "https://github.com/sephirothx/tourtape"


class Releases:
    def __init__(self, runtime: Runtime, database: Database):
        self._api = runtime.service_url("github", "https://api.github.com")
        self._clock = runtime.clock
        self._database = database
        self.number = runtime.version
        self.commit = runtime.commit[:7]
        self.changes = runtime.changes  # Since the release of this number.
        self.notes_url = (
            f"{PAGES}/blob/{runtime.commit}/CHANGELOG.md"
            if self.changes
            else notes_url(self.number)
        )
        self._http = http_client(runtime.timeout_seconds, {"Accept": "application/vnd.github+json"})

    def looks(self, conn: sqlite3.Connection) -> bool:
        return settings.get(conn, LOOKS, False)

    def turn(self, conn: sqlite3.Connection, *, on: bool) -> None:
        settings.put(conn, LOOKS, on)
        if not on:
            settings.remove(conn, FOUND)

    def newer(self, conn: sqlite3.Connection) -> str | None:
        """The number of a newer release, if one was found."""
        number = settings.get(conn, FOUND, {}).get("number")
        return number if number and _parts(number) > _parts(self.number) else None

    def failed(self, conn: sqlite3.Connection) -> bool:
        """Whether GitHub gave no usable answer the last time."""
        return settings.get(conn, FOUND, {}).get("failed", False)

    def do_next(self) -> datetime | None:
        """Asks GitHub if it is time to. Otherwise returns when to look again."""
        now = self._clock.now()
        with self._database.read() as conn:
            if not self.looks(conn):
                return now + LOOK_AGAIN_AFTER
            found = settings.get(conn, FOUND)
        if found:
            tried_at = datetime.fromisoformat(found["tried_at"])
            again_at = tried_at + (TRY_AGAIN_AFTER if found["failed"] else LOOK_AGAIN_AFTER)
            if tried_at <= now < again_at:  # The clock can have been set back.
                return again_at
        self.look()
        return None

    def look(self) -> None:
        """Asks GitHub now. If that fails, what was found before stays."""
        try:
            number, failed = self._newest(), False
        except (httpx2.HTTPError, AttributeError, LookupError, TypeError, ValueError) as error:
            log.warning("Couldn't ask GitHub for the newest release: %r", error)
            number, failed = None, True
        with self._database.write() as conn:
            if not self.looks(conn):  # Turned off meanwhile.
                return
            if failed:
                number = settings.get(conn, FOUND, {}).get("number")
            tried_at = self._clock.now().isoformat()
            settings.put(conn, FOUND, {"number": number, "failed": failed, "tried_at": tried_at})

    def _newest(self) -> str | None:
        response = self._http.get(f"{self._api}/repos/sephirothx/tourtape/releases/latest")
        if response.status_code == 404:
            return None  # There is no release yet.
        if not response.is_success:
            raise ValueError(f"Error {response.status_code}")
        number = response.json()["tag_name"].removeprefix("v")
        _parts(number)  # Raises if it isn't one. Pages link to it.
        return number


def notes_url(number: str) -> str:
    return f"{PAGES}/releases/tag/v{number}"


def _parts(number: str) -> tuple[int, ...]:
    if not re.fullmatch(r"[0-9]{1,6}(\.[0-9]{1,6}){2}", number):
        raise ValueError("Not a version number")
    return tuple(map(int, number.split(".")))
