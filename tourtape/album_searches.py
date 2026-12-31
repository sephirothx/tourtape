"""Has Lidarr search for the albums that it accepted, and finds out whether it did.

Lidarr can add an album without ever searching for it. "Search for new album" is only a flag, which
counts at the next scan of that artist's folder. Adding an album to an artist that Lidarr read
lately starts no such scan. For a new artist it does, but only after looking through the whole
music folder, and not at all if scans after a refresh are turned off. So Tourtape sends no such
flag and asks for the search itself, once Lidarr knows the album's editions: without them it turns
down what it finds.

Only everything by a new artist is left to Lidarr, as that is one search for all of their albums.

What there is to do is in `album_requests`, so a restart goes on with it.
"""

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta

from tourtape import album_arrivals
from tourtape.database import Database
from tourtape.lidarr import Album, Command, Connection, Lidarr, LidarrError, NotUsable
from tourtape.redaction import redact
from tourtape.runtime import Clock

log = logging.getLogger(__name__)

MOST = 2  # Searches for each request: the second one is for a hiccup.
ANSWER_TIME = timedelta(minutes=1)  # For a search to show, also if its answer got lost.
LONGEST_READING = timedelta(hours=1)  # After this, a new artist isn't waited for any more.
GIVE_UP_AFTER = timedelta(days=1)
TRY_AGAIN_AFTER = timedelta(minutes=1)
LONGEST_PAUSE = timedelta(minutes=10)
EACH = timedelta(seconds=2)  # So that many albums don't keep Lidarr busy.

NO_SEARCH = (
    "Lidarr shows no search for it. Check in Lidarr under Settings, Indexers that one has"
    " automatic search turned on."
)
NOT_READ = "Lidarr couldn't read what is on the album, so it didn't search."
NOT_WANTED = "The album isn't monitored in Lidarr any more, so there was no search."
GONE = "Lidarr doesn't have the album any more, so there was no search."
NOT_KNOWN = "Lidarr didn't show within a day whether it searched."


