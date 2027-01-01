"""Who may use Tourtape: how one signs in, and the browsers that are signed in.

There are three stages. All are read from the database each time, so that a reset from the
command line works while the app runs.

1. No media server is connected: first-run setup is open. Whoever signs in there last gets a
   session, and finishes the other steps with it.
2. A media server is connected, but no method was chosen, for example after a reset. The media
   server account that made the connection is accepted, and the code that a reset printed.
3. A method was chosen, and only that one is accepted.
"""

import secrets
import sqlite3
import threading
import unicodedata
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from hashlib import sha256
from ipaddress import ip_address, ip_network

from argon2 import PasswordHasher
from argon2.exceptions import VerifyMismatchError

from tourtape import settings
from tourtape.database import Database
from tourtape.runtime import Clock

SESSION_TIME = timedelta(days=90)
PROOF_TIME = timedelta(hours=1)
SHORTEST_PASSWORD = 8

FREE_ATTEMPTS = 5
FIRST_WAIT = timedelta(seconds=30)
LONGEST_WAIT = timedelta(minutes=15)
FORGET_ATTEMPTS_AFTER = timedelta(days=1)

SIGN_IN = "sign_in"  # The method and the password's hash.
RESET_CODE = "sign_in_reset_code"
CONNECTION_DRAFT = "media_server_draft"  # Goes when the session that made it may have ended.


class Method(StrEnum):
    PASSWORD = "password"  # noqa: S105
    MEDIA_SERVER = "media_server"
    EITHER = "either"


class Refused(Exception):
    """The message is meant for the user."""


class TooManyAttempts(Refused):
    pass


@dataclass(frozen=True)
class Session:
    id: str
    account_id: str | None
    account_seen_at: datetime | None


@dataclass(frozen=True)
class WaysIn:
    """What the sign-in page offers now."""

    method: Method | None
    password: bool
    media_server: bool
    code: bool


