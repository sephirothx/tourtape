"""What the running check did for each artist, in words for the user.

What changed is written down in the same transaction as the change, or as soon as the media
server has carried it out. So Activity knows about it even after a restart.
"""

import logging
import sqlite3
from collections.abc import Sequence

from tourtape.redaction import redact
from tourtape.tours import Tour

log = logging.getLogger(__name__)


def running(conn: sqlite3.Connection) -> int | None:
    """The check that runs now."""
    row = conn.execute("SELECT id FROM checks WHERE ended_at IS NULL").fetchone()
    return row and row["id"]


def tell(conn: sqlite3.Connection, mbid: str, change: str) -> None:
    """Adds a change to the result of a tracked artist, if a check is running."""
    if change:
        conn.execute(
            "INSERT INTO check_results (check_id, artist_mbid, artist_name, changes)"
            " SELECT ?1, mbid, name, ?2 FROM tracked_artists WHERE mbid = ?3 AND ?1 IS NOT NULL"
            " ON CONFLICT DO UPDATE SET changes = trim(changes || ' ' || excluded.changes)",
            [running(conn), redact(change), mbid],
        )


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
