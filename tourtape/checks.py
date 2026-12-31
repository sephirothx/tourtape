"""The checks: those on the schedule, and those that the user starts.

One thread does all work with tours and tour playlists, one thing after the other, so nothing
overlaps. First come the searches that Lidarr has to do for the user (see album_searches.py) and
whether their albums have arrived (see album_arrivals.py), as both take only moments, then rebuilds
that were asked for, then the artists of a check, then artists who wait for their first reading,
then what Lidarr has to be asked (see albums.py), and last whether there is a newer Tourtape (see
releases.py). What there is to do is in the database, so a restart goes on with it.
"""

import logging
import sqlite3
import threading
from collections import Counter
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from enum import StrEnum

from tourtape import entries, results, settings
from tourtape.album_arrivals import AlbumArrivals
from tourtape.album_searches import AlbumSearches
from tourtape.albums import Albums
from tourtape.database import Database
from tourtape.library import Library
from tourtape.playlists import Playlists
from tourtape.redaction import redact
from tourtape.releases import Releases
from tourtape.runtime import Clock
from tourtape.schedule import Schedule
from tourtape.tracking import Artist, Tracking, Trouble

log = logging.getLogger(__name__)

TIME = "check_time"
RHYTHM = "check_rhythm"  # The rest of the schedule. Early versions saved only the time.
# No scheduled check is due for a time before this moment. It moves on with every check, so a time
# that passed while Tourtape was stopped, asleep or checking leads to one check, not to several.
CAUGHT_UP = "checks_caught_up"
CLOCK_ERROR = timedelta(hours=1)
KEPT = 30
TRY_AGAIN_AFTER = timedelta(minutes=15)


class Outcome(StrEnum):
    UNCHANGED = "unchanged"
    CHANGED = "changed"
    FAILED = "failed"


@dataclass(frozen=True)
class Result:
    outcome: Outcome
    message: str
    artists: list[Artist]  # To whom the same happened.


@dataclass(frozen=True)
class Check:
    id: int
    started_at: datetime
    by_user: bool
    running: bool
    problem: str | None  # Why it ended early.
    checked: int  # How many artists. Results can also have one whose turn hasn't ended.
    results: list[Result]

    def of(self, outcome: str) -> list[Result]:
        return [result for result in self.results if result.outcome == outcome]


