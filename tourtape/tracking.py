"""The tracked artists, and reading their latest tours.

An artist waits to be read as long as `read_at` is NULL in the database, so a restart loses
nothing. checks.py decides when each one is read.
"""

import json
import logging
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum
from hashlib import sha256

from tourtape import entries, results
from tourtape import solos as known_solos
from tourtape.database import Database
from tourtape.playlists import Playlists
from tourtape.runtime import Clock
from tourtape.setlistfm import (
    KeyMissing,
    KeyRefused,
    LimitReached,
    Page,
    SetlistFm,
    SetlistFmError,
    Show,
    Unreachable,
)
from tourtape.tours import Song, Tour, solos, usable, work_out

log = logging.getLogger(__name__)

SHOWS_TO_LOOK_BACK = 100
ENDED_AFTER = timedelta(days=60)
TRY_AGAIN_AFTER = timedelta(minutes=15)
SHOWS_TO_COMPARE = 10  # At least so many are needed to see what changed. Usually one page.
# A week. Half a day less, as an artist's turn doesn't come at the same minute each time.
WHOLE_READING_AFTER = timedelta(days=6, hours=12)
AWAY_AFTER = 3  # So many artists in a row without an answer mean that setlist.fm is away.


class ShowsGone(SetlistFmError):
    def __init__(self) -> None:
        super().__init__("setlist.fm lists none of their shows now, so the tour stays as it was.")


class State(StrEnum):
    NOT_TRACKED = "Not tracked"
    WAITING = "Waiting for the first check"
    NO_TOUR = "No tour found"
    ON_TOUR = "On tour"
    ENDED = "Tour ended"
    EARLIER = "Earlier tour"


@dataclass(frozen=True)
class Artist:
    mbid: str
    name: str


@dataclass(frozen=True)
class Status:
    """What is known about an artist's latest tour."""

    name: str | None  # None if the artist isn't tracked.
    state: State
    waiting: bool  # For their shows to be read, for the first time or again.
    tour: Tour | None

    @property
    def tracked(self) -> bool:
        return self.name is not None


@dataclass(frozen=True)
class HeldTour:
    """A tour that Tourtape read at some time, and whose it is."""

    artist_mbid: str
    artist: str
    tracked: bool
    latest: bool
    state: State
    tour: Tour


@dataclass(frozen=True)
class Trouble:
    message: str
    key_needed: bool
    stops_all: bool  # Not only this artist.
    not_tried: bool  # It wasn't the artist's turn yet, because of the key or the limit.
    since: datetime
    until: datetime  # When Tourtape tries again.

    def is_over(self, now: datetime) -> bool:
        # Before `since` means that the clock was set back.
        return not self.since <= now < self.until


