"""The tour playlists: one for each tracked artist's latest tour.

`rebuild` brings one playlist up to date from the stored songs and the library as it is now. It
never asks setlist.fm. A rebuild is asked for by setting `rebuild_request` in the database, so a
restart loses nothing, and one thread does them one after the other.
"""

import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from tourtape import solos
from tourtape.database import Database
from tourtape.library import Chosen, Library
from tourtape.matching import Match, match
from tourtape.media_server import (
    Connection,
    Link,
    MediaServer,
    MediaServerError,
    Playlist,
    SignInNeeded,
)
from tourtape.runtime import Clock
from tourtape.tours import SongId

log = logging.getLogger(__name__)

TRY_AGAIN_AFTER = timedelta(minutes=15)


@dataclass(frozen=True)
class Trouble:
    message: str
    sign_in_needed: bool
    since: datetime
    until: datetime  # When Tourtape tries again.

    def is_over(self, now: datetime) -> bool:
        # Before `since` means that the clock was set back.
        return not self.since <= now < self.until


@dataclass(frozen=True)
class Recording:
    """The recording of a song that was found in the library."""

    album: str | None
    by_original_artist: bool


@dataclass(frozen=True)
class Shown:
    """What the tour page shows about the tour playlist."""

    waiting: bool  # For a rebuild.
    trouble: Trouble | None  # Why the last attempt failed.
    links: list[Link]  # Where to open the playlist. Empty if there is none.
    in_library: dict[SongId, bool]  # Without the songs that weren't looked for yet.
    recordings: dict[SongId, Recording]  # Of the songs that are in the library.


