"""The connection to Lidarr: its address and key, which albums it knows, and asking for one."""

import logging
import sqlite3
import ssl
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import httpx2

from tourtape import settings
from tourtape.database import Database
from tourtape.media_server import AlbumKind
from tourtape.outside import http_client
from tourtape.redaction import redact
from tourtape.runtime import Runtime

log = logging.getLogger(__name__)

CONNECTION = "lidarr"
NEW_CONNECTION = "lidarr_new"  # One that was entered, but didn't pass its test yet.
ASKS = "lidarr_asks"  # Whether the user is asked about albums. Otherwise Lidarr is off.
PORT = 8686
EARLIEST_YEAR = "1860"  # An unknown date can arrive as the year 1.


class LidarrError(Exception):
    """Something went wrong. The message is meant for the user."""


class NotAnAddress(LidarrError):
    def __init__(self) -> None:
        super().__init__(
            "That doesn't look like an address. Type a name or number, such as "
            f"tower.example.ts.net or http://192.0.2.10:{PORT}/lidarr."
        )


class NotUsable(LidarrError):
    """It is of no use to go on asking until the connection works again."""


class Unreachable(NotUsable):
    pass


class KeyRefused(NotUsable):
    def __init__(self) -> None:
        super().__init__("Lidarr refused this key. You find it in Lidarr under Settings, General.")


class NotLidarr(NotUsable):
    def __init__(self, address: str) -> None:
        super().__init__(f"Something answers at {address}, but it isn't Lidarr.")


class NotAddable(LidarrError):
    """Nothing was sent, because Lidarr couldn't add the album."""


class AlbumUnknown(NotAddable):
    """Its metadata service doesn't have the album either."""


class NotUnderstood(LidarrError):
    def __init__(self) -> None:
        super().__init__("Tourtape doesn't understand the answer of Lidarr.")


@dataclass(frozen=True)
class Connection:
    address: str  # With the URL base, if there is one.
    key: str = field(repr=False)


@dataclass(frozen=True)
class Artist:
    id: int
    monitored: bool
    is_new: bool  # Whether Lidarr is still adding them.


@dataclass(frozen=True)
class Album:
    id: int
    mbid: str  # Unlike the ID, no other album ever gets the same one.
    title: str
    kind: AlbumKind
    types: str  # What Lidarr calls it, such as "Album, Live".
    released: str | None  # A day, such as "1997-05-21".
    monitored: bool  # Whether Lidarr is set to get it.
    artist_id: int
    is_read: bool  # Whether Lidarr knows its editions. It doesn't right after adding it.
    files: int  # How many of its tracks Lidarr has.
    searched: str | None  # When Lidarr last asked an indexer about it.


@dataclass(frozen=True)
class Track:
    id: int
    title: str
    album_id: int
    in_lidarr: bool  # Whether Lidarr has a file of it.


@dataclass(frozen=True)
class Command:
    """A task of Lidarr. It lists those of the last minutes."""

    id: int
    name: str
    ended: bool
    about: dict[str, Any]

    def reads(self, album: Album, *, with_all: bool = False) -> bool:
        """Whether it reads from the metadata service what is on this album. `with_all` also counts
        the daily one for all artists, which can take hours."""
        if self.name == "RefreshAlbum":
            return self.about.get("albumId") == album.id
        if self.name not in ("RefreshArtist", "BulkRefreshArtist"):
            return False
        artists = self.about.get("artistIds")
        return album.artist_id in artists if artists else with_all

    def searches_for(self, album: Album) -> bool:
        if self.name == "AlbumSearch":
            return album.id in (self.about.get("albumIds") or [])
        return self.name == "MissingAlbumSearch" and (
            self.about.get("artistId") in (None, album.artist_id)
        )


