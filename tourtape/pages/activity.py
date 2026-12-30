"""What each check did, the album requests, what else happened, and starting a check."""

import sqlite3
from collections.abc import Iterable
from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import entries, song_choices
from tourtape.entries import Entry
from tourtape.pages import SidebarEntry, render, render_part, services, with_version

ACTIVITY = "/activity"

sidebar = SidebarEntry("Activity", ACTIVITY, icon="activity", position=40)

# What can be shown alone, by its name in the address.
SHOW = {
    "all": "All",
    "checks": "Checks",
    "playlists": "Playlists",
    "changes": "Your changes",
    "albums": "Albums",
}


def show(request: Request) -> Response:
    return render(request, "activity.html", **_activity(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _activity(request)
    return render_part(request, "activity_part.html", context)


def check_now(request: Request) -> Response:
    services(request).checks.start()
    return RedirectResponse(ACTIVITY, 303)


def _activity(request: Request) -> dict[str, Any]:
    checks = services(request).checks
    key_missing = services(request).setlistfm.key() is None
    trouble = services(request).tracking.trouble()
    with services(request).database.read() as conn:
        requests = services(request).albums.requests(conn)
        others = entries.newest_first(conn)
        with_page = _with_page(conn, others)
    done = checks.newest_first()
    everything = [
        *(("checks", check.started_at, check) for check in done),
        *(("albums", asked.asked_at, asked) for asked in requests),
        *(("changes" if e.by_user else "playlists", e.at, e) for e in others),
    ]
    show = request.query_params.get("show")
    show = show if show in SHOW else "all"
    shown = {
        "running": next((check for check in done if check.running), None),
        "entries": sorted(
            (entry for entry in everything if show in ("all", entry[0])),
            key=lambda entry: entry[1],
            reverse=True,
        ),
        "with_page": with_page,
        "filters": SHOW if everything else {},
        "show": show,
        "tracked": len(services(request).tracking.statuses()),
        "key_missing": key_missing,
        "key_needed": key_missing or (trouble is not None and trouble.key_needed),
        "next_at": checks.next_at(),
        "zone": checks.time_zone,
    }
    return with_version(shown)


def _with_page(conn: sqlite3.Connection, shown: Iterable[Entry]) -> list[int]:
    """The entries about a song that still has a page."""
    about_songs = [entry for entry in shown if entry.song]
    known = {mbid: song_choices.known(conn, mbid) for mbid in {e.artist_mbid for e in about_songs}}
    return [entry.id for entry in about_songs if entry.song in known[entry.artist_mbid]]


routes = [
    Route(ACTIVITY, show),
    Route(f"{ACTIVITY}/part", show_part),
    Route(f"{ACTIVITY}/check", check_now, methods=["POST"]),
]