class Tracking:
    def __init__(
        self,
        database: Database,
        setlistfm: SetlistFm,
        playlists: Playlists,
        clock: Clock,
        wake: threading.Event,
    ):
        self._database = database
        self._playlists = playlists
        self._setlistfm = setlistfm
        self._clock = clock
        self._wake = wake  # Set when there may be something new to read.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: Trouble | None = None  # It stops all reading.
        self._failed: dict[str, Trouble] = {}  # It stops one artist, by MusicBrainz ID.
        self._without_answer: set[str] = set()  # Artists in a row for whom there was none.

    def track(self, mbid: str, name: str) -> None:
        """Reads the artist's latest tour in the background. Returns at once."""
        with self._database.write() as conn:
            now = self._clock.now()
            added = conn.execute(
                "INSERT INTO tracked_artists (mbid, name, tracked_at) VALUES (?, ?, ?)"
                " ON CONFLICT DO NOTHING",
                [mbid, name, now.isoformat()],
            )
            if added.rowcount:
                entries.by_user(conn, now, "You started to track this artist.", mbid, name)
        with self._lock:
            self._failed.pop(mbid, None)
        self._wake.set()

    def untrack(self, mbid: str) -> None:
        """What is known about the tour stays."""
        with self._database.write() as conn:
            gone = conn.execute(
                "DELETE FROM tracked_artists WHERE mbid = ? RETURNING name", [mbid]
            ).fetchall()
            for row in gone:
                message = "You stopped tracking this artist."
                entries.by_user(conn, self._clock.now(), message, mbid, row["name"])
            entries.end(
                conn, *(entries.about(work, mbid) for work in ("tour", "reading", "rebuild"))
            )
            # Without anything left to try, an outage can't be noticed any more.
            if not conn.execute("SELECT 1 FROM tracked_artists WHERE read_at IS NULL").fetchone():
                entries.end(conn, entries.SETLISTFM)
            if not conn.execute(
                "SELECT 1 FROM tracked_artists WHERE rebuild_request IS NOT NULL"
            ).fetchone():
                entries.end(conn, entries.MEDIA_SERVER)

    def go_on(self) -> None:
        """Tries again at once what failed before."""
        with self._lock:
            self._trouble = None
            self._without_answer.clear()
            self._failed.clear()
        self._wake.set()

    # What the pages show

    def statuses(self) -> dict[str, Status]:
        """Of all tracked artists, by MusicBrainz ID."""
        with self._database.read() as conn:
            tracked = conn.execute("SELECT * FROM tracked_artists").fetchall()
            songs = _songs_by_tour(conn)
            tours = {
                row["artist_mbid"]: _tour(row, songs[row["id"]])
                for row in conn.execute("SELECT * FROM tours WHERE latest = 1")
            }
        return {row["mbid"]: self._status(row, tours.get(row["mbid"])) for row in tracked}

    def tours(self) -> list[HeldTour]:
        """Every tour Tourtape holds. First the latest ones, then the earlier ones, newest first."""
        with self._database.read() as conn:
            tracked = {row["mbid"] for row in conn.execute("SELECT mbid FROM tracked_artists")}
            songs = _songs_by_tour(conn)
            rows = conn.execute(
                "SELECT * FROM tours ORDER BY latest DESC, last_day DESC, artist_name, label"
            ).fetchall()
        held = []
        for row in rows:
            tour = _tour(row, songs[row["id"]])
            held.append(
                HeldTour(
                    artist_mbid=row["artist_mbid"],
                    artist=row["artist_name"],
                    tracked=row["artist_mbid"] in tracked,
                    latest=bool(row["latest"]),
                    state=self._tour_state(tour) if row["latest"] else State.EARLIER,
                    tour=tour,
                )
            )
        return held

    def status(self, mbid: str) -> Status:
        with self._database.read() as conn:
            tracked = conn.execute(
                "SELECT * FROM tracked_artists WHERE mbid = ?", [mbid]
            ).fetchone()
            return self._status(tracked, _latest_tour(conn, mbid))

    def _status(self, tracked: sqlite3.Row | None, tour: Tour | None) -> Status:
        if not tracked:
            return Status(None, State.NOT_TRACKED, False, tour)
        waiting = tracked["read_at"] is None
        without_tour = State.WAITING if waiting else State.NO_TOUR
        state = self._tour_state(tour) if tour else without_tour
        return Status(tracked["name"], state, waiting, tour)

    def _tour_state(self, tour: Tour) -> State:
        ended = self._today() - tour.last_day > ENDED_AFTER
        return State.ENDED if ended else State.ON_TOUR

    def trouble(self, mbid: str | None = None) -> Trouble | None:
        """Why nothing can be read now, or why this artist can't."""
        with self._lock:
            return self._trouble or (self._failed.get(mbid) if mbid else None)

    # Reading. Only the thread of the checks does this (see checks.py).

    def next_waiting(self) -> tuple[Artist | None, datetime]:
        """The tracked artist to read for the first time now, or when to look again."""
        now = self._clock.now()
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        if trouble and not trouble.is_over(now):
            return None, trouble.until
        with self._database.read() as conn:
            rows = conn.execute(
                "SELECT mbid, name FROM tracked_artists WHERE read_at IS NULL"
                # Those that failed go last, so that they never keep the others waiting.
                " ORDER BY tried_at NULLS FIRST, tracked_at, mbid"
            ).fetchall()
        for row in rows:
            earlier = failed.get(row["mbid"])
            if not earlier or earlier.is_over(now):
                return Artist(row["mbid"], row["name"]), now
        retries = [failed[row["mbid"]].until for row in rows]
        return None, min(retries, default=now + timedelta(days=1))

    def read(self, artist: Artist) -> Trouble | bool:
        """Reads an artist's newest shows, and the whole tour if that is due. Asks for the
        rebuild of the tour playlist, unless reading failed.

        False if it should be tried again at once, or the artist isn't tracked any more.
        """
        key = self._setlistfm.key()
        try:
            done = self._read(artist.mbid)
        except Exception as error:
            if isinstance(error, SetlistFmError):
                log.warning("Could not read the shows of %s: %s", artist.name, error)
                message = str(error)
            else:
                log.exception("Could not read the shows of %s", artist.name)
                message = "Something went wrong while reading the shows."
            return self._remember_trouble(artist.mbid, error, message, key)
        with self._lock:
            self._trouble = None
            self._failed.pop(artist.mbid, None)
            self._without_answer.clear()
        return done

    def _read(self, mbid: str) -> bool:
        """Raises unless everything could be read, so half a tour is never kept. False if the
        artist isn't tracked now."""
        with self._database.read() as conn:
            row = conn.execute("SELECT * FROM tracked_artists WHERE mbid = ?", [mbid]).fetchone()
        if not row:
            return False
        known = self.status(mbid).tour
        today = self._today()
        listed = _Listed(self._setlistfm.shows(mbid), mbid, today)
        while len(listed.past()) < SHOWS_TO_COMPARE and listed.read_on():
            pass
        if known and not listed.shows:
            raise ShowsGone
        marks = listed.marks()
        before = json.loads(row["newest_shows"] or "[]")
        if not (_differ(before, marks) or self._is_whole_reading_due(row["read_at"], known)):
            # The longer list tells more, and its newest part is the same.
            return self._save(mbid, max(before, marks, key=len))
        return self._save(mbid, marks, self._read_latest_tour(listed, known), whole=True)

    def _is_whole_reading_due(self, read_at: str | None, tour: Tour | None) -> bool:
        if not read_at:
            return True
        if not tour or self._tour_state(tour) == State.ENDED:
            return False
        since = self._clock.now() - datetime.fromisoformat(read_at)
        return not timedelta(0) <= since < WHOLE_READING_AFTER

    def _read_latest_tour(
        self, listed: _Listed, known: Tour | None
    ) -> tuple[str | None, list[Show]] | None:
        """The tour label and all shows of the tour, or no shows if there is none.

        None if the known tour stays as it is, because it was too many shows ago to read it.
        """
        found_label = self._find_label(listed)
        if not found_label and not known:
            return None, []
        # A known tour is still the latest one if it was more shows ago than that.
        label = found_label or known.label
        found = {
            show.id: show
            for page in self._setlistfm.search_tour(listed.mbid, label)
            for show in page.shows
        }
        if not any(show.tour_label == label for show in found.values()):
            # The search doesn't know this label, so only the artist's list tells the whole tour.
            if not found_label:
                return None
            while listed.shows_since(label) < SHOWS_TO_LOOK_BACK and listed.read_on():
                pass
        shows = [
            show
            # The artist's own list comes last, so it wins: the search can be behind.
            for show in (found | listed.shows).values()
            if show.tour_label == label
            and show.artist_mbid == listed.mbid
            and usable(show, listed.today)
        ]
        return label, shows

    def _find_label(self, listed: _Listed) -> str | None:
        """The label of the newest show that has one and has songs."""
        while True:
            past = listed.past()
            for show in past[:SHOWS_TO_LOOK_BACK]:
                if show.tour_label and usable(show, listed.today):
                    return show.tour_label
            if len(past) >= SHOWS_TO_LOOK_BACK or not listed.read_on():
                return None

    def _save(
        self,
        mbid: str,
        marks: list[str],
        found: tuple[str | None, list[Show]] | None = None,
        *,
        whole: bool = False,
    ) -> bool:
        """`whole` if the whole tour was read, and `found` what that gave, if the tour doesn't
        stay as it is. Returns False if the artist isn't tracked now."""
        moment = self._clock.now()
        now = moment.isoformat()
        with self._database.write() as conn:
            saved = conn.execute(
                "UPDATE tracked_artists SET tried_at = ?, newest_shows = ? WHERE mbid = ?",
                [now, json.dumps(marks), mbid],
            )
            if not saved.rowcount:
                return False
            if whole:
                conn.execute("UPDATE tracked_artists SET read_at = ? WHERE mbid = ?", [now, mbid])
            if found:
                label, shows = found
                before = _latest_tour(conn, mbid)
                conn.execute("UPDATE tours SET latest = 0 WHERE artist_mbid = ?", [mbid])
                if label and shows:
                    in_library = known_solos.in_library(conn, mbid)
                    _save_tour(conn, mbid, work_out(label, shows, in_library))
                change = results.about_tour(before, _latest_tour(conn, mbid))
                results.tell(conn, moment, mbid, change)
                known_solos.remember(conn, mbid, solos(shows))
                conn.execute(
                    "UPDATE tours SET artist_name ="
                    " (SELECT name FROM tracked_artists WHERE mbid = ?) WHERE artist_mbid = ?",
                    [mbid, mbid],
                )
            # Even if the tour is the same: the library may have more of its songs by now.
            self._playlists.ask(conn, mbid)
            if not _latest_tour(conn, mbid):
                entries.end(conn, entries.about("tour", mbid))  # No rebuild will do it.
        return True

    def _remember_trouble(
        self, mbid: str, error: Exception, message: str, key: str | None
    ) -> Trouble | bool:
        now = self._clock.now()
        key_needed = isinstance(error, KeyMissing | KeyRefused)
        stops_all = not_tried = key_needed or isinstance(error, LimitReached)
        until = now + TRY_AGAIN_AFTER
        if isinstance(error, LimitReached):
            # A minute later, in case the clocks differ.
            until = datetime.combine(now.date() + timedelta(days=1), time(0, 1), UTC)
        with self._lock:
            if self._setlistfm.key() != key:
                return False  # Another key is in use by now, so try again at once.
            if isinstance(error, Unreachable):
                # It can be about this artist only, until it happens with several in a row.
                self._without_answer.add(mbid)
                stops_all = len(self._without_answer) >= AWAY_AFTER
            else:
                self._without_answer.clear()
            trouble = Trouble(message, key_needed, stops_all, not_tried, now, until)
            self._failed[mbid] = trouble
            self._trouble = trouble if stops_all else None
        if not not_tried:  # Otherwise they stay first.
            with self._database.write() as conn:
                conn.execute(
                    "UPDATE tracked_artists SET tried_at = ? WHERE mbid = ?",
                    [now.isoformat(), mbid],
                )
        return trouble

    def _today(self) -> date:
        return self._clock.now().astimezone(UTC).date()


