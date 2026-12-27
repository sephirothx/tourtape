"""The boundary to the media server (ADR 0003).

The rest of Tourtape uses only what is in this file. What is particular to Plex is in plex.py.
Tokens are left out of every repr, so that they can't end up in a log by accident.
"""

from dataclasses import dataclass, field
from typing import Protocol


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


@dataclass(frozen=True)
class Picture:
    content: bytes = field(repr=False)
    content_type: str


class MediaServer(Protocol):
    """Every method asks an outside service, so it can be slow and can raise MediaServerError."""

    name: str

    def start_sign_in(self, return_url: str) -> SignIn: ...

    def finish_sign_in(self, sign_in_id: str) -> Account | None:
        """The account, or None while the user hasn't signed in yet."""

    def servers(self, account: Account) -> list[Server]: ...

    def connect(self, account: Account, server_id: str, address: str | None) -> Connection:
        """Finds the server, at the address the user typed or else at one it is known to have."""

    def reconnect(self, connection: Connection) -> Connection:
        """The same connection, or one with a new address if the server has moved."""

    def music_libraries(self, connection: Connection) -> list[MusicLibrary]: ...

    def artists(self, connection: Connection, library_id: str) -> list[LibraryArtist]: ...

    def picture(self, connection: Connection, picture: str) -> Picture | None: ...
