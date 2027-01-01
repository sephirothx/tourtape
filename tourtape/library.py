"""The artists in the media server's music library.

Pages show the copy in the database, so they never wait for the media server. The copy is
renewed in the background.
"""

import contextlib
import logging
import secrets
import sqlite3
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from datetime import datetime, timedelta
from hashlib import sha256
from pathlib import Path
from time import monotonic

from tourtape import originals, settings, song_choices
from tourtape.database import Database
from tourtape.media_server import (
    Connection,
    LibraryArtist,
    MediaServer,
    MediaServerError,
    MusicLibrary,
    Picture,
    SignInNeeded,
    Track,
    Unreachable,
)
from tourtape.runtime import Clock

log = logging.getLogger(__name__)

READ_AGAIN_AFTER = timedelta(minutes=5)
TRY_AGAIN_AFTER = timedelta(minutes=1)
REST = 10  # Times as long as reading the artists took, before `tracks_now` does it again.
ASKED = "library_asked"  # A new random value each time the artists have to be read again.
EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp", "image/gif": "gif"}


@dataclass(frozen=True)
class Chosen:
    """The server and music library that the user chose."""

    connection: Connection
    library: MusicLibrary

    @property
    def place(self) -> tuple[str, str]:
        return self.connection.server_id, self.library.id


@dataclass(frozen=True)
class Artist:
    media_id: str
    mbid: str | None
    name: str
    picture_version: str | None  # Changes with the picture. None if there is none.

    @property
    def trackable(self) -> bool:
        return self.mbid is not None

    @property
    def initials(self) -> str:
        words = [word for word in self.name.split() if word[0].isalnum()] or [self.name]
        return "".join(word[:1] for word in words[:2]).upper()  # A name can be empty.


@dataclass(frozen=True)
class Problem:
    message: str
    sign_in_needed: bool


