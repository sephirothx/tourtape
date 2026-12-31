"""Notices when an album that the user asked for has arrived, so that its songs are matched soon.

It looks at the artist's tracks in the media server, often at first, and then less and less. Each
time they changed, the tour playlist is rebuilt, as a scan can add an album in parts. Lidarr isn't
asked, as its files only count once they are scanned. Nothing is asked while none of the album's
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
from tourtape.media_server import MediaServerError, Track
from tourtape.playlists import Playlists
from tourtape.runtime import Clock

log = logging.getLogger(__name__)

# How long after the start, and how often until then. It starts again when the tracks changed.
SCHEDULE = [
    (timedelta(minutes=2), timedelta(seconds=5)),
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
        library: Library,
        playlists: Playlists,
        clock: Clock,
        ask_again: Callable[[sqlite3.Connection, str], None],
    ):
        self._database = database
        self._library = library
        self._playlists = playlists
        self._clock = clock
        self._ask_again = ask_again  # About the albums of an artist, by MusicBrainz ID.
        # Only for the thread of the checks: when to look again. A new `since` starts afresh.
        self._look_at: dict[tuple[str, str], datetime] = {}
        self._last_time: datetime | None = None

    def do_next(self) -> datetime | None:
        """Looks for the albums of one artist. If there is nothing to look for now, returns when to
        look again.

        Only the thread of the checks does this (see checks.py).
        """
        now = self._clock.now()
        if self._last_time and now < self._last_time:  # The clock was set back.
            self._look_at.clear()
        self._last_time = now
        with self._database.read() as conn:
            waiting = conn.execute("SELECT 1 FROM album_arrivals").fetchone()
        if not waiting:
            self._look_at.clear()
            return now + timedelta(days=1)
        with self._database.write() as conn:
            _tidy(conn, now)
            waiting = conn.execute(
                "SELECT * FROM album_arrivals ORDER BY since, album_mbid"
            ).fetchall()
            awaited = _awaited(conn, waiting)
        rows = [row for row in waiting if awaited[row["album_mbid"]]]
        self._look_at = {_key(row): self._look_at.get(_key(row), now) for row in rows}
        if not rows:
            # The user can take back that they ignore a song.
            return now + min((_pause(row, now, 1) for row in waiting), default=LONGEST_PAUSE)
        row = min(rows, key=lambda row: self._look_at[_key(row)])
        look_at = self._look_at[_key(row)]
        if now < look_at:
            return look_at
        # One look tells about all albums of this artist.
        artist = row["album_artist_mbid"]
        together = [one for one in rows if one["album_artist_mbid"] == artist]
        failed = True
        try:
            self._look(together)
            failed = False
        except MediaServerError as error:
            log.warning("Could not see whether %s arrived: %s", row["album_title"], error)
            together = rows  # The others would wait in vain too.
        except Exception:
            log.exception("Could not see whether %s arrived", row["album_title"])
        with self._database.read() as conn:  # A change can have started the times again.
            query = "SELECT * FROM album_arrivals"
            current = {one["album_mbid"]: one for one in conn.execute(query)}
        ended = self._clock.now()
        self._last_time = max(now, ended)  # As the times to look again count from here.
        for one in (current.get(one["album_mbid"], one) for one in together):
            pause = _pause(one, now, len(rows))
            if failed:
                pause = max(pause, TRY_AGAIN_AFTER)
                if one["album_artist_mbid"] == artist:
                    pause += EACH  # It may be about this artist, so others go first.
            self._look_at[_key(one)] = ended + pause
        return None

    def _look(self, rows: list[sqlite3.Row]) -> None:
        """For albums by the same artist."""
        with self._database.read() as conn:
            awaited = set().union(*_awaited(conn, rows).values())
            pending = {artist.mbid for artist in missing.waiting(conn)}
        if awaited <= pending:
            return  # The rebuild sees by itself what is there.
        artist = rows[0]["album_artist_mbid"]
        tracks = self._library.tracks_now(artist)
        seen = _summary(tracks)
        if not tracks:
            # The first ones are a change then.
            rows = [row for row in rows if not row["seen"]]
        if all(row["seen"] == seen for row in rows):
            return
        now = self._clock.now().isoformat()
        with self._database.write() as conn:
            for row in rows:
                # More of the album can follow soon. The first look tells of no change.
                since = now if row["seen"] not in (None, seen) else row["since"]
                conn.execute(
                    "UPDATE album_arrivals SET seen = ?, since = ? WHERE album_mbid = ?",
                    [seen, since, row["album_mbid"]],
                )
            if not tracks:
                return
            self._ask_again(conn, artist)
            for mbid in awaited:
                self._playlists.ask(conn, mbid)  # It comes next, unless one failed lately.
        log.info("The tracks of the artist of %s changed", rows[0]["album_title"])


def expect(conn: sqlite3.Connection, request: sqlite3.Row, now: datetime) -> None:
    """Lidarr searched for the album of this request."""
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
        "REPLACE INTO album_arrivals (album_mbid, album_title, album_artist_mbid,"
        " songs, since) VALUES (?, ?, ?, ?, ?)",
        [
            album,
            request["album_title"],
            artist,
            json.dumps(sorted(songs)),
            now.isoformat(),
        ],
    )


def _key(row: sqlite3.Row) -> tuple[str, str]:
    return row["album_mbid"], row["since"]


def _tidy(conn: sqlite3.Connection, now: datetime) -> None:
    for row in conn.execute("SELECT * FROM album_arrivals").fetchall():
        waited = now - datetime.fromisoformat(row["since"])
        if waited >= GIVE_UP_AFTER:
            conn.execute("DELETE FROM album_arrivals WHERE album_mbid = ?", [row["album_mbid"]])
        elif waited < timedelta(0):  # The clock was set back.
            conn.execute(
                "UPDATE album_arrivals SET since = ? WHERE album_mbid = ?",
                [now.isoformat(), row["album_mbid"]],
            )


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


def _pause(row: sqlite3.Row, now: datetime, waiting: int) -> timedelta:
    waited = now - datetime.fromisoformat(row["since"])
    pause = next((pause for until, pause in SCHEDULE if waited < until), LONGEST_PAUSE)
    return min(max(pause, waiting * EACH), LONGEST_PAUSE)


def _summary(tracks: list[Track]) -> str:
    """Changes when a track arrives or goes, or when the media server learns more about it."""
    return sha256(repr(sorted(map(repr, tracks))).encode()).hexdigest()