class _Listed:
    """An artist's own list of shows, read from setlist.fm only as far as it is needed."""

    def __init__(self, pages: Iterator[Page], mbid: str, today: date):
        self._pages = pages
        self._complete = False
        self.mbid = mbid
        self.today = today
        self.shows: dict[str, Show] = {}  # By ID, as shows can move to the next page meanwhile.

    def read_on(self) -> bool:
        """Reads the next page. False if there is none."""
        page = None if self._complete else next(self._pages, None)
        self._complete = not page or page.last
        if page:
            self.shows |= {show.id: show for show in page.shows}
        return page is not None

    def past(self) -> list[Show]:
        """Those that were read and aren't in the future, newest first."""
        past = [
            s for s in self.shows.values() if s.day <= self.today and s.artist_mbid == self.mbid
        ]
        return sorted(past, key=lambda show: (show.day, show.id), reverse=True)

    def shows_since(self, label: str) -> int:
        """How many shows in a row, from the oldest one read, don't have this label."""
        count = 0
        for show in reversed(self.past()):
            if show.tour_label == label:
                break
            count += 1
        return count

    def marks(self) -> list[str]:
        """One for each show, newest first, which changes with its songs, day or tour label."""
        marks = [
            sha256(repr((s.id, s.day, s.tour_label, s.setlist)).encode()).hexdigest()[:12]
            for s in self.past()
        ]
        return [*marks, "end"] if self._complete else marks


