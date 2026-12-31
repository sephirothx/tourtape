"""Notices when an album that the user asked for has arrived, so that its songs are matched soon.

It first waits until Lidarr has the files, and then until the media server has scanned them. Both
are asked often at first, and then less and less. Each time the artist's tracks changed, the tour
playlist is rebuilt, as a scan can add an album in parts. Nothing is asked while none of the album's
songs is missing. After a few days only a check notices them.

What there is to do is in `album_arrivals`, so a restart goes on with it.
"""

import json
import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta
from hashlib import sha256

from tourtape import missing
from tourtape.database import Database
from tourtape.library import Library
from tourtape.lidarr import Connection, Lidarr, LidarrError, NotUsable
from tourtape.media_server import MediaServerError, Track
from tourtape.playlists import Playlists
from tourtape.runtime import Clock

log = logging.getLogger(__name__)

# How long after the start, and how often until then. It starts again once Lidarr has the files.
SCHEDULE = [
    (timedelta(minutes=5), timedelta(seconds=20)),
    (timedelta(minutes=15), timedelta(minutes=1)),
    (timedelta(hours=2), timedelta(minutes=5)),
    (timedelta(days=3), timedelta(hours=1)),
]
GIVE_UP_AFTER = SCHEDULE[-1][0]
LONGEST_PAUSE = SCHEDULE[-1][1]
TRY_AGAIN_AFTER = timedelta(minutes=1)
EACH = timedelta(seconds=2)  # So that many albums don't keep the others busy.


class AlbumArrivals:
    def __init__(
        self,
        database: Database,
        lidarr: Lidarr,
        library: Library,
        playlists: Playlists,
        clock: Clock,
        ask_again: Callable[[sqlite3.Connection, str], None],
    ):
        self._database = database
        self._lidarr = lidarr
        self._library = library
        self._playlists = playlists
        self._clock = clock
        self._ask_again = ask_again  # About the albums of an artist, by MusicBrainz ID.
        # Only for the thread of the checks: when to look again. A new `since` starts afresh.
        self._look_at: dict[tuple[str, str], datetime] = {}

    def do_next(self) -> datetime | None:
        """Looks for one album. If there is none to look for now, returns when to look again.

        Only the thread of the checks does this (see checks.py).
        """
        now = self._clock.now()
        with self._database.read() as conn:
            waiting = conn.execute("SELECT 1 FROM album_arrivals").fetchone()
        if not waiting:
            self._look_at.clear()
            return now + timedelta(days=1)
        with self._database.write() as conn:
            _tidy(conn, now)
            connection = self._lidarr.in_use(conn)
            waiting = conn.execute(
                "SELECT * FROM album_arrivals ORDER BY since, album_mbid"
            ).fetchall()
            awaited = _awaited(conn, waiting)
        rows = [
            row
            for row in waiting
            if awaited[row["album_mbid"]]
            and (row["in_lidarr"] or (connection and row["address"] == connection.address))
        ]
        self._look_at = {_key(row): self._look_at.get(_key(row), now) for row in rows}
        if not rows:
            # Lidarr can be turned on again, and the user can take back that they ignore a song.
            return now + min((_pause(row, now, 1) for row in waiting), default=LONGEST_PAUSE)
        row = min(rows, key=lambda row: self._look_at[_key(row)])
        look_at = self._look_at[_key(row)]
        longest = max(_pause(row, now, len(rows)), TRY_AGAIN_AFTER)
        if now < look_at <= now + longest + EACH:  # Otherwise the clock was set back.
            return look_at
        together = [row]
        try:
            if row["in_lidarr"]:
                # One look tells about all albums of this artist.
                together = [
                    one
                    for one in rows
                    if one["in_lidarr"] and one["album_artist_mbid"] == row["album_artist_mbid"]
                ]
                self._look_in_library(together)
            else:
                self._look_in_lidarr(connection, row)
        except (NotUsable, MediaServerError) as error:
            log.warning("Could not see whether %s arrived: %s", row["album_title"], error)
            # The others that need the same service would wait for it in vain too.
            together = [one for one in rows if one["in_lidarr"] == row["in_lidarr"]]
        except LidarrError as error:
            log.warning("Could not see whether %s arrived: %s", row["album_title"], error)
        except Exception:
            log.exception("Could not see whether %s arrived", row["album_title"])
        else:
            for one in together:
                self._look_at[_key(one)] = self._clock.now() + _pause(one, now, len(rows))
            return None
        for one in together:
            pause = max(_pause(one, now, len(rows)), TRY_AGAIN_AFTER)
            self._look_at[_key(one)] = self._clock.now() + pause
            if one["album_artist_mbid"] == row["album_artist_mbid"]:
                self._look_at[_key(one)] += EACH  # It may be about this artist, so others go first.
        return None

    def _look_in_lidarr(self, connection: Connection, row: sqlite3.Row) -> None:
        album = self._lidarr.album_by_mbid(connection, row["album_mbid"])
        if album and album.files <= row["files_before"]:
            return
        with self._database.write() as conn:
            if not album:  # The user has their own reasons.
                _end(conn, row)
                return
            conn.execute(
                "UPDATE album_arrivals SET in_lidarr = 1, since = ?, seen = ? WHERE album_mbid = ?",
                [self._clock.now().isoformat(), _seen_already(conn, row), row["album_mbid"]],
            )
            self._ask_again(conn, row["album_artist_mbid"])
        log.info("Lidarr has files of %s", row["album_title"])

    def _look_in_library(self, rows: list[sqlite3.Row]) -> None:
        """For albums by the same artist."""
        with self._database.read() as conn:
            awaited = set().union(*_awaited(conn, rows).values())
            pending = {artist.mbid for artist in missing.waiting(conn)}
        if awaited <= pending:
            return  # The rebuild sees by itself what is there.
        artist = rows[0]["album_artist_mbid"]
        tracks = self._library.tracks_now(artist)
        seen = _summary(tracks)
        if not tracks or all(row["seen"] == seen for row in rows):
            return
        with self._database.write() as conn:
            conn.executemany(
                "UPDATE album_arrivals SET seen = ? WHERE album_mbid = ?",
                [(seen, row["album_mbid"]) for row in rows],
            )
            for mbid in awaited:
                self._playlists.ask(conn, mbid)  # It comes next, unless one failed lately.