class Checks:
    def __init__(
        self,
        database: Database,
        library: Library,
        tracking: Tracking,
        playlists: Playlists,
        albums: Albums,
        searches: AlbumSearches,
        arrivals: AlbumArrivals,
        releases: Releases,
        clock: Clock,
        time_zone: tzinfo,
        wake: threading.Event,
    ):
        self._database = database
        self._library = library
        self._tracking = tracking
        self._playlists = playlists
        self._albums = albums
        self._searches = searches
        self._arrivals = arrivals
        self._releases = releases
        self._clock = clock
        self.time_zone = time_zone
        self._wake = wake  # Set when there may be something new to do.
        with database.write() as conn:
            if not settings.get(conn, CAUGHT_UP):
                self._catch_up(conn)
        threading.Thread(target=self._work_forever, name="checks", daemon=True).start()

    # The schedule

    def schedule(self) -> Schedule:
        with self._database.read() as conn:
            return _schedule(conn)

    def choose(self, chosen: Schedule) -> None:
        """A change starts the count again. The first check is at the next moment that fits."""
        with self._database.write() as conn:
            if chosen.is_like(_schedule(conn)):
                return
            now = self._clock.now()
            _save(conn, chosen.starting(now, self.time_zone))
            self._catch_up(conn, now)
        self._wake.set()

    def next_at(self) -> datetime | None:
        """None if scheduled checks are off."""
        schedule = self.schedule()
        return schedule.next_after(self._clock.now(), self.time_zone) if schedule.on else None

    def _catch_up(self, conn: sqlite3.Connection, now: datetime | None = None) -> None:
        settings.put(conn, CAUGHT_UP, (now or self._clock.now()).isoformat())

    def _is_due(self) -> bool:
        now = self._clock.now()
        with self._database.write() as conn:
            caught_up = datetime.fromisoformat(settings.get(conn, CAUGHT_UP))
            if caught_up > now + CLOCK_ERROR:  # The clock was set back.
                self._catch_up(conn)
                return False
            schedule = _schedule(conn)
            return schedule.on and schedule.last_before(now, self.time_zone) > caught_up

    def go_on(self) -> None:
        """Has the thread see now when it has to work next."""
        self._wake.set()

    # Starting and showing checks

    def start(self, *, by_user: bool = True) -> None:
        """Starts a check, unless one is running or no artist is tracked. Returns at once."""
        # What failed a moment ago gets another chance.
        self._tracking.go_on()
        self._playlists.go_on()
        self._albums.go_on()
        with self._database.write() as conn:
            if results.running(conn):
                return
            self._catch_up(conn)
            self._albums.ask_again(conn)
            if conn.execute("SELECT 1 FROM tracked_artists").fetchone():
                self._library.ask(conn)
                conn.execute(
                    "INSERT INTO checks (started_at, by_user) VALUES (?, ?)",
                    [self._clock.now().isoformat(), by_user],
                )
                conn.execute(
                    "DELETE FROM checks WHERE id NOT IN"
                    " (SELECT id FROM checks ORDER BY id DESC LIMIT ?)",
                    [KEPT],
                )
                log.info("A check started, %s", "by the user" if by_user else "on schedule")
        self._wake.set()

    def newest_first(self) -> list[Check]:
        with self._database.read() as conn:
            checked: Counter[int] = Counter()
            alike: dict[int, dict[tuple[Outcome, str], list[Artist]]] = {}
            for row in conn.execute("SELECT * FROM check_results ORDER BY rowid"):
                checked[row["check_id"]] += row["checked"]
                message = f"{row['changes']} {row['problem']}".strip()
                outcome = Outcome.UNCHANGED
                if message:
                    outcome = Outcome.FAILED if row["problem"] else Outcome.CHANGED
                same = alike.setdefault(row["check_id"], {})
                same.setdefault((outcome, message), []).append(
                    Artist(row["artist_mbid"], row["artist_name"])
                )
            return [
                Check(
                    id=row["id"],
                    started_at=datetime.fromisoformat(row["started_at"]),
                    by_user=bool(row["by_user"]),
                    running=row["ended_at"] is None,
                    problem=row["problem"],
                    checked=checked[row["id"]],
                    results=[
                        Result(outcome, message, artists)
                        for (outcome, message), artists in alike.get(row["id"], {}).items()
                    ],
                )
                for row in conn.execute("SELECT * FROM checks ORDER BY id DESC")
            ]

    # The work

    def _work_forever(self) -> None:
        while True:
            # Cleared before looking, so that nothing which arrives meanwhile is missed.
            self._wake.clear()
            try:
                wait_until = self._do_next()
            except Exception:
                log.exception("The work in the background failed")
                wait_until = self._clock.now() + TRY_AGAIN_AFTER
            if wait_until:
                self._clock.wait_until(wait_until, self._wake)

    def _do_next(self) -> datetime | None:
        """Does one thing. If there is nothing to do now, returns when to look again."""
        # Asked for first, in case that time comes meanwhile.
        next_check = self.next_at() or self._clock.now() + timedelta(days=1)
        # The rest goes on in between, as there can be many of them.
        search_at = self._searches.do_next()
        arrival_at = self._arrivals.do_next()
        rebuild_at = self._playlists.do_next()
        if not rebuild_at:
            return None
        with self._database.read() as conn:
            check = results.running(conn)
            unchecked = _unchecked(conn, check) if check else []
        # Those who wait take their turn like all others in a check. If they went first, some
        # that always fail could end every check before anyone else was checked.
        artist, read_at = (unchecked[0], None) if unchecked else self._tracking.next_waiting()
        if artist:
            self._read(artist, check)
        elif check:
            self._end(check)
        elif self._is_due():
            self.start(by_user=False)
        elif (albums_at := self._albums.do_next()) and (look_at := self._releases.do_next()):
            if not search_at or not arrival_at:
                return None
            return min(search_at, arrival_at, rebuild_at, read_at, next_check, albums_at, look_at)
        return None

    def _read(self, artist: Artist, check: int | None) -> None:
        done = self._tracking.read(artist)
        if not done:
            return
        with self._database.write() as conn:
            _keep_outcome(conn, self._clock.now(), artist, done, in_check=check is not None)
        if not check:
            if not isinstance(done, Trouble):
                self._playlists.go_on(artist.mbid)  # The rebuild comes next.
            return
        problem = ""
        if isinstance(done, Trouble):
            problem = done.message
        elif trouble := self._playlists.do_now(artist.mbid):
            problem = f"The tour playlist could not be rebuilt. {trouble.message}"
        if not (isinstance(done, Trouble) and done.not_tried):
            with self._database.write() as conn:
                results.finish(conn, check, artist.mbid, artist.name, problem)
        if isinstance(done, Trouble) and done.stops_all:
            self._end(check, done.message)

    def _end(self, check: int, problem: str | None = None) -> None:
        with self._database.write() as conn:
            left = len(_unchecked(conn, check))
            if problem and left:
                were = "artist was" if left == 1 else "artists were"
                problem += f" {left} {were} not checked and will go first next time."
            conn.execute(
                "UPDATE checks SET ended_at = ?, problem = ? WHERE id = ?",
                [self._clock.now().isoformat(), problem and redact(problem), check],
            )
            self._catch_up(conn)
        log.info("The check ended%s", f" early: {problem}" if problem else "")