class Access:
    def __init__(self, database: Database, clock: Clock):
        self._database = database
        self._clock = clock
        self._hasher = PasswordHasher()
        self._attempts = Attempts(clock)
        self._checking_password = threading.Lock()
        self._noted_code: str | None = None  # See `is_first_wrong_code`.

    def setup_is_open(self) -> bool:
        with self._database.read() as conn:
            return _setup_is_open(conn)

    def ways_in(self, conn: sqlite3.Connection | None = None) -> WaysIn:
        if conn:
            return _ways_in(conn)
        with self._database.read() as conn:
            return _ways_in(conn)

    # Sessions

    def session(self, key: str) -> Session | None:
        with self._database.read() as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE key_hash = ? AND expires_at > ?",
                [_hash(key), self._clock.now().isoformat()],
            ).fetchone()
        if not row:
            return None
        seen_at = row["account_seen_at"]
        return Session(
            row["key_hash"], row["account_id"], seen_at and datetime.fromisoformat(seen_at)
        )

    def sign_out(self, keys: list[str]) -> None:
        with self._database.write() as conn:
            for key in keys:
                conn.execute("DELETE FROM sessions WHERE key_hash = ?", [_hash(key)])

    def confirm(self, conn: sqlite3.Connection, session: Session) -> None:
        """Makes sure that a session still exists. Call this in the transaction that saves
        something, if the request waited for an outside service since it was let in."""
        if not conn.execute("SELECT 1 FROM sessions WHERE key_hash = ?", [session.id]).fetchone():
            raise Refused("Your session has ended. Please sign in again.")

    def end_other_sessions(self, conn: sqlite3.Connection, session: Session) -> None:
        conn.execute("DELETE FROM sessions WHERE key_hash != ?", [session.id])

    def _start_session(self, conn: sqlite3.Connection, account_id: str | None = None) -> str:
        """Returns the key that the browser has to keep."""
        now = self._clock.now()
        key = secrets.token_urlsafe()
        conn.execute("DELETE FROM sessions WHERE expires_at <= ?", [now.isoformat()])
        conn.execute(
            "INSERT INTO sessions VALUES (?, ?, ?, ?)",
            [
                _hash(key),
                (now + SESSION_TIME).isoformat(),
                account_id,
                account_id and now.isoformat(),
            ],
        )
        return key

    def _remember_account(
        self, conn: sqlite3.Connection, session: Session, account_id: str
    ) -> None:
        changed = conn.execute(
            "UPDATE sessions SET account_id = ?, account_seen_at = ? WHERE key_hash = ?",
            [account_id, self._clock.now().isoformat(), session.id],
        )
        if not changed.rowcount:
            raise Refused("Your session has ended. Please sign in again.")

    # Signing in

    def connect_account(
        self, conn: sqlite3.Connection, session: Session | None, account_id: str
    ) -> str | None:
        """Someone signed in to the media server to connect it. During first-run setup this
        claims Tourtape and returns the key of a new session. Later it needs a session."""
        if _setup_is_open(conn):
            conn.execute("DELETE FROM sessions")
            return self._start_session(conn, account_id)
        if not session:
            raise Refused("Setup was finished in another browser. Please sign in.")
        self._remember_account(conn, session, account_id)
        return None

    def with_account(
        self, conn: sqlite3.Connection, session: Session | None, account_id: str
    ) -> str | None:
        """Accepts the media server account that made the connection. Someone who has a session
        only shows that the account works, and gets no new one."""
        if account_id != _connected_account_id(conn):
            raise Refused("This isn't the account that connected Tourtape, so it can't sign in.")
        if session:
            self._remember_account(conn, session, account_id)
            return None
        if not _ways_in(conn).media_server:
            raise Refused("Tourtape is set to accept only its password.")
        return self._start_session(conn, account_id)

    def with_password(self, password: str, address: str) -> str:
        # One at a time: many at once would get around the limit, and each needs 64 MB.
        with self._checking_password:
            self._attempts.check(address)
            with self._database.read() as conn:
                saved = settings.get(conn, SIGN_IN, {}).get("password")
            if not saved:
                raise Refused("Tourtape has no password now.")
            try:
                self._hasher.verify(saved, _normal(password))
            except VerifyMismatchError:
                self._attempts.failed(address)
                raise Refused("That password is wrong.") from None
            self._attempts.succeeded(address)
        with self._database.write() as conn:
            if settings.get(conn, SIGN_IN, {}).get("password") != saved:
                raise Refused("The password was just changed. Please try again.")
            return self._start_session(conn)

    def with_code(self, code: str) -> str:
        """The code is long and random, so attempts need no limit. It works once."""
        code = "".join(c for c in code.upper() if c.isalnum())
        with self._database.write() as conn:
            saved = settings.get(conn, RESET_CODE)
            if not saved or not secrets.compare_digest(saved, _hash(code)):
                raise Refused("That code is wrong, or it was used already.")
            settings.remove(conn, RESET_CODE)
            return self._start_session(conn)

    def is_first_wrong_code(self) -> bool:
        """Whether nobody entered a wrong code before since the last reset. Attempts have no limit,
        so only this one is worth an entry in the log."""
        with self._database.read() as conn:
            saved = settings.get(conn, RESET_CODE)
        if not saved or saved == self._noted_code:
            return False
        self._noted_code = saved
        return True

    # Changing the method

    def needs_media_server_test(self, session: Session, method: Method) -> bool:
        """Whether the user first has to show that the media server account works."""
        with self._database.read() as conn:
            return self._needs_test(conn, session, method)

    def _needs_test(self, conn: sqlite3.Connection, session: Session, method: Method) -> bool:
        current = _ways_in(conn).method
        if method in (Method.PASSWORD, current):
            return False
        if (current, method) == (Method.MEDIA_SERVER, Method.EITHER):
            return False  # It only gets easier to sign in.
        return (
            session.account_id != _connected_account_id(conn)
            or not session.account_seen_at
            or self._clock.now() - session.account_seen_at >= PROOF_TIME
        )

    def choose(self, session: Session, method: Method, password: str, again: str) -> str:
        """Saves the method and password, ends every session and returns the key of a new one."""
        chosen = {"method": method}
        if method != Method.MEDIA_SERVER:
            if len(password) < SHORTEST_PASSWORD:
                raise Refused(f"Type a password of at least {SHORTEST_PASSWORD} characters.")
            if password != again:
                raise Refused("The two passwords are not the same.")
            chosen["password"] = self._hasher.hash(_normal(password))
        with self._database.write() as conn:
            if _setup_is_open(conn):
                raise Refused("Connect your media server first.")
            if self._needs_test(conn, session, method):
                raise Refused("First test signing in with your media server account.")
            # What was shown to work stays known in the new session.
            key = self._start_session(conn)
            conn.execute(
                "UPDATE sessions SET (account_id, account_seen_at) ="
                " (SELECT account_id, account_seen_at FROM sessions WHERE key_hash = ?)"
                " WHERE key_hash = ?",
                [session.id, _hash(key)],
            )
            if not conn.execute("DELETE FROM sessions WHERE key_hash = ?", [session.id]).rowcount:
                raise Refused("Your session has ended. Please sign in again.")
            conn.execute("DELETE FROM sessions WHERE key_hash != ?", [_hash(key)])
            settings.put(conn, SIGN_IN, chosen)
            settings.remove(conn, RESET_CODE)
            settings.remove(conn, CONNECTION_DRAFT)
        return key


