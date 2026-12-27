"""The connection to setlist.fm: its key, its limits, and reading shows."""

import logging
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any

import httpx2

from tourtape import __version__, settings
from tourtape.database import Database
from tourtape.runtime import Runtime

log = logging.getLogger(__name__)

SITE = "https://www.setlist.fm/"
KEY = "setlistfm_key"
NEW_KEY = "setlistfm_new_key"  # Entered, but not accepted yet.
REQUESTS = "setlistfm_requests"

GAP = timedelta(seconds=0.55)  # At most two requests a second, with some room.
WAIT_WHEN_TOO_FAST = timedelta(seconds=5)
LONGEST_WAIT_WHEN_TOO_FAST = timedelta(seconds=60)


class SetlistFmError(Exception):
    """Something went wrong. The message is meant for the user."""


class Unreachable(SetlistFmError):
    """No usable answer. It says nothing about the shows."""


class KeyMissing(SetlistFmError):
    def __init__(self) -> None:
        super().__init__("Tourtape needs a setlist.fm key to read shows.")


class KeyRefused(SetlistFmError):
    def __init__(self) -> None:
        super().__init__("setlist.fm refused this key.")


class LimitReached(SetlistFmError):
    """No more requests today. The limit starts anew at midnight UTC."""

    def __init__(self) -> None:
        super().__init__("The daily limit of setlist.fm is reached. It ends at midnight UTC.")


class NotUnderstood(SetlistFmError):
    def __init__(self) -> None:
        super().__init__("Tourtape doesn't understand the answer of setlist.fm.")


@dataclass(frozen=True)
class SongPlayed:
    title: str
    original_artist: str | None  # Of a cover.
    original_artist_mbid: str | None
    encore: bool


@dataclass(frozen=True)
class Show:
    id: str
    artist_mbid: str
    day: date
    tour_label: str | None
    setlist: tuple[SongPlayed, ...]  # Without recorded intros and outros.
    credit_url: str  # Where setlist.fm shows this artist's setlists.


