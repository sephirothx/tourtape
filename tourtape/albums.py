"""The albums that Lidarr could add for missing songs, and asking it for one.

What Lidarr knows is asked in the background and kept, so no page waits for that. An album is
asked for only after the user confirmed it.
"""

import json
import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum

from tourtape import matching, media_server, missing
from tourtape.database import Database
from tourtape.lidarr import Album, Artist, Connection, Lidarr, LidarrError, NotUsable, Track
from tourtape.missing import MissingSong
from tourtape.redaction import redact
from tourtape.runtime import Clock
from tourtape.spelling import without_capitals
from tourtape.tours import SongId

log = logging.getLogger(__name__)

TRY_AGAIN_AFTER = timedelta(minutes=15)
KEPT = 100
# MusicBrainz writes the first signs, and people mostly type the second ones.
TYPED = str.maketrans("‘’ʼ“”‐‑–", "'''\"\"---")  # noqa: RUF001


class State(StrEnum):
    OFFERED = "offered"  # The user can ask for it.
    SENDING = "sending"
    SEARCHING = "searching"  # Lidarr accepted a request of the user.
    UNSEARCHED = "unsearched"  # Lidarr is set to get it, but a request didn't get further.
    SET = "set"  # Lidarr was already set to get it.
    HAS_SONG = "has_song"


@dataclass(frozen=True)
class Offer:
    """The album that holds a missing song, and how things stand with it."""

    album_id: int
    album_mbid: str
    title: str
    types: str
    released: str | None
    artist_monitored: bool
    state: State
    problem: str | None  # What went wrong with the last request.

    @property
    def can_ask(self) -> bool:
        return self.state in (State.OFFERED, State.UNSEARCHED)


@dataclass(frozen=True)
class Shown:
    """What the Missing page shows about Lidarr."""

    connected: bool
    asks: bool  # Without this, there is nothing else.
    waiting: bool = False  # For answers of Lidarr, soon.
    trouble: str | None = None  # Why there may be no answers.
    offers: dict[str, Offer] | None = None  # By the ID of the missing song.


@dataclass(frozen=True)
class AlbumRequest:
    asked_at: datetime
    artist_mbid: str
    artist: str
    song: str
    album: str
    state: str
    problem: str | None


class NotSent(Exception):
    """Lidarr was asked to do nothing. The message is meant for the user."""


@dataclass(frozen=True)
class _Trouble:
    message: str
    since: datetime

    @property
    def until(self) -> datetime:
        return self.since + TRY_AGAIN_AFTER

    def is_over(self, now: datetime) -> bool:
        return not self.since <= now < self.until


@dataclass(frozen=True)
class _Due:
    """An artist to ask Lidarr about, with their own missing songs."""

    mbid: str
    name: str
    songs: tuple[str, ...]


