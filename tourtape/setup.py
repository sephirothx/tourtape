"""How far first-run setup is. It is in the database, so it goes on after a restart."""

import sqlite3

from tourtape import settings
from tourtape.access import SIGN_IN

REACHED = "setup_reached"
FINISHED = "finished"

# After the welcome page, which is always open.
STEPS = ("media-server", "setlistfm", "lidarr", "sign-in", "artists")


def reached(conn: sqlite3.Connection) -> str | None:
    """The last step that is open, or None once setup is finished."""
    if not settings.get(conn, "media_server"):
        return "media-server"
    step = settings.get(conn, REACHED, "setlistfm")
    if step == FINISHED:
        return None
    if step == "artists" and not settings.get(conn, SIGN_IN):
        return "sign-in"  # A reset on the server took the method away.
    return step


def is_open(conn: sqlite3.Connection, step: str) -> bool:
    last = reached(conn)
    return last is not None and STEPS.index(step) <= STEPS.index(last)


def go_on(conn: sqlite3.Connection, step: str) -> str:
    """Opens the step after this one and returns it."""
    following = STEPS[STEPS.index(step) + 1]
    if reached(conn) and not is_open(conn, following):
        settings.put(conn, REACHED, following)
    return following


def finish(conn: sqlite3.Connection) -> None:
    settings.put(conn, REACHED, FINISHED)