class AlbumSearches:
    def __init__(
        self,
        database: Database,
        lidarr: Lidarr,
        clock: Clock,
        ask_again: Callable[[sqlite3.Connection, str], None],
    ):
        self._database = database
        self._lidarr = lidarr
        self._clock = clock
        self._ask_again = ask_again  # About the albums of an artist, by MusicBrainz ID.
        # Only for the thread of the checks.
        self._look_at: dict[int, datetime] = {}  # When to look again, by the request.
        self._refused: dict[int, str] = {}  # Why the last search wasn't confirmed, by the request.
        self._reach_at: datetime | None = None  # After Lidarr could not be used.

    def do_next(self) -> datetime | None:
        """Goes on with one request. If there is none now, returns when to look again.

        Only the thread of the checks does this (see checks.py).
        """
        with self._database.write() as conn:
            now = self._clock.now()  # Not earlier, as a request can be accepted meanwhile.
            connection = self._lidarr.in_use(conn)
            for row in _waiting(conn):
                if not row["since"] or datetime.fromisoformat(row["since"]) > now:
                    # From before Tourtape looked at this, or the clock was set back.
                    self._set(conn, row, since=now.isoformat())
                elif not _is_within(row["since"], now, GIVE_UP_AFTER) and not (
                    connection and row["address"] == connection.address
                ):
                    self._end(conn, row, NOT_KNOWN)
            waiting = _waiting(conn)
            rows = [row for row in waiting if connection and row["address"] == connection.address]
        later = now + (timedelta(hours=1) if waiting else timedelta(days=1))
        self._look_at = {row["id"]: self._look_at.get(row["id"], now) for row in rows}
        if not connection or not rows:
            return later
        if self._reach_at and now < self._reach_at <= now + TRY_AGAIN_AFTER:
            return self._reach_at
        row = min(rows, key=lambda row: self._look_at[row["id"]])
        look_at = self._look_at[row["id"]]
        if now < look_at <= now + LONGEST_PAUSE:  # Otherwise the clock was set back.
            return min(look_at, later)
        self._reach_at, again_in = None, _pause(row, now, len(rows))
        try:
            self._go_on(connection, row, now)
        except NotUsable as error:
            log.warning("Could not see whether Lidarr searched: %s", error)
            self._reach_at = self._clock.now() + TRY_AGAIN_AFTER
            self._give_up_in_time(connection, row, now)
        except Exception as error:
            if isinstance(error, LidarrError):
                log.warning("Could not see to %s in Lidarr: %s", row["album_title"], error)
            else:
                log.exception("Could not see to %s in Lidarr", row["album_title"])
            again_in = max(again_in, TRY_AGAIN_AFTER)
            self._give_up_in_time(connection, row, now)
        self._look_at[row["id"]] = self._clock.now() + again_in
        return None

    def _give_up_in_time(self, connection: Connection, row: sqlite3.Row, now: datetime) -> None:
        if not _is_within(row["since"], now, GIVE_UP_AFTER):
            self._finish(connection, row, NOT_KNOWN)

    def _go_on(self, connection: Connection, row: sqlite3.Row, now: datetime) -> None:
        # In this order: Lidarr starts its own search before it is done with a new artist, and
        # notes with the album that it searched before that command ends.
        is_new = False
        if row["by_lidarr"] and not row["searches"]:
            artist = self._lidarr.artist(connection, row["album_artist_mbid"])
            is_new = artist is not None and artist.is_new
        commands = self._lidarr.commands(connection)
        busy = [command for command in commands if not command.ended]
        album = self._lidarr.album_by_mbid(connection, row["album_mbid"])
        searches = row["searches"]
        if not album:
            # After a search, the user has their own reasons.
            self._finish(connection, row, None if searches else GONE)
        elif (album.searched and album.searched != row["searched_before"]) or (
            searches and row["files_before"] is not None and album.files > row["files_before"]
        ):
            self._finish(connection, row, album=album)
        elif not _is_within(row["since"], now, GIVE_UP_AFTER):  # Such as if Tourtape was off.
            self._finish(connection, row, NOT_KNOWN)
        elif any(c.id == row["command_id"] or c.searches_for(album) for c in busy):
            pass
        elif searches:
            self._search_again(connection, row, album, busy, now)
        elif _is_within(row["since"], now, LONGEST_READING) and (
            is_new or any(command.reads(album) for command in busy)
        ):
            pass  # What is changed or noted about the album meanwhile can get lost.
        elif not album.monitored:
            got_lost = any(command.reads(album, with_all=True) for command in commands)
            if not got_lost or row["set_again"]:
                self._finish(connection, row, NOT_WANTED)
            else:
                self._do_once(connection, row, "set_again", self._lidarr.monitor, album)
        elif album.is_read:
            # Lidarr's own search would have been the first one.
            self._search(connection, row, album, MOST if row["by_lidarr"] else 1)
        elif any(command.reads(album) for command in busy):
            pass  # Even after an hour, as Lidarr may have a long queue.
        elif row["refreshed"]:
            self._finish(connection, row, NOT_READ)
        else:
            # It can miss an album that arrives while it reads the artist.
            self._do_once(connection, row, "refreshed", self._lidarr.read_album, album)

    def _do_once(
        self,
        connection: Connection,
        row: sqlite3.Row,
        name: str,
        send: Callable[[Connection, int], object],
        album: Album,
    ) -> None:
        if not self._note(connection, row, **{name: 1}):
            return
        try:
            send(connection, album.id)
        except LidarrError:
            self._note(connection, row, **{name: 0})  # Unlike a search, twice does no harm.
            raise

    def _search_again(
        self,
        connection: Connection,
        row: sqlite3.Row,
        album: Album,
        busy: list[Command],
        now: datetime,
    ) -> None:
        """After a search that Lidarr doesn't show."""
        if row["command_at"] and _is_within(row["command_at"], now, ANSWER_TIME):
            return
        if any(command.reads(album, with_all=True) for command in busy):
            return
        if not album.monitored:
            self._finish(connection, row, NOT_WANTED)
        elif row["searches"] < MOST:
            self._search(connection, row, album, row["searches"] + 1)
        else:
            refused = self._refused.get(row["id"])
            problem = f"Lidarr didn't confirm the search. {refused}" if refused else NO_SEARCH
            self._finish(connection, row, problem)

    def _search(self, connection: Connection, row: sqlite3.Row, album: Album, number: int) -> None:
        # Noted first, so that a stop in between can't lead to a search too many.
        now = self._clock.now().isoformat()
        if not self._note(connection, row, searches=number, command_id=None, command_at=now):
            return
        self._refused.pop(row["id"], None)
        try:
            command_id = self._lidarr.search(connection, album.id)
        except LidarrError as error:
            self._refused[row["id"]] = str(error)  # It may have done it all the same.
            raise
        self._note(connection, row, command_id=command_id)
        log.info("Lidarr was told to search for %s", row["album_title"])

    def _note(self, connection: Connection, row: sqlite3.Row, **values: object) -> bool:
        """False if nothing may be sent for this request any more."""
        with self._database.write() as conn:
            return self._lidarr.in_use(conn) == connection and self._set(conn, row, **values)

    def _finish(
        self,
        connection: Connection,
        row: sqlite3.Row,
        problem: str | None = None,
        *,
        album: Album | None = None,  # If Lidarr searched for it.
    ) -> None:
        with self._database.write() as conn:
            if self._lidarr.in_use(conn) == connection:
                self._end(conn, row, problem)
                if album:
                    before = row["files_before"]
                    files = album.files if before is None else before
                    album_arrivals.expect(conn, row, files, self._clock.now())

    def _end(self, conn: sqlite3.Connection, row: sqlite3.Row, problem: str | None) -> None:
        state = "unfinished" if problem else "searching"
        self._set(conn, row, state=state, problem=problem and redact(problem))
        self._ask_again(conn, row["album_artist_mbid"] or row["artist_mbid"])
        if problem:
            log.warning("No search for %s: %s", row["album_title"], problem)
        else:
            log.info("Lidarr searched for %s", row["album_title"])

    @staticmethod
    def _set(conn: sqlite3.Connection, row: sqlite3.Row, **values: object) -> bool:
        names = ", ".join(f"{name} = ?" for name in values)
        changed = conn.execute(
            f"UPDATE album_requests SET {names} WHERE id = ? AND state = 'accepted'",  # noqa: S608
            [*values.values(), row["id"]],
        )
        return changed.rowcount > 0


def _waiting(conn: sqlite3.Connection) -> list[sqlite3.Row]:
    query = "SELECT * FROM album_requests WHERE state = 'accepted' ORDER BY id"
    return conn.execute(query).fetchall()


def _pause(row: sqlite3.Row, now: datetime, waiting: int) -> timedelta:
    """Often at first, as most of it takes seconds. With many albums, less often for each."""
    return min(max(_pause_for_one(row, now), waiting * EACH), LONGEST_PAUSE)


def _pause_for_one(row: sqlite3.Row, now: datetime) -> timedelta:
    waited = now - datetime.fromisoformat(row["since"])
    if waited < timedelta(minutes=2):
        return timedelta(seconds=5)
    return timedelta(seconds=30) if waited < LONGEST_READING else LONGEST_PAUSE


def _is_within(since: str, now: datetime, span: timedelta) -> bool:
    # A time in the future means that the clock was set back.
    return timedelta(0) <= now - datetime.fromisoformat(since) < span
