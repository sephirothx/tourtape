"""The missing songs of all tracked artists' latest tours."""

from hashlib import sha256
from typing import Any

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tourtape import missing
from tourtape.pages import SidebarEntry, render, services

sidebar = SidebarEntry("Missing", "/missing", icon="missing", position=30)


def show(request: Request) -> Response:
    return render(request, "missing.html", **_list(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _list(request)
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "missing_part.html", **context)


def _list(request: Request) -> dict[str, Any]:
    tracking, playlists = services(request).tracking, services(request).playlists
    with services(request).database.read() as conn:
        songs = missing.songs(conn)
        waiting = missing.waiting(conn)
    # Why it takes long: usually the same for all, so that of the first ones is enough.
    unread = next((artist.mbid for artist in waiting if artist.for_shows), None)
    unmatched = next((artist.mbid for artist in waiting if not artist.for_shows), None)
    statuses = tracking.statuses() if not songs else {}
    shown = {
        "songs": songs,
        "waiting": waiting,
        "trouble": tracking.trouble(unread) if unread else None,
        "playlist_trouble": playlists.show(unmatched).trouble if unmatched else None,
        "key_missing": services(request).setlistfm.key() is None,
        "tracked": bool(statuses),
        "any_tour": any(status.tour for status in statuses.values()),
    }
    return {**shown, "version": sha256(repr(shown).encode()).hexdigest()[:16]}


def show_count(request: Request) -> Response:
    """The number in the sidebar. Every page asks for it again and again."""
    with services(request).database.read() as conn:
        tally = missing.tally(conn)
    if request.query_params.get("seen") == f"{tally.songs}-{tally.waiting}":
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "missing_count.html")


routes = [
    Route("/missing", show),
    Route("/missing/list", show_part),
    Route("/missing/count", show_count),
]
