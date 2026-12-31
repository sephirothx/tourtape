"""Asks MusicBrainz which albums of an artist have a song, for when Lidarr doesn't know one.

It needs no key. It wants at most one request a second, and often turns most of them away. Nothing
here waits for that, so other work can go on in between. What it did answer about a song is kept
until the rest is known too.
"""

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

import httpx2

from tourtape import __version__, matching
from tourtape.media_server import AlbumKind
from tourtape.outside import http_client
from tourtape.runtime import Clock, Runtime

log = logging.getLogger(__name__)

# It wants to know whom to tell about trouble with an app, and may block one that doesn't say.
USER_AGENT = f"Tourtape/{__version__} ( https://github.com/sephirothx/tourtape )"
GAP = timedelta(seconds=1.1)
WAIT_WHEN_BUSY = timedelta(seconds=2)
LONGEST_WAIT = timedelta(minutes=1)
MOST = 100  # Entries in one answer.
MOST_ALBUMS = 50  # Whose editions are looked at.


class MusicBrainzError(Exception):
    """No usable answer. The message is meant for the user."""


class NoAnswerForSong(MusicBrainzError):
    """It answered, but not in a usable way. Another song can still work."""


class Busy(MusicBrainzError):
    """It turned a request away. Asking about the same song again goes on from there."""

    def __init__(self, wait: timedelta, got_further: bool):
        super().__init__("MusicBrainz is too busy to answer.")
        self.wait = wait
        self.got_further = got_further  # It answered something since the last time.


class NotYet(Exception):
    """The next request has to wait. Asking about the same song again goes on from there."""

    def __init__(self, until: datetime):
        super().__init__()
        self.until = until


class NotWanted(Exception):
    """The caller didn't want the answer any more, so nothing else was asked."""


@dataclass(frozen=True)
class Album:
    mbid: str  # Lidarr knows the album under the same one.
    title: str
    kind: AlbumKind
    types: str  # Such as "Album, Live".
    released: str | None  # A day, or only a month or a year.


@dataclass(frozen=True)
class Track:
    title: str
    kind: AlbumKind  # Of the album, or of the recording: a live one can be on a single too.
    album: Album