class Albums:
    def __init__(self, database: Database, lidarr: Lidarr, clock: Clock, wake: threading.Event):
        self._database = database
        self._lidarr = lidarr
        self._clock = clock
        self._wake = wake  # Set when there may be something new to ask.
        self._lock = threading.Lock()  # Guards the fields below.
        self._trouble: _Trouble | None = None  # It stops all asking.
        self._failed: dict[str, _Trouble] = {}  # It stops one artist, by MusicBrainz ID.
        self._tried: dict[str, datetime] = {}  # Only for the thread that asks.
        with database.write() as conn:
            conn.execute(
                "UPDATE album_requests SET state = 'unfinished',"
                " problem = 'Tourtape was stopped before Lidarr had answered.'"
                " WHERE state = 'sending'"
            )

    # The connection

    def connect(self, conn: sqlite3.Connection, connection: Connection) -> None:
        """Call `go_on` once this is committed."""
        before = self._lidarr.connection(conn)
        if before and before.address != connection.address:
            conn.execute("DELETE FROM lidarr_artists")  # The IDs belong to the other Lidarr.
        self._lidarr.save(conn, connection)
        self.ask_again(conn)

    def turn(self, conn: sqlite3.Connection, *, on: bool) -> None:
        """Call `go_on` once this is committed."""
        self._lidarr.turn(conn, on=on)
        self.ask_again(conn)

    # What Lidarr knows

    def ask_again(self, conn: sqlite3.Connection, mbid: str | None = None) -> None:
        """Has Lidarr asked about an artist again, or about all of them. What it said before
        counts until then. Call `go_on` once this is committed."""
        conn.execute(
            "UPDATE lidarr_artists SET asking = lower(hex(randomblob(8)))"
            " WHERE mbid = ifnull(?, mbid)",
            [mbid],
        )

    def go_on(self) -> None:
        """Tries again at once what failed before."""
        with self._lock:
            self._trouble = None
            self._failed.clear()
        self._wake.set()

    def do_next(self) -> datetime | None:
        """Asks Lidarr about one artist. If there is none now, returns when to look again.

        Only the thread of the checks does this (see checks.py).
        """
        now = self._clock.now()
        later = now + timedelta(days=1)
        with self._lock:
            trouble, failed = self._trouble, dict(self._failed)
        with self._database.read() as conn:
            connection = self._lidarr.in_use(conn)
            due = _due(conn) if connection else []
        if not due:
            return later
        if trouble and not trouble.is_over(now):
            return trouble.until
        # Those that were tried go last, so that they never keep the others waiting.
        due.sort(key=lambda artist: (artist.mbid in self._tried, self._tried.get(artist.mbid)))
        for artist in due:
            earlier = failed.get(artist.mbid)
            if not earlier or earlier.is_over(now):
                self._tried[artist.mbid] = now
                self._ask_about(connection, artist)
                return None
        return min(failed[artist.mbid].until for artist in due)

    def _ask_about(self, connection: Connection, artist: _Due) -> None:
        asking = secrets.token_hex(8)
        with self._database.write() as conn:
            conn.execute(
                "INSERT INTO lidarr_artists (mbid, asking) VALUES (?, ?)"
                " ON CONFLICT DO UPDATE SET asking = excluded.asking",
                [artist.mbid, asking],
            )

        def counts(conn: sqlite3.Connection) -> bool:
            """Not if something changed meanwhile, such as the connection."""
            return bool(
                conn.execute(
                    "SELECT 1 FROM lidarr_artists WHERE mbid = ? AND asking = ?",
                    [artist.mbid, asking],
                ).fetchone()
            )

        trouble = None
        try:
            found = self._lidarr.artist(connection, artist.mbid)
            tracks = albums = []
            if found:
                with self._database.read() as conn:
                    if not counts(conn):
                        return
                tracks = self._lidarr.tracks(connection, found)
            if tracks:
                with self._database.read() as conn:
                    if not counts(conn):
                        return
                albums = self._lidarr.albums(connection, found)
            chosen = _choose(artist.songs, tracks, albums)
        except Exception as error:
            if isinstance(error, LidarrError):
                log.warning("Could not ask Lidarr about %s: %s", artist.name, error)
                message = str(error)
            else:
                log.exception("Could not ask Lidarr about %s", artist.name)
                message = "Something went wrong while asking Lidarr."
            trouble = _Trouble(message, self._clock.now())
            stops_all = isinstance(error, NotUsable)
        with self._lock:
            with self._database.write() as conn:
                if not counts(conn):
                    return
                if not trouble:
                    _save(conn, artist, found, chosen)
            self._trouble = trouble if trouble and stops_all else None
            self._failed.pop(artist.mbid, None)
            if trouble and not stops_all:
                self._failed[artist.mbid] = trouble

    # What the pages show

    def show(self, conn: sqlite3.Connection, songs: list[MissingSong]) -> Shown:
        connected = self._lidarr.connection(conn) is not None
        if not self._lidarr.in_use(conn):
            return Shown(connected, asks=False)
        now = self._clock.now()
        due = _due(conn)
        with self._lock:
            trouble = self._trouble
            failed = {
                mbid: failure for mbid, failure in self._failed.items() if not failure.is_over(now)
            }
        stuck = [artist for artist in due if artist.mbid in failed]
        if not due or (trouble and trouble.is_over(now)):
            trouble = None
        message = trouble.message if trouble else None
        if stuck and not message:
            message = f"{failed[stuck[0].mbid].message} This was about {stuck[0].name}."
        return Shown(
            connected,
            asks=True,
            waiting=not trouble and len(stuck) < len(due),
            trouble=message,
            offers=_offers(conn, songs),
        )

    def requests(self, conn: sqlite3.Connection) -> list[AlbumRequest]:
        """The newest first."""
        return [
            AlbumRequest(
                asked_at=datetime.fromisoformat(row["asked_at"]),
                artist_mbid=row["artist_mbid"],
                artist=row["artist_name"],
                song=row["song"],
                album=row["album_title"],
                state=row["state"],
                problem=row["problem"],
            )
            for row in conn.execute("SELECT * FROM album_requests ORDER BY id DESC")
        ]

    # Asking for an album

    def request(
        self,
        song: MissingSong,
        offer: Offer,
        confirm: Callable[[sqlite3.Connection], None],
    ) -> None:
        """Sets Lidarr to get the album, and has it search. The user must have confirmed exactly
        this album. `confirm` raises if they may not do this any more.

        Raises NotSent if nothing was asked of Lidarr. What goes wrong later is kept with the
        request. Does nothing if the same album is being asked for at this moment.
        """
        with self._database.write() as conn:
            connection = self._lidarr.in_use(conn)
            if not connection:
                raise NotSent("Lidarr is turned off, so nothing was sent.")
            # Taken before Lidarr is asked, so that a second click can't get the same answer.
            taken = conn.execute(
                "INSERT INTO album_requests (asked_at, artist_mbid, artist_name, song,"
                " album_mbid, album_title, state) VALUES (?, ?, ?, ?, ?, ?, 'sending')"
                " ON CONFLICT DO NOTHING",
                [
                    self._clock.now().isoformat(),
                    song.artist_mbid,
                    song.artist,
                    song.title,
                    offer.album_mbid,
                    offer.title,
                ],
            )
            if not taken.rowcount:
                return
            number = taken.lastrowid
            earlier = conn.execute(
                "SELECT state FROM album_requests WHERE album_mbid = ? AND id < ?"
                " ORDER BY id DESC LIMIT 1",
                [offer.album_mbid, number],
            ).fetchone()
        try:
            album = self._look_at(connection, offer)
            state = earlier and earlier["state"]
            with self._database.write() as conn:
                confirm(conn)
                if self._lidarr.in_use(conn) != connection:
                    raise NotSent("The Lidarr settings were changed just now, so nothing was sent.")
                if not album:
                    self.ask_again(conn, song.artist_mbid)
                elif album.monitored:
                    _is_set(conn, album)
            if not album:
                raise NotSent(f"Lidarr doesn't have {offer.title} any more, so nothing was sent.")
            if album.monitored and state != "unfinished":
                if state != "searching":
                    raise NotSent(
                        f"Lidarr is already set to get {offer.title}, so nothing was sent."
                    )
                self._forget(number)  # The same request came twice.
                return
        except BaseException:
            self._forget(number)
            raise
        self._send(connection, number, song, album)

    def _look_at(self, connection: Connection, offer: Offer) -> Album | None:
        """The album as it is now, or None if it is gone."""
        try:
            album = self._lidarr.album(connection, offer.album_id)
        except LidarrError as error:
            raise NotSent(f"{error} Nothing was sent.") from error
        return album if album and album.mbid == offer.album_mbid else None

    def _forget(self, number: int) -> None:
        """Nothing was sent, so it was no request."""
        with self._database.write() as conn:
            conn.execute("DELETE FROM album_requests WHERE id = ?", [number])
        self._wake.set()

    def _send(self, connection: Connection, number: int, song: MissingSong, album: Album) -> None:
        is_set, problem = album.monitored, None
        try:
            if not is_set:
                self._lidarr.monitor(connection, album.id)
                is_set = True
            self._lidarr.search(connection, album.id)
        except Exception as error:
            if isinstance(error, LidarrError):
                log.warning("Lidarr didn't accept the request for %s: %s", album.title, error)
                reason = str(error)
            else:
                log.exception("The request for %s failed", album.title)
                reason = "Something went wrong."
            missed = "the search" if is_set else "the request"
            problem = f"Lidarr didn't confirm {missed}. {reason}"
        else:
            log.info("Lidarr searches for %s by %s", album.title, song.artist)
        with self._database.write() as conn:
            conn.execute(
                "UPDATE album_requests SET state = ?, problem = ? WHERE id = ?",
                ["unfinished" if problem else "searching", problem and redact(problem), number],
            )
            conn.execute(
                "DELETE FROM album_requests WHERE state != 'sending' AND id NOT IN"
                " (SELECT id FROM album_requests ORDER BY id DESC LIMIT ?)",
                [KEPT],
            )
            if is_set:
                _is_set(conn, album)
            # Also because it may have done it, even if its answer didn't arrive.
            self.ask_again(conn, song.artist_mbid)
        self._wake.set()


