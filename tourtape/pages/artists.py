"""The library artists, and their pictures."""

from hashlib import sha256
from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.pages import SidebarEntry, render, services

sidebar = SidebarEntry("Artists", "/artists", icon="artists", position=10)


def home(request: Request) -> Response:
    return RedirectResponse("/artists", 303)


def show(request: Request) -> Response:
    library = services(request).library
    if not library.chosen():
        return RedirectResponse("/setup/media-server", 303)
    library.read_if_old()
    return render(request, "artists.html", **list_context(request))


def show_list(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    services(request).library.read_if_old()
    context = list_context(request)
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "artists_list.html", **context)


def list_context(request: Request) -> dict[str, Any]:
    library = services(request).library
    # Asked for first: if reading ends right after this, the page asks once more.
    reading = library.reading
    tracking = services(request).tracking
    statuses = tracking.statuses()
    shown = {
        "reading": reading,
        "problem": library.problem,
        "was_read": library.was_read(),
        "artists": library.artists(),
        "statuses": statuses,
        "waiting": any(status.waiting for status in statuses.values()),
        "trouble": tracking.trouble(),
        "key_missing": services(request).setlistfm.key() is None,
    }
    return {**shown, "version": sha256(repr(shown).encode()).hexdigest()[:16]}


def picture(request: Request) -> Response:
    found = services(request).library.picture(request.path_params["media_id"])
    if not found:
        return Response(status_code=404, headers={"Cache-Control": "no-store"})
    return Response(
        found.content,
        media_type=found.content_type,
        # The address in the page changes with the picture.
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


routes = [
    Route("/", home),
    Route("/artists", show),
    Route("/artists/list", show_list),
    Route("/pictures/artists/{media_id}", picture),
]