class MusicBrainz:
    def __init__(self, runtime: Runtime):
        self._api = runtime.service_url("musicbrainz", "https://musicbrainz.org")
        self._clock: Clock = runtime.clock
        self._http = http_client(
            runtime.timeout_seconds, {"Accept": "application/json", "User-Agent": USER_AGENT}
        )
        # Only the background uses this, so there is one song at a time.
        self._song: tuple[str, str] | None = None
        self._answers: dict[str, list[dict]] = {}  # About this song, by the query.
        self._got_further = False
        self._quiet_until = self._clock.now()

    def tracks(self, artist_mbid: str, song: str, still_wanted: Callable[[], bool]) -> list[Track]:
        """The tracks with about this title on official albums by this artist alone.

        An album counts only if more than half of its editions have the song. Otherwise only
        special ones may have it, and Lidarr could get one without it. Raises NotWanted if
        `still_wanted` says no before a request, and NotYet if it is too soon for one.
        """
        if self._song != (artist_mbid, song):
            self._song, self._answers = (artist_mbid, song), {}
        try:
            tracks = self._look_for(artist_mbid, song, still_wanted)
        except Busy, NotYet:
            raise
        except Exception:
            self._song = None  # The answers may be why.
            raise
        self._song = None  # Next time they can be different.
        return tracks

    def _look_for(
        self, artist_mbid: str, song: str, still_wanted: Callable[[], bool]
    ) -> list[Track]:
        wanted = f"recording:{_quoted(song)} AND arid:{artist_mbid} AND status:official"
        # Bands can have hundreds of live recordings of a song, so these come only if need be.
        rows, tracks = [], []
        for query in (f"{wanted} NOT comment:live", wanted):
            rows += self._ask("recording", query, "recordings", still_wanted)
            tracks = self._understand(
                lambda rows=rows: self._on_albums(rows, artist_mbid, song, still_wanted)
            )
            if any(track.kind < AlbumKind.LIVE for track in tracks):
                break
        return tracks

    def _on_albums(
        self,
        recordings: list[dict],
        artist_mbid: str,
        song: str,
        still_wanted: Callable[[], bool],
    ) -> list[Track]:
        editions: dict[str, set[str]] = {}
        found: dict[tuple[str, str, AlbumKind], None] = {}  # In the order of the answer.
        for recording in recordings:
            if recording.get("video"):
                continue
            title = recording["title"]
            if not matching.is_about(song, title):
                continue
            kind = matching.version_of(title, recording.get("disambiguation") or "")
            for release in recording.get("releases") or []:
                by = [credit["artist"]["id"] for credit in release.get("artist-credit") or []]
                if release.get("status") == "Official" and by == [artist_mbid]:
                    album = release["release-group"]["id"]
                    editions.setdefault(album, set()).add(release["id"])
                    found[album, title, kind] = None
        if not editions:
            return []
        ids = " OR ".join(list(editions)[:MOST_ALBUMS])
        albums = {}
        for row in self._ask("release-group", f"rgid:({ids})", "release-groups", still_wanted):
            official = [r for r in row.get("releases") or [] if r.get("status") == "Official"]
            if row["id"] in editions and 2 * len(editions[row["id"]]) > len(official):
                albums[row["id"]] = _album(row)
        return [
            Track(title, max(kind, albums[album].kind), albums[album])
            for album, title, kind in found
            if album in albums
        ]

    def _ask(self, what: str, query: str, key: str, still_wanted: Callable[[], bool]) -> list[dict]:
        if query in self._answers:
            return self._answers[query]
        # Longer than the gap means that the clock was set back.
        if timedelta(0) < self._quiet_until - self._clock.now() <= GAP:
            raise NotYet(self._quiet_until)
        if not still_wanted():
            raise NotWanted
        params = {"query": query, "fmt": "json", "limit": str(MOST)}
        try:
            response = self._http.get(f"{self._api}/ws/2/{what}", params=params)
        except httpx2.HTTPError as error:
            raise MusicBrainzError("Tourtape can't reach MusicBrainz.") from error
        finally:
            self._quiet_until = self._clock.now() + GAP
        if response.status_code in (429, 503):
            got_further, self._got_further = self._got_further, False
            raise Busy(_retry_after(response), got_further)
        if not response.is_success:
            # These are about the question. Any other, such as 403, would come for every song.
            only_this = response.status_code in (400, 404, 414)
            raise (NoAnswerForSong if only_this else MusicBrainzError)(
                f"MusicBrainz answered with error {response.status_code}."
            )
        self._answers[query] = self._understand(lambda: list(response.json()[key]))
        self._got_further = True
        return self._answers[query]

    @staticmethod
    def _understand[T](read: Callable[[], T]) -> T:
        try:
            return read()
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            log.exception("Unexpected answer of MusicBrainz")
            raise NoAnswerForSong("Tourtape doesn't understand the answer of MusicBrainz.") from (
                error
            )


def _quoted(text: str) -> str:
    """As a phrase in the language of its search."""
    return '"' + re.sub(r'(["\\])', r"\\\1", text) + '"'


def _album(row: dict) -> Album:
    primary, secondary = row.get("primary-type"), list(row.get("secondary-types") or [])
    return Album(
        mbid=row["id"],
        title=row["title"],
        kind=AlbumKind.of(primary, secondary),
        types=", ".join([primary or "Unknown", *secondary]),
        released=row.get("first-release-date") or None,
    )


def _retry_after(response: httpx2.Response) -> timedelta:
    asked = response.headers.get("retry-after", "")
    wait = timedelta(seconds=int(asked)) if re.fullmatch(r"[0-9]{1,6}", asked) else timedelta(0)
    return min(max(wait, WAIT_WHEN_BUSY), LONGEST_WAIT)