def _due(conn: sqlite3.Connection) -> list[_Due]:
    """The artists with missing songs of their own that Lidarr has to be asked about."""
    own: dict[tuple[str, str], list[str]] = {}
    for song in missing.songs(conn):
        if not song.is_cover:  # Covers never lead to an album request.
            own.setdefault((song.artist_mbid, song.artist), []).append(song.title)
    answered = {
        row["mbid"]: row["songs"]
        for row in conn.execute("SELECT mbid, songs FROM lidarr_artists WHERE asking IS NULL")
    }
    artists = [_Due(mbid, name, tuple(sorted(songs))) for (mbid, name), songs in own.items()]
    return [artist for artist in artists if answered.get(artist.mbid) != json.dumps(artist.songs)]


def _choose(
    songs: tuple[str, ...], tracks: list[Track], albums: list[Album]
) -> dict[str, tuple[Album, Track]]:
    """The album to offer for each song, by the same rules as the matches in the library: the
    earliest studio album if there is one, and nothing if it isn't clear."""
    by_id = {album.id: album for album in albums}
    of = {str(track.id): track for track in tracks if track.album_id in by_id}
    candidates = [
        media_server.Track(
            id=number,
            title=_typed(track.title),
            album_id=str(track.album_id),
            album=by_id[track.album_id].title,
            album_kind=by_id[track.album_id].kind,
            released=by_id[track.album_id].released,
        )
        for number, track in of.items()
    ]
    # Titles that differ only in capitals and in how a sign is typed are the same here. Otherwise
    # a live album that happens to write it like the setlist would come before the studio album.
    ids = {song: SongId(_typed(song), "", "") for song in songs}
    matches = matching.match(set(ids.values()), candidates, lambda _: [])
    chosen = {}
    for song, song_id in ids.items():
        if found := matches[song_id]:
            track = of[found.track.id]
            chosen[song] = by_id[track.album_id], track
    return chosen