class Lidarr:
    def __init__(self, runtime: Runtime, database: Database):
        self._database = database
        self._http = http_client(runtime.timeout_seconds, {"Accept": "application/json"})

    # The connection

    def connection(self, conn: sqlite3.Connection) -> Connection | None:
        """The saved one, even if Lidarr is off. Never show or log its key."""
        saved = settings.get(conn, CONNECTION)
        return Connection(**saved) if saved else None

    def new_connection(self, conn: sqlite3.Connection) -> Connection | None:
        """One that was entered, but didn't pass its test yet. Never show or log its key."""
        saved = settings.get(conn, NEW_CONNECTION)
        return Connection(**saved) if saved else None

    def asks(self, conn: sqlite3.Connection) -> bool:
        return settings.get(conn, ASKS, True)

    def in_use(self, conn: sqlite3.Connection) -> Connection | None:
        """None if Lidarr is off or not connected. Then nothing may be sent to it."""
        return self.connection(conn) if self.asks(conn) else None

    def test(self, connection: Connection) -> None:
        """Raises unless Lidarr is at the address and accepts the key."""
        try:
            status = self._get(connection, "/system/status")
        except NotUnderstood as error:
            raise NotLidarr(connection.address) from error
        if not isinstance(status, dict) or status.get("appName") != "Lidarr":
            raise NotLidarr(connection.address)

    def save(self, conn: sqlite3.Connection, connection: Connection) -> None:
        settings.put(conn, CONNECTION, {"address": connection.address, "key": connection.key})
        settings.remove(conn, NEW_CONNECTION)

    def put_aside(self, conn: sqlite3.Connection, connection: Connection) -> None:
        """Keeps one that failed its test, to be tested again. The one in use stays in use. If it
        is that one, the user went back to it, so nothing is kept aside any more."""
        if connection == self.connection(conn):
            self.discard_new_connection(conn)
        else:
            settings.put(
                conn, NEW_CONNECTION, {"address": connection.address, "key": connection.key}
            )

    def discard_new_connection(self, conn: sqlite3.Connection) -> None:
        settings.remove(conn, NEW_CONNECTION)

    def turn(self, conn: sqlite3.Connection, *, on: bool) -> None:
        settings.put(conn, ASKS, on)

    # What it knows

    def artist(self, connection: Connection, mbid: str) -> Artist | None:
        """None if Lidarr doesn't have this artist."""
        rows = self._get(connection, "/artist", mbId=mbid)
        with _understanding():
            for row in rows:
                if row["foreignArtistId"].lower() == mbid.lower():
                    return Artist(
                        _id(row["id"]), _flag(row["monitored"]), bool(row.get("addOptions"))
                    )
        return None

    def albums(self, connection: Connection, artist: Artist) -> list[Album]:
        rows = self._get(connection, "/album", artistId=artist.id)
        with _understanding():
            return [_album(row) for row in rows]

    def tracks(self, connection: Connection, artist: Artist) -> list[Track]:
        """Of the edition of each album that Lidarr would get."""
        rows = self._get(connection, "/track", artistId=artist.id)
        with _understanding():
            return [
                Track(
                    _id(row["id"]),
                    _text(row["title"]),
                    _id(row["albumId"]),
                    bool(row.get("hasFile")),
                )
                for row in rows
                if row.get("title")
            ]

    def album(self, connection: Connection, album_id: int) -> Album | None:
        """None if Lidarr doesn't have it any more."""
        row = self._get(connection, f"/album/{album_id}")
        with _understanding():
            return _album(row) if row is not None else None

    def album_by_mbid(self, connection: Connection, mbid: str) -> Album | None:
        """None if Lidarr doesn't have this album."""
        rows = self._get(connection, "/album", foreignAlbumId=mbid)
        with _understanding():
            found = [row for row in rows if row["foreignAlbumId"].lower() == mbid.lower()]
            return _album(found[0]) if found else None

    # Asking for an album

    def check_settled(self, connection: Connection, artist_mbid: str, album_mbid: str) -> None:
        """Raises NotAddable while Lidarr is still adding this artist without this album.

        When it is done, it sets the artist's albums to what was asked for along with the artist.
        Another album that was asked for in between would be dropped then.
        """
        rows = self._get(connection, "/artist", mbId=artist_mbid)
        with _understanding():
            for options in (row["addOptions"] for row in rows if row.get("addOptions")):
                mbids = options.get("albumsToMonitor")
                # Lidarr looks at `monitor` only if no albums are listed.
                if album_mbid in mbids if mbids else options.get("monitor") == "all":
                    continue
                raise NotAddable("Lidarr is still adding this artist. Try again in a few minutes.")

    def prepare(
        self,
        connection: Connection,
        album_mbid: str,
        artist_mbid: str,
        others: Sequence[str] = (),
        *,
        everything: bool = False,
    ) -> dict[str, Any]:
        """What to send to `add` for an album that Lidarr doesn't have. This only reads. `others`
        are the artist's albums that the user asked for together with this one.

        An artist that Lidarr doesn't have either comes with the album. They get the defaults of
        Lidarr's first folder, and nothing but these albums is monitored. With `everything` it is
        all that their metadata profile allows, now and in future.
        """
        found = self._get(connection, "/album/lookup", term=f"lidarr:{album_mbid}")
        artists = self._get(connection, "/artist", mbId=artist_mbid)
        folders = self._get(connection, "/rootfolder")
        with _understanding():
            album = next(
                (row for row in found or [] if row["foreignAlbumId"].lower() == album_mbid), None
            )
            # Otherwise Lidarr would add somebody whom the user didn't confirm.
            if not album or album["artist"]["foreignArtistId"].lower() != artist_mbid:
                raise AlbumUnknown("Lidarr can't find this album.")
            known = [row for row in artists if row["foreignArtistId"].lower() == artist_mbid]
            if known:
                artist = known[0]
            else:
                usable = [
                    row
                    for row in folders
                    if row.get("accessible")
                    and row["defaultQualityProfileId"]
                    and row["defaultMetadataProfileId"]
                ]
                if not usable:
                    raise NotAddable(
                        "Lidarr has no usable root folder with default profiles. "
                        "Set one up in Lidarr under Settings, Media Management."
                    )
                artist = album["artist"] | {
                    "rootFolderPath": usable[0]["path"],
                    "qualityProfileId": usable[0]["defaultQualityProfileId"],
                    "metadataProfileId": usable[0]["defaultMetadataProfileId"],
                    "tags": usable[0].get("defaultTags") or [],
                    "monitored": True,  # Otherwise Lidarr wouldn't go on looking for the album.
                    "monitorNewItems": "all" if everything else "none",
                    # It ignores `monitor` if there are `albumsToMonitor`.
                    "addOptions": {
                        **(
                            {"monitor": "all", "albumsToMonitor": []}
                            if everything
                            else {"albumsToMonitor": [album_mbid, *others]}
                        ),
                        # Tourtape asks for the search of single albums itself, as Lidarr first
                        # looks through the whole music folder (see album_searches.py).
                        "searchForMissingAlbums": everything,
                    },
                }
            return album | {
                "artist": artist,
                "monitored": True,
                # Lidarr could forget that for days, and then search once more.
                "addOptions": {"searchForNewAlbum": False},
            }

    def add(self, connection: Connection, prepared: dict[str, Any]) -> None:
        """Adds an album. Lidarr keeps it, whatever its metadata profile says, because it was
        added by hand."""
        self._ask(connection, "POST", "/album", json=prepared)

    def monitor(self, connection: Connection, album_id: int) -> None:
        """Sets Lidarr to get this album."""
        self._ask(
            connection, "PUT", "/album/monitor", json={"albumIds": [album_id], "monitored": True}
        )

    def search(self, connection: Connection, album_id: int) -> int:
        """Has Lidarr search for the album now, and returns the ID of that command. That says
        nothing about what it will find."""
        return self._command(connection, "AlbumSearch", albumIds=[album_id])

    def read_album(self, connection: Connection, album_id: int) -> int:
        """Has Lidarr read from its metadata service what is on the album."""
        return self._command(connection, "RefreshAlbum", albumId=album_id)

    def _command(self, connection: Connection, name: str, **about: Any) -> int:
        response = self._ask(connection, "POST", "/command", json={"name": name, **about})
        with _understanding():
            return _id(response.json()["id"])

    def commands(self, connection: Connection) -> list[Command]:
        """What Lidarr does now, will do next, or did in the last minutes."""
        rows = self._get(connection, "/command")
        with _understanding():
            return [
                Command(
                    _id(row["id"]),
                    _text(row["name"]),
                    row["status"] not in ("queued", "started"),
                    row.get("body") or {},
                )
                for row in rows
            ]

    # Requests

    def _get(self, connection: Connection, path: str, **params: Any) -> Any:
        """The answer, or None for "not found"."""
        response = self._ask(connection, "GET", path, params=params)
        if response.status_code == 404:
            return None
        try:
            return response.json()
        except ValueError as error:
            raise NotUnderstood from error

    def _ask(
        self, connection: Connection, method: str, path: str, **options: Any
    ) -> httpx2.Response:
        """A usable answer. Only a GET can also give a "not found"."""
        address = connection.address
        try:
            response = self._http.request(
                method, f"{address}/api/v1{path}", headers={"X-Api-Key": connection.key}, **options
            )
        except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as error:
            # A ValueError is about a name that can't exist, such as one with two dots in a row.
            if _is_about_certificate(error):
                raise Unreachable(
                    f"Tourtape doesn't trust the certificate of {address}. A self-signed one "
                    "can't be used, so type Lidarr's http address."
                ) from error
            raise Unreachable(f"Tourtape can't reach Lidarr at {address}.") from error
        status = response.status_code
        if response.is_success or (status == 404 and method == "GET"):
            return response
        if response.is_redirect:
            raise Unreachable(
                f"{address} leads to another address, and Tourtape doesn't send your key there. "
                "If Lidarr has a URL base, add it to the address, "
                f"such as http://tower:{PORT}/lidarr."
            )
        if status in (401, 403):
            raise KeyRefused
        # It can hold names of files and the like, so it is only for the logs. Shortened after
        # the key is removed, as half a key isn't recognised.
        log.warning(
            "Lidarr answered %s with error %s: %s", path, status, redact(response.text)[:300]
        )
        if status in (502, 503, 504):  # Of a proxy in front of it.
            raise Unreachable(f"Tourtape can't reach Lidarr at {address}. It gave error {status}.")
        raise LidarrError(f"Lidarr answered with error {status}.")


