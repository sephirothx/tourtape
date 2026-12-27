"""The checks: once a day at the chosen time, or when the user starts one.

One thread does all work with tours and tour playlists, one thing after the other, so nothing
overlaps. First come rebuilds that were asked for, then artists who wait for their first reading,
and then the artists of a check. What there is to do is in the database, so a restart goes on
with it.
"""

import logging
import sqlite3
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, time, timedelta, tzinfo
from enum import StrEnum

from tourtape import playlists, settings
from tourtape.database import Database
from tourtape.playlists import Playlists, Rebuilt
from tourtape.redaction import redact
from tourtape.runtime import Clock
from tourtape.schedule import last_before, next_after
from tourtape.tracking import Artist, News, Tracking, Trouble

log = logging.getLogger(__name__)

TIME = "check_time"
UNTIL_CHOSEN = time(4)  # Used until the user chooses a time.
# No daily check is due for a time before this moment. It moves on with every check, so a time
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
    started_at: datetime
    by_user: bool
    running: bool
    problem: str | None  # Why it ended early.
    results: list[Result]

    @property
    def checked(self) -> int:
        return sum(len(result.artists) for result in self.results)

    def of(self, outcome: str) -> list[Result]:
        return [result for result in self.results if result.outcome == outcome]


class Checks:
    def __init__(
        self,
        database: Database,
        tracking: Tracking,
        playlists: Playlists,
        clock: Clock,
        time_zone: tzinfo,
        wake: threading.Event,
    ):
        self._database = database
        self._tracking = tracking
        self._playlists = playlists
        self._clock = clock
        self.time_zone = time_zone
        self._wake = wake  # Set when there may be something new to do.
        with database.write() as conn:
            if not settings.get(conn, CAUGHT_UP):
                self._catch_up(conn)
        threading.Thread(target=self._work_forever, name="checks", daemon=True).start()

    # The schedule

    def daily_time(self) -> time:
        with self._database.read() as conn:
            return _time(conn)

    def choose_time(self, chosen: time) -> None:
        """If the time has passed today, the next check is tomorrow."""
        with self._database.write() as conn:
            if chosen == _time(conn):
                return
            settings.put(conn, TIME, chosen.isoformat("minutes"))
            self._catch_up(conn)
        self._wake.set()

    def next_at(self) -> datetime:
        return next_after(self._clock.now(), self.daily_time(), self.time_zone)

    def _catch_up(self, conn: sqlite3.Connection) -> None:
        settings.put(conn, CAUGHT_UP, self._clock.now().isoformat())

    def _is_due(self) -> bool:
        now = self._clock.now()
        with self._database.write() as conn:
            caught_up = datetime.fromisoformat(settings.get(conn, CAUGHT_UP))
            if caught_up > now + CLOCK_ERROR:  # The clock was set back.
                self._catch_up(conn)
                return False
            return last_before(now, _time(conn), self.time_zone) > caught_up

    # Starting and showing checks

    def start(self, *, by_user: bool = True) -> None:
        """Starts a check, unless one is running or no artist is tracked. Returns at once."""
        # What failed a moment ago gets another chance.
        self._tracking.go_on()
        self._playlists.go_on()
        with self._database.write() as conn:
            if _running(conn):
                return
            self._catch_up(conn)
            if conn.execute("SELECT 1 FROM tracked_artists").fetchone():
                conn.execute(
                    "INSERT INTO checks (started_at, by_user) VALUES (?, ?)",
                    [self._clock.now().isoformat(), by_user],
                )
                conn.execute(
                    "DELETE FROM checks WHERE id NOT IN"
                    " (SELECT id FROM checks ORDER BY id DESC LIMIT ?)",
                    [KEPT],
                )
                log.info("A check started, %s", "by the user" if by_user else "at the daily time")
        self._wake.set()

    def newest_first(self) -> list[Check]:
        with self._database.read() as conn:
            results: dict[int, dict[tuple[str, str], list[Artist]]] = {}
            for row in conn.execute("SELECT * FROM check_results ORDER BY rowid"):
                same = results.setdefault(row["check_id"], {})
                artists = same.setdefault((row["outcome"], row["message"]), [])
                artists.append(Artist(row["artist_mbid"], row["artist_name"]))
            return [
                Check(
                    started_at=datetime.fromisoformat(row["started_at"]),
                    by_user=bool(row["by_user"]),
                    running=row["ended_at"] is None,
                    problem=row["problem"],
                    results=[
                        Result(Outcome(outcome), message, artists)
                        for (outcome, message), artists in results.get(row["id"], {}).items()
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
        next_check = self.next_at()  # Asked for first, in case that time comes meanwhile.
        rebuild_at = self._playlists.do_next()
        if not rebuild_at:
            return None
        with self._database.read() as conn:
            check = _running(conn)
            unchecked = _unchecked(conn, check) if check else []
        artist, read_at = self._tracking.next_waiting()
        if not artist and unchecked:
            artist = unchecked[0]
        if artist:
            self._read(artist, check)
        elif check:
            self._end(check)
        elif self._is_due():
            self.start(by_user=False)
        else:
            return min(rebuild_at, read_at, next_check)
        return None

    def _read(self, artist: Artist, check: int | None) -> None:
        news = self._tracking.read(artist)
        if not news:
            return
        if not check:
            if isinstance(news, News):
                self._playlists.go_on(artist.mbid)  # The rebuild comes next.
            return
        if isinstance(news, Trouble):
            if not news.not_tried:
                self._save(check, artist, Outcome.FAILED, news.message)
            if news.stops_all:
                self._end(check, news.message)
            return
        rebuilt = self._playlists.do_now(artist.mbid)
        words = [*_about_tour(news), *_about_playlist(rebuilt)]
        if isinstance(rebuilt, playlists.Trouble):
            outcome = Outcome.FAILED
        else:
            outcome = Outcome.CHANGED if words else Outcome.UNCHANGED
        self._save(check, artist, outcome, " ".join(words))

    def _save(self, check: int, artist: Artist, outcome: Outcome, message: str) -> None:
        message = redact(message)
        with self._database.write() as conn:
            # Shows are read twice if the rebuild finds out that a solo counts as a song now.
            before = conn.execute(
                "SELECT * FROM check_results WHERE check_id = ? AND artist_mbid = ?",
                [check, artist.mbid],
            ).fetchone()
            if before and before["outcome"] == Outcome.CHANGED:
                message = f"{before['message']} {message}".strip()
                outcome = max(outcome, Outcome.CHANGED, key=[*Outcome].index)
            conn.execute(
                "REPLACE INTO check_results VALUES (?, ?, ?, ?, ?)",
                [check, artist.mbid, artist.name, outcome, message],
            )
        log.info("Checked %s: %s", artist.name, message or "nothing changed")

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


def _time(conn: sqlite3.Connection) -> time:
    chosen = settings.get(conn, TIME)
    return time.fromisoformat(chosen) if chosen else UNTIL_CHOSEN


def _running(conn: sqlite3.Connection) -> int | None:
    row = conn.execute("SELECT id FROM checks WHERE ended_at IS NULL").fetchone()
    return row and row["id"]


def _unchecked(conn: sqlite3.Connection, check: int) -> list[Artist]:
    """Who still has to be checked. First come those whose last turn is the longest ago."""
    rows = conn.execute(
        "SELECT mbid, name FROM tracked_artists WHERE mbid NOT IN"
        " (SELECT artist_mbid FROM check_results WHERE check_id = ?)"
        " ORDER BY tried_at NULLS FIRST, tracked_at, mbid",
        [check],
    )
    return [Artist(row["mbid"], row["name"]) for row in rows]


# In words for the user


def _about_tour(news: News) -> list[str]:
    before, now = news.before, news.now
    if before == now:
        return []
    if not now:
        return [f"setlist.fm no longer has the tour {before.label}."]
    if not before or before.label != now.label:
        return [f"New tour: {now.label}, based on {_count(now.shows, 'show')}."]
    if now.shows > before.shows:
        return [f"{_count(now.shows - before.shows, 'more show')}, {now.shows} in all."]
    if now.shows < before.shows:
        return [f"{_count(before.shows - now.shows, 'show')} fewer, {now.shows} in all."]
    return ["The songs of the tour changed."]


def _about_playlist(rebuilt: Rebuilt | playlists.Trouble | None) -> list[str]:
    if not rebuilt:
        return []
    if isinstance(rebuilt, playlists.Trouble):
        return [f"The tour playlist could not be rebuilt. {rebuilt.message}"]
    words = []
    if rebuilt.arrived:
        words.append(f"Now in your library: {_list(rebuilt.arrived)}.")
    if rebuilt.gone:
        words.append(f"No longer in your library: {_list(rebuilt.gone)}.")
    if rebuilt.created:
        words.append(f"The tour playlist was created with {_count(rebuilt.songs, 'song')}.")
    elif rebuilt.changed:
        words.append(f"The tour playlist was rebuilt with {_count(rebuilt.songs, 'song')}.")
    return words


def _list(titles: Sequence[str], most: int = 5) -> str:
    more = len(titles) - most
    return ", ".join(titles[:most]) + (f" and {more} more" if more > 0 else "")


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"