def _differ(before: list[str], now: list[str]) -> bool:
    """Whether one of the newest shows changed. How many were read doesn't matter, because
    every future show that is announced moves one off the page."""
    both = min(len(before), len(now))
    return not both or before[:both] != now[:both]


def _save_tour(conn: sqlite3.Connection, mbid: str, tour: Tour) -> None:
    [tour_id] = conn.execute(
        "INSERT INTO tours (artist_mbid, label, latest, shows, first_day, last_day, credit_url)"
        " VALUES (?, ?, 1, ?, ?, ?, ?)"
        " ON CONFLICT (artist_mbid, label) DO UPDATE SET latest = 1, shows = excluded.shows,"
        " first_day = excluded.first_day, last_day = excluded.last_day,"
        " credit_url = excluded.credit_url"
        " RETURNING id",
        [
            mbid,
            tour.label,
            tour.shows,
            tour.first_day.isoformat(),
            tour.last_day.isoformat(),
            tour.credit_url,
        ],
    ).fetchone()
    conn.execute("DELETE FROM tour_songs WHERE tour_id = ?", [tour_id])
    conn.executemany(
        "INSERT INTO tour_songs (tour_id, number, title, original_artist, original_artist_mbid,"
        " shows, position, encore_share, typical) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(tour_id, number, *astuple(song)) for number, song in enumerate(tour.songs)],
    )