@contextmanager
def _understanding() -> Iterator[None]:
    """Around code that reads an answer."""
    try:
        yield
    except (AttributeError, LookupError, TypeError, ValueError) as error:
        log.exception("Unexpected answer of Lidarr")
        raise NotUnderstood from error


def tidy_address(typed: str) -> str:
    """The address to use for what the user typed, such as `tower:8686` or a full URL."""
    typed = typed.strip()
    try:
        url = urlsplit(typed if "://" in typed else f"http://{typed}")
        port = url.port
    except ValueError as error:
        raise NotAnAddress from error
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or "?" in typed
        or "#" in typed
        or not typed.isprintable()
        or any(c.isspace() or c == "\\" for c in typed)
    ):
        raise NotAnAddress
    host = url.netloc.rstrip(":").lower()
    if port is None and "://" not in typed:
        host = f"{host}:{PORT}"
    return f"{url.scheme}://{host}{url.path.rstrip('/')}"


def _album(row: dict) -> Album:
    secondary = [_text(kind) for kind in row.get("secondaryTypes") or [] if kind != "Studio"]
    released = _text(row.get("releaseDate") or "")[:10]
    return Album(
        id=_id(row["id"]),
        mbid=_text(row["foreignAlbumId"]),
        title=_text(row["title"]),
        kind=AlbumKind.of(row.get("albumType"), secondary),
        types=", ".join([_text(row.get("albumType") or "Unknown"), *secondary]),
        released=released if released > EARLIEST_YEAR else None,
        monitored=_flag(row["monitored"]),
        artist_id=_id(row["artistId"]),
        is_read=bool(row.get("releases")),
        files=(row.get("statistics") or {}).get("trackFileCount") or 0,
        searched=row.get("lastSearchTime"),
    )


def _id(value: Any) -> int:
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError("Not an ID")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str):
        raise TypeError("Not text")
    value.encode()  # Raises if it holds half a character, which can't be kept.
    return value


def _flag(value: Any) -> bool:
    if not isinstance(value, bool):
        raise TypeError("Neither true nor false")
    return value


def _is_about_certificate(error: BaseException | None) -> bool:
    while error:
        if isinstance(error, ssl.SSLCertVerificationError):
            return True
        error = error.__cause__ or error.__context__
    return False
