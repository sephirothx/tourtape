"""The tracked artists, and reading their latest tours in the background.

An artist waits to be read as long as `read_at` is NULL in the database, so a restart loses
nothing. One thread reads them one after the other.
"""

import logging
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Iterable, Iterator
from dataclasses import astuple, dataclass
from datetime import UTC, date, datetime, time, timedelta
from enum import StrEnum

from tourtape import solos as known_solos
from tourtape.database import Database
from tourtape.playlists import Playlists
from tourtape.runtime import Clock
from tourtape.setlistfm import (
    KeyMissing,
    KeyRefused,
    LimitReached,
    NotUnderstood,
    SetlistFm,
    SetlistFmError,
    Show,
)
from tourtape.tours import Song, Tour, solos, usable, work_out

log = logging.getLogger(__name__)

SHOWS_TO_LOOK_BACK = 100
ENDED_AFTER = timedelta(days=60)
TRY_AGAIN_AFTER = timedelta(minutes=15)


class State(StrEnum):
    NOT_TRACKED = "Not tracked"
    WAITING = "Waiting for the first check"
    NO_TOUR = "No tour found"
    ON_TOUR = "On tour"
    ENDED = "Tour ended"
    EARLIER = "Earlier tour"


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
    since: datetime
    until: datetime  # When Tourtape tries again.

    def is_over(self, now: datetime) -> bool:
        # Before `since` means that the clock was set back.
        return not self.since <= now < self.until