def reset(database: Database) -> str | None:
    """Forgets the method and password and ends every session. Returns a code to sign in with,
    or None if first-run setup is still open. Only the command line may call this."""
    code = secrets.token_hex(12).upper()
    with database.write() as conn:
        if _setup_is_open(conn):
            return None
        settings.remove(conn, SIGN_IN)
        settings.put(conn, RESET_CODE, _hash(code))
        settings.remove(conn, CONNECTION_DRAFT)
        conn.execute("DELETE FROM sessions")
        conn.execute("DELETE FROM media_server_sign_ins")
    return "-".join(code[start : start + 4] for start in range(0, len(code), 4))


class Attempts:
    """Makes the wait longer with each wrong password from the same place."""

    def __init__(self, clock: Clock):
        self._clock = clock
        self._wrong: dict[str, tuple[int, datetime]] = {}  # How many, and the last one.

    def check(self, address: str) -> None:
        now = self._clock.now()
        self._wrong = {
            place: (count, min(last, now))  # The clock can have been set back since.
            for place, (count, last) in self._wrong.items()
            if now - last < FORGET_ATTEMPTS_AFTER
        }
        count, last = self._wrong.get(place_of(address), (0, now))
        if count < FREE_ATTEMPTS:
            return
        wait = min(FIRST_WAIT * 2 ** min(count - FREE_ATTEMPTS, 10), LONGEST_WAIT)
        left = (last + wait - now).total_seconds()
        if left > 0:
            time = f"{left:.0f} seconds" if left <= 60 else f"{left / 60:.0f} minutes"
            raise TooManyAttempts(f"Too many wrong passwords. Try again in {time}.")

    def failed(self, address: str) -> None:
        count, _ = self._wrong.get(place_of(address), (0, None))
        self._wrong[place_of(address)] = (count + 1, self._clock.now())

    def succeeded(self, address: str) -> None:
        self._wrong.pop(place_of(address), None)


def place_of(address: str) -> str:
    """One device can have countless IPv6 addresses, but they share their first half."""
    try:
        ip = ip_address(address)
    except ValueError:
        return address
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return str(ip) if ip.version == 4 else str(ip_network((int(ip), 64), strict=False))


def _setup_is_open(conn: sqlite3.Connection) -> bool:
    return _connected_account_id(conn) is None


def _connected_account_id(conn: sqlite3.Connection) -> str | None:
    saved = settings.get(conn, "media_server")
    return saved["connection"]["account"]["id"] if saved else None


def _ways_in(conn: sqlite3.Connection) -> WaysIn:
    saved = settings.get(conn, SIGN_IN)
    method = Method(saved["method"]) if saved else None
    return WaysIn(
        method=method,
        password=method in (Method.PASSWORD, Method.EITHER),
        media_server=method != Method.PASSWORD,
        code=settings.get(conn, RESET_CODE) is not None,
    )


def _hash(key: str) -> str:
    """Enough for what is long and random. Passwords need a slow hash instead."""
    return sha256(key.encode()).hexdigest()


def _normal(password: str) -> str:
    """The same letters can be sent in two ways, depending on the keyboard."""
    return unicodedata.normalize("NFC", password)