def _typed(title: str) -> str:
    return without_capitals(title.translate(TYPED))


def _save(
    conn: sqlite3.Connection,
    artist: _Due,
    found: Artist | None,
    chosen: dict[str, tuple[Album, Track]],
) -> None:
    conn.execute(
        "UPDATE lidarr_artists SET asking = NULL, songs = ?, monitored = ? WHERE mbid = ?",
        [json.dumps(artist.songs), found and found.monitored, artist.mbid],
    )
    conn.execute("DELETE FROM lidarr_albums WHERE artist_mbid = ?", [artist.mbid])
    conn.executemany(
        "INSERT INTO lidarr_albums VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                artist.mbid,
                song,
                album.id,
                album.mbid,
                album.title,
                album.types,
                album.released,
                album.monitored,
                track.in_lidarr,
            )
            for song, (album, track) in chosen.items()
        ],
    )


def _is_set(conn: sqlite3.Connection, album: Album) -> None:
    conn.execute("UPDATE lidarr_albums SET monitored = 1 WHERE album_mbid = ?", [album.mbid])


def _offers(conn: sqlite3.Connection, songs: list[MissingSong]) -> dict[str, Offer]:
    newest = {  # The last request for each album.
        row["album_mbid"]: row for row in conn.execute("SELECT * FROM album_requests ORDER BY id")
    }
    known = {
        (row["artist_mbid"], row["song"]): row
        for row in conn.execute(
            "SELECT album.*, artist.monitored AS artist_monitored FROM lidarr_albums album"
            " JOIN lidarr_artists artist ON artist.mbid = album.artist_mbid"
        )
    }
    offers = {}
    for song in songs:
        row = known.get((song.artist_mbid, song.title))
        if not row or song.is_cover:
            continue
        request = newest.get(row["album_mbid"])
        offers[song.id] = Offer(
            album_id=row["album_id"],
            album_mbid=row["album_mbid"],
            title=row["title"],
            types=row["types"],
            released=row["released"],
            artist_monitored=bool(row["artist_monitored"]),
            state=_state(row, request["state"] if request else None),
            problem=request["problem"] if request else None,
        )
    return offers


def _state(album: sqlite3.Row, request: str | None) -> State:
    if request == "sending":
        return State.SENDING
    if album["has_song"]:
        return State.HAS_SONG
    if not album["monitored"]:
        return State.OFFERED
    if request == "searching":
        return State.SEARCHING
    return State.UNSEARCHED if request == "unfinished" else State.SET
