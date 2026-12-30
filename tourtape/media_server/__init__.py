"""The boundary to the media server (ADR 0003).

The rest of Tourtape uses only what is in this file. What is particular to Plex is in plex.py.
Tokens are left out of every repr, so that they can't end up in a log by accident.
"""

from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Literal, Protocol


class MediaServerError(Exception):
    """Something went wrong. The message is meant for the user."""


class Unreachable(MediaServerError):
    """No usable answer. It says nothing about what the media server holds."""


class SignInNeeded(MediaServerError):
    """The media server no longer accepts the saved sign-in."""


class SignInExpired(MediaServerError):
    """The sign-in was started too long ago."""


@dataclass(frozen=True)
class SignIn:
    id: str
    url: str  # Where the user signs in.


@dataclass(frozen=True)
class Account:
    id: str  # Stays the same when the user changes their name or e-mail address.
    name: str
    token: str = field(repr=False)


@dataclass(frozen=True)
class Server:
    id: str
    name: str
    owned: bool


@dataclass(frozen=True)
class Connection:
    """A server at an address where it was found, with what is needed to use it."""

    account: Account
    server_id: str
    server_name: str
    address: str
    address_typed: bool  # By the user, so no other address is tried.
    token: str = field(repr=False)

    @classmethod
    def from_saved(cls, saved: dict) -> Connection:
        return cls(**{**saved, "account": Account(**saved["account"])})


@dataclass(frozen=True)
class MusicLibrary:
    id: str
    name: str


@dataclass(frozen=True)
class LibraryArtist:
    media_id: str
    mbid: str | None
    name: str
    picture: str | None


class AlbumKind(IntEnum):
    """What an album holds. The first ones are preferred for a tour playlist."""

    STUDIO_ALBUM = 0  # Also if the media server doesn't know.
    EP_OR_SINGLE = 1
    COMPILATION = 2
    LIVE = 3
    OTHER = 4  # Demos, remixes and the like.

    @classmethod
    def of(cls, primary: str | None, secondary: Collection[str]) -> AlbumKind:
        """From the types that MusicBrainz and Lidarr give an album."""
        if "Live" in secondary:
            return cls.LIVE
        if "Compilation" in secondary:
            return cls.COMPILATION
        if secondary:
            return cls.OTHER
        if primary == "Album":
            return cls.STUDIO_ALBUM
        return cls.EP_OR_SINGLE if primary in ("EP", "Single") else cls.OTHER


@dataclass(frozen=True)
class Track:
    id: str
    title: str
    album_id: str | None
    album: str | None
    album_kind: AlbumKind
    released: str | None  # When the album came out: "1997-05-21", or "1997" if only that is known.
    guid: str | None = None  # Of the recording, which can be on several albums.
    artist_id: str | None = None  # A LibraryArtist's media_id.
    artist: str | None = None  # Who plays it. On a compilation, this isn't the artist above.
    album_artist: str | None = None  # The name of the artist above.


@dataclass(frozen=True)
class Playlist:
    id: str
    guid: str | None  # Unlike the ID, no other playlist ever gets the same one.


@dataclass(frozen=True)
class Link:
    label: str
    url: str
    hint: str = ""  # What the user should know before opening it.
    device: Literal["", "phone", "computer"] = ""  # Shown only there. A tablet counts as a phone.


@dataclass(frozen=True)
class Picture:
    content: bytes = field(repr=False)
    content_type: str


class MediaServer(Protocol):
    """Every method asks an outside service, so it can be slow and can raise MediaServerError."""

    name: str
    address_example: str  # Of a server, as a user would type it.

    def start_sign_in(self, return_url: str) -> SignIn: ...

    def finish_sign_in(self, sign_in_id: str) -> Account | None:
        """The account, or None while the user hasn't signed in yet."""

    def servers(self, account: Account) -> list[Server]: ...

    def connect(self, account: Account, server_id: str, address: str | None) -> Connection:
        """Finds the server, at the address the user typed or else at one it is known to have."""

    def reconnect(self, connection: Connection) -> Connection:
        """The same connection, at the best address where the server answers now."""

    def music_libraries(self, connection: Connection) -> list[MusicLibrary]: ...

    def artists(self, connection: Connection, library_id: str) -> list[LibraryArtist]: ...

    def tracks(self, connection: Connection, library_id: str, artist_id: str) -> list[Track]:
        """The tracks on an artist's own albums. `artist_id` is a LibraryArtist's media_id."""

    def track(self, connection: Connection, library_id: str, track_id: str) -> Track | None:
        """None only if the server says that the library doesn't have it."""

    def search_tracks(
        self, connection: Connection, library_id: str, title: str, most: int
    ) -> list[Track]:
        """The tracks of the whole library that have this in their title, but not more than
        `most`."""

    def picture(self, connection: Connection, picture: str) -> Picture | None: ...

    # Playlists, which belong to the account that connected the server

    def create_playlist(
        self, connection: Connection, name: str, track_ids: list[str]
    ) -> Playlist: ...

    def find_playlist(self, connection: Connection, name: str) -> Playlist | None:
        """The playlist with exactly this name. Only safe with a name that nobody else uses."""

    def has_playlist(self, connection: Connection, playlist: Playlist) -> bool:
        """False only if the server says that it is gone."""

    def rename_playlist(self, connection: Connection, playlist: Playlist, name: str) -> None: ...

    def fill_playlist(
        self,
        connection: Connection,
        playlist: Playlist,
        track_ids: list[str],
        before_change: Callable[[], None],
    ) -> None:
        """Makes these the playlist's tracks, each once. If they aren't already, it first calls
        `before_change`.

        The playlist is never empty on the way: old tracks are removed only when all the new
        ones are there. After a failure, doing it again puts it right.
        """

    def playlist_links(self, connection: Connection, playlist: Playlist) -> list[Link]:
        """Where the user can open the playlist, the best way first. Asks nobody."""
