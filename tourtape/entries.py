"""What happened outside of the checks, for Activity: work of Tourtape, and what the user did with
artists and songs.

Call these in the same transaction as the change, so that Activity never misses one.
"""

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime

from tourtape.redaction import redact
from tourtape.tours import SongId

KEPT = 200  # Of what the user did, and as many of the work of Tourtape.
# What can still be going on, besides something about one artist (see `about`).
MEDIA_SERVER = "media server"
SETLISTFM = "setlist.fm"


@dataclass(frozen=True)
class Entry:
    id: int
    at: datetime
    by_user: bool
    artist_mbid: str | None  # None if it isn't about one artist. So is the name.
    artist: str | None
    song: SongId | None
    message: str
    failed: bool
    times: int  # How often the same failure happened in a row.
    last_at: datetime


def about(work: str, artist: str) -> str:
    """Names work for one artist that can go on: "tour", "reading" or "rebuild"."""
    return f"{work} {artist}"


def by_user(
    conn: sqlite3.Connection,
    now: datetime,
    message: str,
    mbid: str | None,
    artist: str | None,
    song: SongId | None = None,
) -> None:
    """The user did something."""
    _add(conn, now, message, mbid, artist, song=song, by_user=True)


def tell(conn: sqlite3.Connection, now: datetime, mbid: str, change: str) -> None:
    """Something changed for a tracked artist. Until `end` is called for "tour", what changes for
    them next is added to it."""
    going_on = about("tour", mbid)
    added = conn.execute(
        "UPDATE activity SET message = message || ' ' || ?, last_at = ? WHERE going_on = ?",
        [redact(change), now.isoformat(), going_on],
    )
    if added.rowcount:
        return
    artist = conn.execute("SELECT name FROM tracked_artists WHERE mbid = ?", [mbid]).fetchone()
    if artist:
        _add(conn, now, change, mbid, artist["name"], going_on=going_on)


def fail(
    conn: sqlite3.Connection,
    now: datetime,
    going_on: str,
    message: str,
    mbid: str | None = None,
    artist: str | None = None,
) -> None:
    """Something failed. The same failure is only counted, until `end` is called for it."""
    again = conn.execute(
        "UPDATE activity SET times = times + 1, last_at = ? WHERE going_on = ? AND message = ?",
        [now.isoformat(), going_on, redact(message)],
    )
    if not again.rowcount:
        end(conn, going_on)
        _add(conn, now, message, mbid, artist, failed=True, going_on=going_on)


def end(conn: sqlite3.Connection, *going_on: str) -> None:
    """This doesn't go on any more, so what comes next is something new."""
    conn.executemany(
        "UPDATE activity SET going_on = NULL WHERE going_on = ?",
        [(name,) for name in going_on],
    )


def newest_first(conn: sqlite3.Connection) -> list[Entry]:
    return [
        Entry(
            id=row["id"],
            at=datetime.fromisoformat(row["happened_at"]),
            by_user=bool(row["by_user"]),
            artist_mbid=row["artist_mbid"],
            artist=row["artist_name"],
            song=SongId(*json.loads(row["song"])) if row["song"] else None,
            message=row["message"],
            failed=bool(row["failed"]),
            times=row["times"],
            last_at=datetime.fromisoformat(row["last_at"]),
        )
        for row in conn.execute("SELECT * FROM activity ORDER BY id DESC")
    ]


def _add(
    conn: sqlite3.Connection,
    now: datetime,
    message: str,
    mbid: str | None,
    artist: str | None,
    *,
    song: SongId | None = None,
    by_user: bool = False,
    failed: bool = False,
    going_on: str | None = None,
) -> None:
    at = now.isoformat()
    conn.execute(
        "INSERT INTO activity (happened_at, last_at, by_user, artist_mbid, artist_name, song,"
        " message, failed, going_on) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            *(at, at, by_user, mbid, artist, song and json.dumps(song)),
            *(redact(message), failed, going_on),
        ],
    )
    conn.execute(
        "DELETE FROM activity WHERE by_user = ?1 AND id NOT IN"
        " (SELECT id FROM activity WHERE by_user = ?1 ORDER BY id DESC LIMIT ?2)",
        [by_user, KEPT],
    )