class SetlistFm:
    """One of these exists while the app runs, so its limits hold for everything in it."""

    def __init__(self, runtime: Runtime, database: Database):
        self._api = runtime.service_url("setlistfm", "https://api.setlist.fm") + "/rest/1.0"
        self._clock = runtime.clock
        self._database = database
        self.requests_a_day = runtime.setlistfm_requests_a_day
        self._lock = threading.Lock()  # One request at a time. Guards the field below.
        self._quiet_until: datetime | None = None
        # Redirects are never followed: they could carry the key to another address.
        self._http = httpx2.Client(
            follow_redirects=False,
            timeout=runtime.timeout_seconds,
            headers={"Accept": "application/json", "User-Agent": f"Tourtape/{__version__}"},
        )

    # The key

    def key(self) -> str | None:
        """The key in use. Never show or log it."""
        return self._setting(KEY)

    def has_new_key(self) -> bool:
        """Whether a key was entered that setlist.fm hasn't accepted yet."""
        return self._setting(NEW_KEY) is not None

    def enter_key(self, key: str) -> None:
        """Keeps a key until it is tested. The one in use stays in use meanwhile."""
        with self._database.write() as conn:
            settings.put(conn, NEW_KEY, key)

    def test_new_key(self) -> None:
        """Puts the entered key in use if setlist.fm accepts it, and raises otherwise."""
        key = self._setting(NEW_KEY)
        if key is None:
            raise KeyMissing
        self._ask("/search/artists", {"artistName": "Sample", "p": 1}, key)
        with self._database.write() as conn:
            settings.put(conn, KEY, key)
            if settings.get(conn, NEW_KEY) == key:
                settings.remove(conn, NEW_KEY)

    def _setting(self, name: str) -> str | None:
        with self._database.read() as conn:
            return settings.get(conn, name)

    # Reading shows

    def shows(self, artist_mbid: str) -> Iterator[list[Show]]:
        """An artist's shows, page by page, newest first. Future shows are among them."""
        return self._pages(f"/artist/{artist_mbid}/setlists", {})

    def search_tour(self, artist_mbid: str, label: str) -> Iterator[list[Show]]:
        """Shows whose tour label looks like this one. The search is fuzzy, so filter them."""
        return self._pages("/search/setlists", {"artistMbid": artist_mbid, "tourName": label})

    def _pages(self, path: str, params: dict[str, str]) -> Iterator[list[Show]]:
        page, pages = 1, 1
        while page <= pages:
            answer = self._ask(path, {**params, "p": page})
            if answer is None:
                if page == 1:
                    return
                raise Unreachable("setlist.fm sent only a part of the shows.")
            try:
                shows = [_show(row) for row in answer["setlist"]]
                pages = -(-int(answer["total"]) // int(answer["itemsPerPage"]))
            except (AttributeError, ArithmeticError, LookupError, TypeError, ValueError) as error:
                log.exception("Unexpected answer")
                raise NotUnderstood from error
            yield shows
            page += 1

    # Requests

    def requests_today(self) -> int:
        """How many requests were sent since midnight UTC, when setlist.fm starts to count."""
        with self._database.read() as conn:
            return self._count(settings.get(conn, REQUESTS))

    def _count(self, saved: dict | None) -> int:
        return saved["count"] if saved and saved["day"] == self._today() else 0

    def _today(self) -> str:
        return self._clock.now().astimezone(UTC).date().isoformat()

    def _ask(self, path: str, params: dict[str, Any], key: str | None = None) -> dict | None:
        """The answer, or None for "not found", which also means that there are no shows."""
        key = key or self.key()
        if not key:
            raise KeyMissing
        response = self._send(path, params, key)
        if response.status_code == 429:
            # Too many in a second, or too many today. The answer doesn't say which.
            response = self._send(path, params, key)
            if response.status_code == 429:
                raise LimitReached
        if response.status_code in (401, 403):
            raise KeyRefused
        if response.status_code == 404:
            return None
        if not response.is_success:
            raise Unreachable(
                f"Tourtape can't reach setlist.fm. It answered with error {response.status_code}."
            )
        try:
            answer = response.json()
        except ValueError:
            answer = None
        if not isinstance(answer, dict):
            raise NotUnderstood
        return answer

    def _send(self, path: str, params: dict[str, Any], key: str) -> httpx2.Response:
        with self._lock:
            self._wait_for_turn()
            with self._database.write() as conn:
                sent = self._count(settings.get(conn, REQUESTS))
                if sent >= self.requests_a_day:
                    raise LimitReached
                settings.put(conn, REQUESTS, {"day": self._today(), "count": sent + 1})
            pause = GAP
            try:
                response = self._http.get(
                    self._api + path, params=params, headers={"x-api-key": key}
                )
                if response.status_code == 429:
                    pause = _retry_after(response)
                return response
            except httpx2.HTTPError as error:
                raise Unreachable("Tourtape can't reach setlist.fm.") from error
            finally:
                # Counted from the answer, because requests don't all travel equally fast.
                self._quiet_until = self._clock.now() + pause

    def _wait_for_turn(self) -> None:
        if self._quiet_until:
            # Not longer than the longest pause, in case the clock was set back.
            latest = self._clock.now() + LONGEST_WAIT_WHEN_TOO_FAST
            self._clock.wait_until(min(self._quiet_until, latest))


def _retry_after(response: httpx2.Response) -> timedelta:
    asked = response.headers.get("retry-after", "")
    wait = timedelta(seconds=int(asked)) if re.fullmatch(r"[0-9]{1,6}", asked) else timedelta(0)
    return min(max(wait, WAIT_WHEN_TOO_FAST), LONGEST_WAIT_WHEN_TOO_FAST)


def _show(row: dict) -> Show:
    artist = row["artist"]
    # The documentation has the sets directly in the show. The real answers don't.
    sets = (row.get("sets") or row).get("set") or []
    return Show(
        id=str(row["id"]),
        artist_mbid=artist["mbid"].lower(),
        day=datetime.strptime(row["eventDate"], "%d-%m-%Y").date(),
        tour_label=(row.get("tour") or {}).get("name") or None,
        setlist=tuple(
            _song(song, encore=bool(part.get("encore")))
            for part in sets
            for song in part.get("song") or []
            if song.get("name", "").strip() and not song.get("tape")
        ),
        credit_url=_link(artist.get("url")) or _link(row.get("url")) or SITE,
    )


def _song(song: dict, encore: bool) -> SongPlayed:
    original = song.get("cover") or {}
    return SongPlayed(
        title=song["name"].strip(),
        original_artist=original.get("name") or None,
        original_artist_mbid=(original.get("mbid") or "").lower() or None,
        encore=encore,
    )


def _link(url: str | None) -> str | None:
    """The address, if it is one of setlist.fm. It ends up in a page."""
    return url if url and url.startswith(SITE) else None