def expect(conn: sqlite3.Connection, request: sqlite3.Row, files: int, now: datetime) -> None:
    """Lidarr searched for the album of this request, and had so many of its tracks before."""
    album = request["album_mbid"]
    offered = conn.execute(
        "SELECT artist_mbid, song FROM lidarr_albums WHERE album_mbid = ?", [album]
    ).fetchall()
    artist = request["album_artist_mbid"]
    if not artist:  # A request from before an update.
        artist = offered[0]["artist_mbid"] if offered else request["artist_mbid"]
    titles = {row["song"] for row in offered}
    songs = {(request["artist_mbid"], request["song"])} | {
        (song.artist_mbid, song.title)
        for song in missing.songs(conn)
        if song.title in titles
        # A cover can name its original artist without an ID.
        and (
            artist in (song.artist_mbid, song.original_artist_mbid)
            or song.artist_mbid == request["artist_mbid"]
        )
    }
    conn.execute(
        "REPLACE INTO album_arrivals (album_mbid, album_title, address, album_artist_mbid,"
        " songs, files_before, since) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            album,
            request["album_title"],
            request["address"],
            artist,
            json.dumps(sorted(songs)),
            files,
            now.isoformat(),
        ],
    )


def _key(row: sqlite3.Row) -> tuple[str, str]:
    return row["album_mbid"], row["since"]


def _tidy(conn: sqlite3.Connection, now: datetime) -> None:
    for row in conn.execute("SELECT * FROM album_arrivals").fetchall():
        waited = now - datetime.fromisoformat(row["since"])
        if waited >= GIVE_UP_AFTER:
            _end(conn, row)
        elif waited < timedelta(0):  # The clock was set back.
            conn.execute(
                "UPDATE album_arrivals SET since = ? WHERE album_mbid = ?",
                [now.isoformat(), row["album_mbid"]],
            )


def _end(conn: sqlite3.Connection, row: sqlite3.Row) -> None:
    conn.execute("DELETE FROM album_arrivals WHERE album_mbid = ?", [row["album_mbid"]])


def _awaited(conn: sqlite3.Connection, rows: list[sqlite3.Row]) -> dict[str, set[str]]:
    """For each album, the artists who play songs of it that are still missing, or that a rebuild
    has yet to look for."""
    still_missing = {(song.artist_mbid, song.title) for song in missing.songs(conn)}
    pending = {artist.mbid for artist in missing.waiting(conn)}
    return {
        row["album_mbid"]: {
            mbid
            for mbid, title in json.loads(row["songs"])
            if mbid in pending or (mbid, title) in still_missing
        }
        for row in rows
    }


def _seen_already(conn: sqlite3.Connection, row: sqlite3.Row) -> str | None:
    """What was seen for other albums by the same artist, if that led to a rebuild for everyone who
    waits for this one. Then it needs no second one."""
    others = conn.execute(
        "SELECT * FROM album_arrivals WHERE in_lidarr = 1 AND album_artist_mbid = ?"
        " AND seen NOTNULL",
        [row["album_artist_mbid"]],
    ).fetchall()
    awaited = _awaited(conn, [row, *others])
    mine = awaited.pop(row["album_mbid"])
    for seen in {other["seen"] for other in others}:
        same = [awaited[other["album_mbid"]] for other in others if other["seen"] == seen]
        if mine <= set().union(*same):
            return seen
    return None


def _pause(row: sqlite3.Row, now: datetime, waiting: int) -> timedelta:
    waited = now - datetime.fromisoformat(row["since"])
    pause = next((pause for until, pause in SCHEDULE if waited < until), LONGEST_PAUSE)
    return min(max(pause, waiting * EACH), LONGEST_PAUSE)


def _summary(tracks: list[Track]) -> str:
    """Changes when a track arrives or goes, or when the media server learns more about it."""
    return sha256(repr(sorted(map(repr, tracks))).encode()).hexdigest()