def _schedule(conn: sqlite3.Connection) -> Schedule:
    saved = settings.get(conn, RHYTHM, {})
    if "first" in saved:
        saved["first"] = date.fromisoformat(saved["first"])
    if at := settings.get(conn, TIME):
        saved["at"] = time.fromisoformat(at)
    return Schedule(**saved)


def _save(conn: sqlite3.Connection, schedule: Schedule) -> None:
    rhythm = asdict(schedule)
    settings.put(conn, TIME, rhythm.pop("at").isoformat("minutes"))
    settings.put(conn, RHYTHM, rhythm | {"first": schedule.first.isoformat()})


def _keep_outcome(
    conn: sqlite3.Connection, now: datetime, artist: Artist, done: Trouble | bool, *, in_check: bool
) -> None:
    """Has Activity tell that reading an artist's shows failed, unless the check does."""
    reading = entries.about("reading", artist.mbid)
    if not isinstance(done, Trouble):
        entries.end(conn, reading, entries.SETLISTFM)
    elif in_check or done.key_needed or not _is_tracked(conn, artist):
        pass  # Activity always says when the key is the problem.
    elif done.stops_all:
        message = f"Some tours could not be read. {done.message}"
        entries.fail(conn, now, entries.SETLISTFM, message)
    else:
        message = f"The tour could not be read. {done.message}"
        entries.fail(conn, now, reading, message, artist.mbid, artist.name)


def _is_tracked(conn: sqlite3.Connection, artist: Artist) -> bool:
    row = conn.execute("SELECT 1 FROM tracked_artists WHERE mbid = ?", [artist.mbid]).fetchone()
    return row is not None


def _unchecked(conn: sqlite3.Connection, check: int) -> list[Artist]:
    """Who still has to be checked. First come those whose last turn is the longest ago."""
    rows = conn.execute(
        "SELECT mbid, name FROM tracked_artists WHERE mbid NOT IN"
        " (SELECT artist_mbid FROM check_results WHERE check_id = ? AND checked = 1)"
        " ORDER BY tried_at NULLS FIRST, tracked_at, mbid",
        [check],
    )
    return [Artist(row["mbid"], row["name"]) for row in rows]