class Playlists:
    def __init__(
        self, database: Database, library: Library, media_server: MediaServer, clock: Clock
    ):
        self._database = database
        self._library = library
        self._media_server = media_server
        self._clock = clock
        self.shows_wanted = threading.Event()  # Set to have shows read, by Tracking.
        self._one_at_a_time = threading.Lock()
        self._wake = threading.Event()  # Set when there may be something new to do.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: Trouble | None = None  # It stops all rebuilds.
        self._failed: dict[str, Trouble] = {}  # It stops one artist's, by MusicBrainz ID.
        threading.Thread(target=self._rebuild_forever, name="playlists", daemon=True).start()

    # Asking for a rebuild

    def ask(self, conn: sqlite3.Connection, mbid: str | None = None) -> None:
        """Asks for the rebuild of a tracked artist's tour playlist, or of all of them.

        Call `go_on` once this is committed.
        """
        conn.execute(
            "UPDATE tracked_artists SET rebuild_request = lower(hex(randomblob(8)))"
            " WHERE mbid = ifnull(?, mbid)"
            " AND mbid IN (SELECT artist_mbid FROM tours WHERE latest = 1)",
            [mbid],
        )

    def go_on(self, mbid: str | None = None) -> None:
        """Does now what was asked for, even if it failed a moment ago. Returns at once."""
        with self._lock:
            self._trouble = None
            if mbid:
                self._failed.pop(mbid, None)
            else:
                self._failed.clear()
        self._wake.set()

    # What the pages show

    def show(self, mbid: str) -> Shown:
        # Asked for first: if a rebuild ends right after this, the page asks once more.
        with self._lock:
            trouble = self._trouble or self._failed.get(mbid)
        chosen = self._library.chosen()
        with self._database.read() as conn:
            waiting = _request(conn, mbid) is not None
            tour = _latest_tour(conn, mbid)
            if not tour:
                return Shown(False, None, [], {}, {})
            rows = conn.execute("SELECT * FROM matches WHERE tour_id = ?", [tour["id"]]).fetchall()
            in_library = {_song_id(row): row["track_id"] is not None for row in rows}
            kept = chosen and _remembered(conn, tour["id"], chosen.connection)
        recordings = {
            _song_id(row): Recording(row["album"], bool(row["by_original_artist"]))
            for row in rows
            if row["track_id"] is not None
        }
        links = []
        if kept and kept["playlist_id"]:
            links = self._media_server.playlist_links(chosen.connection, _playlist(kept))
        return Shown(waiting, trouble if waiting else None, links, in_library, recordings)

    def in_library(self) -> dict[str, dict[SongId, bool]]:
        """The same as `Shown.in_library`, for the latest tour of every artist."""
        found: dict[str, dict[SongId, bool]] = {}
        with self._database.read() as conn:
            for row in conn.execute(
                "SELECT tours.artist_mbid, matches.* FROM matches"
                " JOIN tours ON tours.id = matches.tour_id WHERE tours.latest = 1"
            ):
                songs = found.setdefault(row["artist_mbid"], {})
                songs[_song_id(row)] = row["track_id"] is not None
        return found

    def names(self) -> dict[tuple[str, str], str]:
        """The names of the playlists on the chosen server, by the artist's MusicBrainz ID and
        the tour label."""
        chosen = self._library.chosen()
        if not chosen:
            return {}
        with self._database.read() as conn:
            rows = conn.execute(
                "SELECT tours.artist_mbid, tours.label, tour_playlists.name FROM tour_playlists"
                " JOIN tours ON tours.id = tour_playlists.tour_id"
                " WHERE server_id = ? AND account_id = ? AND playlist_id IS NOT NULL",
                [chosen.connection.server_id, chosen.connection.account.id],
            )
            return {(row["artist_mbid"], row["label"]): row["name"] for row in rows}

    # Rebuilding

    def rebuild(self, chosen: Chosen, mbid: str) -> None:
        """Rebuilds the playlist of the artist's latest tour, if they are tracked and have one.

        `chosen` comes from `Library.reach`. Raises MediaServerError; the playlist then
        still has songs, and the next rebuild puts it right.
        """
        with self._one_at_a_time:
            with self._database.read() as conn:
                tour = _latest_tour(conn, mbid) if _is_tracked(conn, mbid) else None
                if not tour:
                    return
                songs = [
                    _song_id(row)
                    for row in conn.execute(
                        "SELECT * FROM tour_songs WHERE tour_id = ? ORDER BY number", [tour["id"]]
                    )
                ]
            own_tracks = self._library.tracks(chosen, mbid)
            matches = match(
                songs,
                own_tracks,
                # Not a second time for artists who cover themselves.
                lambda original: self._library.tracks(chosen, original) if original != mbid else [],
            )
            with self._database.write() as conn:
                read_again = solos.look_up(conn, mbid, {track.title for track in own_tracks})
                gone = solos.not_in_library(conn, mbid)
                # A solo that left the library is no song any more, so it isn't missing either.
                for song in songs:
                    if song.is_solo and song.title in gone:
                        del matches[song]
                _save_matches(conn, tour["id"], matches)
            if read_again:
                self.shows_wanted.set()
            # Two songs can have the same match.
            track_ids = list(dict.fromkeys(found.track.id for found in matches.values() if found))
            if not track_ids:
                return  # No playlist without songs, and an existing one is never emptied.
            playlist = self._own_playlist(chosen.connection, mbid, tour["id"], track_ids)
            if playlist:
                self._media_server.fill_playlist(chosen.connection, playlist, track_ids)

    def _own_playlist(
        self, connection: Connection, mbid: str, tour_id: int, track_ids: list[str]
    ) -> Playlist | None:
        """The tour's playlist, created if there is none. None if the artist isn't tracked now."""
        with self._database.read() as conn:
            kept = _remembered(conn, tour_id, connection)
        playlist = None
        if kept and kept["playlist_id"]:
            playlist = _playlist(kept)
            if not self._media_server.has_playlist(connection, playlist):
                playlist = kept = None  # The user deleted it.
        elif kept:
            # It was being created when the answer got lost, so it may be there. Its first name
            # is unique, which makes it safe to recognise it by that.
            playlist = self._media_server.find_playlist(connection, kept["first_name"])
        if not kept:
            with self._database.write() as conn:
                kept = _plan_playlist(conn, mbid, tour_id, connection)
            if not kept:
                return None
        if not playlist:
            playlist = self._media_server.create_playlist(connection, kept["first_name"], track_ids)
        if not kept["playlist_id"]:
            self._remember(tour_id, connection, playlist, named=False)
        if not kept["named"]:
            self._media_server.rename_playlist(connection, playlist, kept["name"])
            self._remember(tour_id, connection, playlist, named=True)
        return playlist

    def _remember(
        self, tour_id: int, connection: Connection, playlist: Playlist, named: bool
    ) -> None:
        with self._database.write() as conn:
            conn.execute(
                "UPDATE tour_playlists SET playlist_id = ?, playlist_guid = ?, named = ?"
                " WHERE tour_id = ? AND server_id = ? AND account_id = ?",
                [
                    playlist.id,
                    playlist.guid,
                    named,
                    tour_id,
                    connection.server_id,
                    connection.account.id,
                ],
            )

    # In the background

    def _rebuild_forever(self) -> None:
        while True:
            # Cleared before looking, so that nothing which arrives meanwhile is missed.
            self._wake.clear()
            try:
                wait_until = self._rebuild_next()
            except Exception:
                log.exception("Could not look for tour playlists to rebuild")
                wait_until = self._clock.now() + TRY_AGAIN_AFTER
            if wait_until:
                self._clock.wait_until(wait_until, self._wake)

    def _rebuild_next(self) -> datetime | None:
        """Does one rebuild. If there is none to do now, returns when to look again."""
        now = self._clock.now()
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        if trouble and not trouble.is_over(now):
            return trouble.until
        with self._database.read() as conn:
            rows = conn.execute(
                "SELECT mbid, name, rebuild_request FROM tracked_artists"
                " WHERE rebuild_request IS NOT NULL ORDER BY tracked_at, mbid"
            ).fetchall()
        for row in rows:
            earlier = failed.get(row["mbid"])
            if not earlier or earlier.is_over(now):
                self._answer(row["mbid"], row["name"], row["rebuild_request"])
                return None
        retries = [failed[row["mbid"]].until for row in rows]
        return min(retries, default=now + timedelta(days=1))

    def _answer(self, mbid: str, name: str, request: str) -> None:
        def attempt(work: Callable[[], None]) -> Trouble | None:
            try:
                work()
            except MediaServerError as error:
                log.warning("Could not rebuild the tour playlist of %s: %s", name, error)
                message, sign_in_needed = str(error), isinstance(error, SignInNeeded)
            except Exception:
                log.exception("Could not rebuild the tour playlist of %s", name)
                message, sign_in_needed = "Something went wrong with the tour playlist.", False
            else:
                return None
            now = self._clock.now()
            return Trouble(message, sign_in_needed, now, now + TRY_AGAIN_AFTER)

        chosen: list[Chosen | None] = []
        everyones = attempt(lambda: chosen.append(self._library.reach()))
        only_this = None
        if not everyones and chosen[0]:
            only_this = attempt(lambda: self.rebuild(chosen[0], mbid))
        with self._lock:
            with self._database.write() as conn:
                if _request(conn, mbid) != request:
                    return  # Asked for again meanwhile, so do it again at once.
                if not everyones and not only_this:
                    conn.execute(
                        "UPDATE tracked_artists SET rebuild_request = NULL WHERE mbid = ?", [mbid]
                    )
            self._trouble = everyones
            if only_this:
                self._failed[mbid] = only_this
            elif not everyones:
                self._failed.pop(mbid, None)