def name_of(conn: sqlite3.Connection, mbid: str) -> str | None:
    """Of an artist who is tracked, or whose tour is known."""
    row = conn.execute(
        "SELECT name FROM tracked_artists WHERE mbid = ?1"
        " UNION ALL SELECT artist_name FROM tours WHERE artist_mbid = ?1 AND latest = 1",
        [mbid],
    ).fetchone()
    return row and row["name"]


def _latest_tour(conn: sqlite3.Connection, mbid: str) -> Tour | None:
    row = conn.execute(
        "SELECT * FROM tours WHERE artist_mbid = ? AND latest = 1", [mbid]
    ).fetchone()
    return row and _tour(
        row,
        conn.execute("SELECT * FROM tour_songs WHERE tour_id = ? ORDER BY number", [row["id"]]),
    )


def _songs_by_tour(conn: sqlite3.Connection) -> dict[int, list[sqlite3.Row]]:
    songs = defaultdict(list)
    for song in conn.execute("SELECT * FROM tour_songs ORDER BY tour_id, number"):
        songs[song["tour_id"]].append(song)
    return songs


def _tour(row: sqlite3.Row, songs: Iterable[sqlite3.Row]) -> Tour:
    return Tour(
        label=row["label"],
        shows=row["shows"],
        first_day=date.fromisoformat(row["first_day"]),
        last_day=date.fromisoformat(row["last_day"]),
        credit_url=row["credit_url"],
        songs=tuple(
            Song(
                title=song["title"],
                original_artist=song["original_artist"],
                original_artist_mbid=song["original_artist_mbid"],
                shows=song["shows"],
                position=song["position"],
                encore_share=song["encore_share"],
                typical=bool(song["typical"]),
            )
            for song in songs
        ),
    )