class Library:
    def __init__(self, database: Database, media_server: MediaServer, clock: Clock, pictures: Path):
        self._database = database
        self._media_server = media_server
        self._clock = clock
        self._pictures = pictures
        self._lock = threading.Lock()  # Guards the fields below.
        self._reading = False
        self._read_once_more = False
        self._tried_at: datetime | None = None
        self._rest_until = 0.0  # For `tracks_now`.
        self._problem: Problem | None = None

    @property
    def reading(self) -> bool:
        return self._reading

    @property
    def problem(self) -> Problem | None:
        """Why the last attempt to read the library failed, if it did."""
        return self._problem

    def chosen(self) -> Chosen | None:
        with self._database.read() as conn:
            return _chosen(conn)

    def choose(
        self, conn: sqlite3.Connection, connection: Connection, library: MusicLibrary
    ) -> Chosen | None:
        """Returns what was chosen before. Call read_in_background once this is committed."""
        chosen = Chosen(connection, library)
        before = _chosen(conn)
        if before and before.place != chosen.place:
            conn.execute("DELETE FROM library_artists")
            conn.execute("DELETE FROM matches")
            conn.execute("DELETE FROM song_albums")
            originals.forget_library(conn)
            song_choices.forget_library(conn)
            settings.remove(conn, "library_read_at")
        _save(conn, chosen)
        return before

    def artists(self) -> list[Artist]:
        """Every artist once, even if the library has two entries with the same MusicBrainz ID."""
        with self._database.read() as conn:
            rows = conn.execute("SELECT * FROM library_artists ORDER BY position").fetchall()
        artists: dict[str, Artist] = {}
        for row in rows:
            artist = Artist(
                row["media_id"], row["mbid"], row["name"], _picture_version(row["picture"])
            )
            artists.setdefault(row["mbid"] or f"media:{row['media_id']}", artist)
        return list(artists.values())

    def was_read(self) -> bool:
        with self._database.read() as conn:
            return settings.get(conn, "library_read_at") is not None

    # Reading

    def read_if_old(self) -> None:
        """Starts reading the library if the copy is old. Returns at once."""
        if self._is_old():
            self._start(even_if_reading=False)

    def read_in_background(self) -> None:
        """Starts reading the library, and again if it is being read already."""
        self._start(even_if_reading=True)

    def _is_old(self) -> bool:
        with self._lock:
            problem, tried_at = self._problem, self._tried_at
        if problem:
            return self._is_over(tried_at, TRY_AGAIN_AFTER)
        return self._copy_is_old()

    def _copy_is_old(self) -> bool:
        with self._database.read() as conn:
            read_at = settings.get(conn, "library_read_at")
        return self._is_over(read_at and datetime.fromisoformat(read_at), READ_AGAIN_AFTER)

    def _is_over(self, since: datetime | None, wait: timedelta) -> bool:
        # A time in the future means that the clock was set back.
        return not since or not timedelta(0) <= self._clock.now() - since < wait

    def _start(self, even_if_reading: bool) -> None:
        with self._lock:
            if self._reading:
                self._read_once_more |= even_if_reading
                return
            self._reading = True
        threading.Thread(target=self._read_until_done, name="library", daemon=True).start()

    def _read_until_done(self) -> None:
        while True:
            problem = None
            try:
                self._read()
            except MediaServerError as error:
                log.warning("Could not read the library: %s", error)
                problem = Problem(str(error), isinstance(error, SignInNeeded))
            except Exception:
                log.exception("Could not read the library")
                problem = Problem("Something went wrong while reading the library.", False)
            with self._lock:
                self._tried_at = self._clock.now()
                self._problem = problem
                if not self._read_once_more:
                    self._reading = False
                    return
                self._read_once_more = False

    def _read(self, at_known_address: bool = False) -> Chosen | None:
        """Returns the library that was read, at the address where its server answered."""
        with self._database.read() as conn:
            chosen, asked = _chosen(conn), settings.get(conn, ASKED)
        if not chosen:
            return None
        connection = chosen.connection
        if not at_known_address:
            connection = self._media_server.reconnect(connection)
        started = monotonic()
        artists = self._media_server.artists(connection, chosen.library.id)
        self._rest_until = monotonic() + REST * (monotonic() - started)
        with self._database.write() as conn:
            if _chosen(conn) != chosen:
                return None  # The user chose something else meanwhile, which is read next.
            read = Chosen(connection, chosen.library)
            _save(conn, read)
            _replace_artists(conn, artists)
            settings.put(conn, "library_read_at", self._clock.now().isoformat())
            if settings.get(conn, ASKED) == asked:  # Otherwise it was asked for again meanwhile.
                settings.remove(conn, ASKED)
        with self._lock:
            self._problem = None
        return read

    def ask(self, conn: sqlite3.Connection) -> None:
        """Has the next `reach` read the artists again, however new the copy is. For a check and
        for a rebuild that the user starts, as an artist can have arrived a moment ago."""
        settings.put(conn, ASKED, secrets.token_hex(8))

    def is_asked(self) -> bool:
        with self._database.read() as conn:
            return settings.get(conn, ASKED) is not None

    # For work in the background: these wait for the media server and raise MediaServerError.

    def reach(self) -> Chosen | None:
        """The chosen library, at the address where its server answers now. The copy of the
        artists is renewed first if it is old, or if that was asked for."""
        # Even right after a failure: nothing can be done without it.
        read = self._read() if self.is_asked() or self._copy_is_old() else None
        chosen = self.chosen()
        if not chosen or chosen == read:  # Its server answered just now.
            return chosen
        return replace(chosen, connection=self._media_server.reconnect(chosen.connection))

    def require(self, conn: sqlite3.Connection, chosen: Chosen) -> None:
        """Raises Unreachable if the user chose another library meanwhile."""
        now = _chosen(conn)
        if not now or now.place != chosen.place or not settings.get(conn, "library_read_at"):
            raise Unreachable("Another music library was chosen just now.")

    def tracks(self, chosen: Chosen, artist: str) -> list[Track]:
        """An artist's tracks, as they are now. `artist` is their MusicBrainz ID or, if they have
        none, "media:" and their ID in the media server. `chosen` comes from `reach`."""
        with self._database.read() as conn:
            self.require(conn, chosen)
            rows = conn.execute(
                "SELECT media_id FROM library_artists"
                # Also an artist who got a MusicBrainz ID since their key was saved.
                " WHERE mbid = ?1 OR 'media:' || media_id = ?1 ORDER BY position",
                [artist],
            ).fetchall()
        return [
            track
            for row in rows
            for track in self._media_server.tracks(
                chosen.connection, chosen.library.id, row["media_id"]
            )
        ]

    def tracks_now(self, artist: str) -> list[Track]:
        """The same, also right after the media server got to know the artist. To be asked often:
        it looks for the server and reads the artists only if need be."""
        if self.is_asked() or self._copy_is_old():
            chosen = self.reach()
        elif tracks := self.ask_now(lambda chosen: self.tracks(chosen, artist)):
            return tracks
        elif monotonic() < self._rest_until:
            return []  # As of a moment ago.
        else:
            try:
                chosen = self._read(at_known_address=True)
            except Unreachable, SignInNeeded:  # The server may have another address or token.
                chosen = self._read()
        return self.tracks(chosen, artist) if chosen else []

    def track(self, chosen: Chosen, track_id: str) -> Track | None:
        """One track, as it is now, or None if the library doesn't have it any more."""
        return self._media_server.track(chosen.connection, chosen.library.id, track_id)

    def search_tracks(self, chosen: Chosen, title: str, most: int) -> list[Track]:
        return self._media_server.search_tracks(chosen.connection, chosen.library.id, title, most)

    def ask_now[R](self, question: Callable[[Chosen], R]) -> R:
        """For a page that waits for the answer. Raises MediaServerError."""
        chosen = self.chosen()
        if not chosen:
            raise Unreachable("No music library is connected yet.")
        try:
            return question(chosen)
        except Unreachable:  # The server may have another address by now.
            connection = self._media_server.reconnect(chosen.connection)
            return question(replace(chosen, connection=connection))

    def key_of(self, artist_id: str | None) -> str:
        """For `tracks`: the key of the library artist with this ID in the media server."""
        with self._database.read() as conn:
            row = conn.execute(
                "SELECT mbid FROM library_artists WHERE media_id = ?", [artist_id]
            ).fetchone()
        return (row and row["mbid"]) or f"{originals.WITHOUT_ID}{artist_id}"

    # Pictures

    def picture(self, media_id: str) -> Picture | None:
        """An artist's picture, kept in the data folder after it was first needed."""
        with self._database.read() as conn:
            row = conn.execute(
                "SELECT picture FROM library_artists WHERE media_id = ?", [media_id]
            ).fetchone()
            chosen = _chosen(conn)
        if not row or not row["picture"] or not chosen:
            return None
        # The name covers the server too: another one may use the same IDs.
        entry = sha256(f"{chosen.place} {media_id}".encode()).hexdigest()[:16]
        name = f"{entry}-{_picture_version(row['picture'])}"
        for content_type, extension in EXTENSIONS.items():
            file = self._pictures / f"{name}.{extension}"
            with contextlib.suppress(FileNotFoundError):
                return Picture(file.read_bytes(), content_type)
        if self._problem:
            return None  # Don't let every picture wait for a server that is away.
        try:
            picture = self._media_server.picture(chosen.connection, row["picture"])
        except MediaServerError as error:
            log.warning("Could not get a picture: %s", error)
            return None
        if picture:
            self._keep(picture, entry, name)
        return picture

    def _keep(self, picture: Picture, entry: str, name: str) -> None:
        self._pictures.mkdir(exist_ok=True)
        for old in self._pictures.glob(f"{entry}-*"):
            old.unlink(missing_ok=True)
        new = self._pictures / f"new-{threading.get_ident()}"
        new.write_bytes(picture.content)
        new.replace(self._pictures / f"{name}.{EXTENSIONS[picture.content_type]}")


def _chosen(conn: sqlite3.Connection) -> Chosen | None:
    saved = settings.get(conn, "media_server")
    if not saved:
        return None
    return Chosen(Connection.from_saved(saved["connection"]), MusicLibrary(**saved["library"]))


def _save(conn: sqlite3.Connection, chosen: Chosen) -> None:
    settings.put(conn, "media_server", asdict(chosen))


def _replace_artists(conn: sqlite3.Connection, artists: list[LibraryArtist]) -> None:
    conn.execute("DELETE FROM library_artists")
    conn.executemany(
        "INSERT INTO library_artists (media_id, mbid, name, picture, position)"
        " VALUES (?, ?, ?, ?, ?)",
        [(a.media_id, a.mbid, a.name, a.picture, n) for n, a in enumerate(artists)],
    )


def _picture_version(picture: str | None) -> str | None:
    return sha256(picture.encode()).hexdigest()[:16] if picture else None