def playlist_name(artist: str, label: str, year: int | str) -> str:
    return f"{artist} – {label} ({year})"


def _is_tracked(conn: sqlite3.Connection, mbid: str) -> bool:
    row = conn.execute("SELECT 1 FROM tracked_artists WHERE mbid = ?", [mbid]).fetchone()
    return row is not None


def _request(conn: sqlite3.Connection, mbid: str) -> str | None:
    row = conn.execute(
        "SELECT rebuild_request FROM tracked_artists WHERE mbid = ?", [mbid]
    ).fetchone()
    return row and row["rebuild_request"]


def _latest_tour(conn: sqlite3.Connection, mbid: str) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tours WHERE artist_mbid = ? AND latest = 1", [mbid]
    ).fetchone()


def _song_id(row: sqlite3.Row) -> SongId:
    return SongId(row["title"], row["original_artist"] or "", row["original_artist_mbid"] or "")


def _save_matches(
    conn: sqlite3.Connection, tour_id: int, matches: dict[SongId, Match | None]
) -> None:
    conn.execute("DELETE FROM matches WHERE tour_id = ?", [tour_id])
    conn.executemany(
        "INSERT INTO matches (tour_id, title, original_artist, original_artist_mbid,"
        " track_id, album, by_original_artist) VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (tour_id, *song, found.track.id, found.track.album, found.by_original_artist)
            if found
            else (tour_id, *song, None, None, False)
            for song, found in matches.items()
        ],
    )


def _remembered(
    conn: sqlite3.Connection, tour_id: int, connection: Connection
) -> sqlite3.Row | None:
    return conn.execute(
        "SELECT * FROM tour_playlists WHERE tour_id = ? AND server_id = ? AND account_id = ?",
        [tour_id, connection.server_id, connection.account.id],
    ).fetchone()


def _playlist(kept: sqlite3.Row) -> Playlist:
    return Playlist(kept["playlist_id"], kept["playlist_guid"])


def _plan_playlist(
    conn: sqlite3.Connection, mbid: str, tour_id: int, connection: Connection
) -> sqlite3.Row | None:
    """Writes down a playlist before it is created, so that a crash can't make a second one."""
    row = conn.execute(
        "SELECT artist.name, tour.label, tour.first_day"
        " FROM tours tour JOIN tracked_artists artist ON artist.mbid = tour.artist_mbid"
        " WHERE tour.id = ? AND artist.mbid = ?",
        [tour_id, mbid],
    ).fetchone()
    if not row:
        return None
    name = playlist_name(row["name"], row["label"], row["first_day"][:4])
    conn.execute(
        "REPLACE INTO tour_playlists (tour_id, server_id, account_id, name, first_name)"
        " VALUES (?, ?, ?, ?, ?)",
        [
            tour_id,
            connection.server_id,
            connection.account.id,
            name,
            f"{name} [Tourtape {secrets.token_hex(8)}]",
        ],
    )
    return _remembered(conn, tour_id, connection)