class Tracking:
    def __init__(
        self, database: Database, setlistfm: SetlistFm, playlists: Playlists, clock: Clock
    ):
        self._database = database
        self._playlists = playlists
        self._setlistfm = setlistfm
        self._clock = clock
        self._wake = playlists.shows_wanted  # Set when there may be something new to read.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: Trouble | None = None  # It stops all reading.
        self._failed: dict[str, Trouble] = {}  # It stops one artist, by MusicBrainz ID.
        threading.Thread(target=self._read_forever, name="tours", daemon=True).start()

    def track(self, mbid: str, name: str) -> None:
        """Reads the artist's latest tour in the background. Returns at once."""
        with self._database.write() as conn:
            conn.execute(
                "INSERT INTO tracked_artists (mbid, name, tracked_at) VALUES (?, ?, ?)"
                " ON CONFLICT DO NOTHING",
                [mbid, name, self._clock.now().isoformat()],
            )
        with self._lock:
            self._failed.pop(mbid, None)
        self._wake.set()

    def untrack(self, mbid: str) -> None:
        """What is known about the tour stays."""
        with self._database.write() as conn:
            conn.execute("DELETE FROM tracked_artists WHERE mbid = ?", [mbid])

    def go_on(self) -> None:
        """Tries again at once what failed before, because there is a new key."""
        with self._lock:
            self._trouble = None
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
            tour = conn.execute(
                "SELECT * FROM tours WHERE artist_mbid = ? AND latest = 1", [mbid]
            ).fetchone()
            songs = tour and conn.execute(
                "SELECT * FROM tour_songs WHERE tour_id = ? ORDER BY number", [tour["id"]]
            )
            return self._status(tracked, tour and _tour(tour, songs))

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

    # Reading

    def _read_forever(self) -> None:
        while True:
            # Cleared before looking, so that nothing which arrives meanwhile is missed.
            self._wake.clear()
            try:
                wait_until = self._read_next()
            except Exception:
                log.exception("Could not look for artists to read")
                wait_until = self._clock.now() + TRY_AGAIN_AFTER
            if wait_until:
                self._clock.wait_until(wait_until, self._wake)

    def _read_next(self) -> datetime | None:
        """Reads one artist. If there is none to read now, returns when to look again."""
        now = self._clock.now()
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        if trouble and not trouble.is_over(now):
            return trouble.until
        with self._database.read() as conn:
            rows = conn.execute(
                "SELECT mbid, name FROM tracked_artists WHERE read_at IS NULL"
                " ORDER BY tracked_at, mbid"
            ).fetchall()
        # Those that failed go last, so that they never keep the others waiting.
        never = datetime.min.replace(tzinfo=UTC)
        rows.sort(key=lambda row: failed[row["mbid"]].since if row["mbid"] in failed else never)
        for row in rows:
            earlier = failed.get(row["mbid"])
            if not earlier or earlier.is_over(now):
                self._read_artist(row["mbid"], row["name"])
                return None
        retries = [failed[row["mbid"]].until for row in rows]
        return min(retries, default=now + timedelta(days=1))

    def _read_artist(self, mbid: str, name: str) -> None:
        key = self._setlistfm.key()
        try:
            found = self._read_latest_tour(mbid)
            self._save(mbid, *found)
        except Exception as error:
            if isinstance(error, SetlistFmError):
                log.warning("Could not read the shows of %s: %s", name, error)
                message = str(error)
            else:
                log.exception("Could not read the shows of %s", name)
                message = "Something went wrong while reading the shows."
            self._remember_trouble(mbid, error, message, key)
            return
        with self._lock:
            self._trouble = None
            self._failed.pop(mbid, None)

    def _read_latest_tour(self, mbid: str) -> tuple[str | None, list[Show]]:
        """The tour label and all shows of the tour, or no shows if there is none.

        Raises unless everything could be read, so half a tour is never kept.
        """
        today = self._today()
        pages = self._setlistfm.shows(mbid)
        label, seen = self._find_label(pages, mbid, today)
        if not label:
            # A known tour is still the latest one if it was more shows ago than that.
            known = self.status(mbid).tour
            if not known:
                return None, []
            label = known.label
        found = {
            show.id: show for page in self._setlistfm.search_tour(mbid, label) for show in page
        }
        if not _of_tour(label, mbid, today, found):
            # The search doesn't know this label, so only the rest of the list tells the whole tour.
            for page in pages:
                seen |= {show.id: show for show in page}
        return label, _of_tour(label, mbid, today, seen | found)

    def _find_label(
        self, pages: Iterator[list[Show]], mbid: str, today: date
    ) -> tuple[str | None, dict[str, Show]]:
        """The label of the newest show that has one and has songs, and the shows read so far."""
        seen: dict[str, Show] = {}  # By ID, as shows can move to the next page meanwhile.
        for page in pages:
            seen |= {show.id: show for show in page}
            past = [s for s in seen.values() if s.day <= today and s.artist_mbid == mbid]
            past.sort(key=lambda show: show.day, reverse=True)
            for show in past[:SHOWS_TO_LOOK_BACK]:
                if show.tour_label and usable(show, today):
                    return show.tour_label, seen
            if len(past) >= SHOWS_TO_LOOK_BACK:
                break
        return None, seen

    def _save(self, mbid: str, label: str | None, shows: list[Show]) -> None:
        with self._database.write() as conn:
            saved = conn.execute(
                "UPDATE tracked_artists SET read_at = ? WHERE mbid = ?",
                [self._clock.now().isoformat(), mbid],
            )
            if not saved.rowcount:
                return  # Not tracked any more.
            conn.execute("UPDATE tours SET latest = 0 WHERE artist_mbid = ?", [mbid])
            if label and shows:
                # Worked out here, so that no rebuild can change what the library has meanwhile.
                _save_tour(conn, mbid, work_out(label, shows, known_solos.in_library(conn, mbid)))
            known_solos.remember(conn, mbid, solos(shows))
            conn.execute(
                "UPDATE tours SET artist_name = (SELECT name FROM tracked_artists WHERE mbid = ?)"
                " WHERE artist_mbid = ?",
                [mbid, mbid],
            )
            self._playlists.ask(conn, mbid)
        self._playlists.go_on(mbid)

    def _remember_trouble(self, mbid: str, error: Exception, message: str, key: str | None) -> None:
        now = self._clock.now()
        until = now + TRY_AGAIN_AFTER
        if isinstance(error, LimitReached):
            # A minute later, in case the clocks differ.
            until = datetime.combine(now.date() + timedelta(days=1), time(0, 1), UTC)
        trouble = Trouble(message, isinstance(error, KeyMissing | KeyRefused), now, until)
        only_this_artist = isinstance(error, NotUnderstood) or not isinstance(error, SetlistFmError)
        with self._lock:
            if self._setlistfm.key() != key:
                return  # Another key is in use by now, so try again at once.
            self._failed[mbid] = trouble
            self._trouble = None if only_this_artist else trouble

    def _today(self) -> date:
        return self._clock.now().astimezone(UTC).date()


def _of_tour(label: str, mbid: str, today: date, shows: dict[str, Show]) -> list[Show]:
    return [
        show
        for show in shows.values()
        if show.tour_label == label and show.artist_mbid == mbid and usable(show, today)
    ]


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
