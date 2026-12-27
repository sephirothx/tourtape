"""The library artists, and their pictures."""

from hashlib import sha256
from typing import Any
from urllib.parse import urlencode

from starlette.datastructures import ImmutableMultiDict
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tourtape import look
from tourtape.pages import SidebarEntry, in_setup, render, services
from tourtape.spelling import simple

SHOW = {"all": "All", "tracked": "Tracked", "untracked": "Not tracked"}

sidebar = SidebarEntry("Artists", "/artists", icon="artists", position=10)


def show(request: Request) -> Response:
    services(request).library.read_if_old()
    return render(request, "artists.html", **list_context(request))


def show_list(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    services(request).library.read_if_old()
    context = list_context(request, in_setup=in_setup(request))
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "artists_list.html", **context)


def list_context(
    request: Request, asked: ImmutableMultiDict | None = None, *, in_setup: bool = False
) -> dict[str, Any]:
    """What the list shows. `asked` is what the user is looking for, from the address or a form.
    The last step of setup shows the list in its own way."""
    asked = request.query_params if asked is None else asked
    search, show = _looking_for(asked)
    library = services(request).library
    # Asked for first: if reading ends right after this, the page asks once more.
    reading = library.reading
    tracking = services(request).tracking
    statuses = tracking.statuses()
    artists = library.artists()
    with services(request).database.read() as conn:
        view = "rows" if in_setup else look.chosen(conn)["artists"]
    shown = {
        "reading": reading,
        "problem": library.problem,
        "was_read": library.was_read(),
        "view": view,
        "search": search,
        "show": show,
        "artists": [
            artist
            for artist in artists
            if simple(search) in simple(artist.name)
            and (show == "all" or (show == "tracked") == (artist.mbid in statuses))
        ],
        "in_library": len(artists),
        "tracked": sum(artist.mbid in statuses for artist in artists),
        "statuses": statuses,
        "matches": services(request).playlists.in_library(),
        "waiting": any(status.waiting for status in statuses.values()),
        "trouble": tracking.trouble(),
        "key_missing": services(request).setlistfm.key() is None,
        "key_untested": services(request).setlistfm.new_key() is not None,
        "looking_for": looking_for(asked),
    }
    return {
        **shown,
        "version": sha256(repr(shown).encode()).hexdigest()[:16],
        # The page shows and hides songs by itself, so this alone is no reason for a new list.
        "opened": set(asked.getlist("open")),
        "page": "/setup/artists" if in_setup else "/artists",
        "in_setup": in_setup,
        "filters": SHOW,
    }


def _looking_for(asked: ImmutableMultiDict) -> tuple[str, str]:
    show = str(asked.get("show", ""))
    return str(asked.get("search", "")), show if show in SHOW else "all"


def looking_for(asked: ImmutableMultiDict) -> str:
    """The search and filter, to put after an address. Empty if there are none. Links to an
    artist's page have it, so that the way back leads to the same list."""
    search, show = _looking_for(asked)
    return f"?{urlencode({'search': search, 'show': show})}" if search or show != "all" else ""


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
    Route("/artists", show),
    Route("/artists/list", show_list),
    Route("/pictures/artists/{media_id}", picture),
]
