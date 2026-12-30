"""What Tourtape's work changed for each artist, in words for the user.

It is part of the result of the running check. Without one, it is an entry of its own (see
entries.py). What changed is written down in the same transaction as the change, or as soon as the
media server has carried it out. So Activity knows about it even after a restart.
"""

import logging
import sqlite3
from collections.abc import Sequence
from datetime import datetime

from tourtape import entries
from tourtape.redaction import redact
from tourtape.tours import Tour

log = logging.getLogger(__name__)


def running(conn: sqlite3.Connection) -> int | None:
    """The check that runs now."""
    row = conn.execute("SELECT id FROM checks WHERE ended_at IS NULL").fetchone()
    return row and row["id"]


def tell(conn: sqlite3.Connection, now: datetime, mbid: str, change: str) -> None:
    """Keeps a change for a tracked artist."""
    if not change:
        return
    if not (check := running(conn)):
        entries.tell(conn, now, mbid, change)
    else:
        conn.execute(
            "INSERT INTO check_results (check_id, artist_mbid, artist_name, changes)"
            " SELECT ?, mbid, name, ? FROM tracked_artists WHERE mbid = ?"
            " ON CONFLICT DO UPDATE SET changes = trim(changes || ' ' || excluded.changes)",
            [check, redact(change), mbid],
        )


def will_tell(conn: sqlite3.Connection, mbid: str) -> bool:
    """Whether a check runs in which this artist's turn hasn't ended. Their playlist is then dealt
    with once more, so the check tells what goes wrong."""
    row = conn.execute(
        "SELECT 1 FROM check_results WHERE check_id = ? AND artist_mbid = ? AND checked = 1",
        [check := running(conn), mbid],
    ).fetchone()
    return check is not None and not row


def finish(conn: sqlite3.Connection, check: int, mbid: str, name: str, problem: str) -> None:
    """This artist was checked. `problem` is '' if nothing went wrong."""
    row = conn.execute(
        "INSERT INTO check_results (check_id, artist_mbid, artist_name, problem, checked)"
        " VALUES (?, ?, ?, ?, 1) ON CONFLICT DO UPDATE SET problem = excluded.problem, checked = 1"
        " RETURNING changes, problem",
        [check, mbid, name, redact(problem)],
    ).fetchone()
    log.info("Checked %s: %s", name, " ".join(filter(None, row)) or "nothing changed")


# In words


def about_tour(before: Tour | None, now: Tour | None) -> str:
    if not now:
        return f"setlist.fm no longer has the tour {before.label}." if before else ""
    if not before or before.label != now.label:
        return f"New tour: {now.label}, based on {_count(now.shows, 'show')}."
    if now.shows > before.shows:
        return f"{_count(now.shows - before.shows, 'more show')}, {now.shows} in all."
    if now.shows < before.shows:
        return f"{_count(before.shows - now.shows, 'show')} fewer, {now.shows} in all."
    if now.songs != before.songs:
        return "The songs of the tour changed."
    if (now.first_day, now.last_day) != (before.first_day, before.last_day):
        return "The dates of the tour changed."
    return ""


def about_library(arrived: Sequence[str], gone: Sequence[str]) -> str:
    words = []
    if arrived:
        words.append(f"Now in your library: {_list(arrived)}.")
    if gone:
        words.append(f"No longer in your library: {_list(gone)}.")
    return " ".join(words)


def about_better_match(song: str, title: str, album: str | None) -> str:
    found = f"{title} from {album}" if album else title
    return f"A better match replaced your choice for {song}: {found}."


def about_playlist(songs: int, *, created: bool) -> str:
    was = "created" if created else "rebuilt"
    return f"The tour playlist was {was} with {_count(songs, 'song')}."


def _list(titles: Sequence[str], most: int = 5) -> str:
    more = len(titles) - most
    return ", ".join(titles[:most]) + (f" and {more} more" if more > 0 else "")


def _count(number: int, thing: str) -> str:
    return f"{number} {thing}{'' if number == 1 else 's'}"
