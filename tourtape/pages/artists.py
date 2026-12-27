"""The library artists, and their pictures."""

import unicodedata
from hashlib import sha256
from typing import Any
from urllib.parse import urlencode

from starlette.datastructures import ImmutableMultiDict
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import look
from tourtape.pages import SidebarEntry, render, services

SHOW = {"all": "All", "tracked": "Tracked", "untracked": "Not tracked"}

sidebar = SidebarEntry("Artists", "/artists", icon="artists", position=10)


def home(request: Request) -> Response:
    return RedirectResponse("/artists", 303)


def show(request: Request) -> Response:
    library = services(request).library
    if not library.chosen():
        return RedirectResponse("/setup/media-server", 303)
    library.read_if_old()
    return render(request, "artists.html", filters=SHOW, **list_context(request))


def show_list(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    services(request).library.read_if_old()
    context = list_context(request)
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "artists_list.html", **context)


def list_context(request: Request, asked: ImmutableMultiDict | None = None) -> dict[str, Any]:
    """What the list shows. `asked` is what the user is looking for, from the address or a form."""
    asked = request.query_params if asked is None else asked
    search, show = str(asked.get("search", "")), str(asked.get("show", ""))
    if show not in SHOW:
        show = "all"
    library = services(request).library
    # Asked for first: if reading ends right after this, the page asks once more.
    reading = library.reading
    tracking = services(request).tracking
    statuses = tracking.statuses()
    artists = library.artists()
    with services(request).database.read() as conn:
        view = look.chosen(conn)["artists"]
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
            if _simple(search) in _simple(artist.name)
            and (show == "all" or (show == "tracked") == (artist.mbid in statuses))
        ],
        "in_library": len(artists),
        "tracked": sum(artist.mbid in statuses for artist in artists),
        "statuses": statuses,
        "matches": services(request).playlists.in_library(),
        "waiting": any(status.waiting for status in statuses.values()),
        "trouble": tracking.trouble(),
        "key_missing": services(request).setlistfm.key() is None,
    }
    return {
        **shown,
        "version": sha256(repr(shown).encode()).hexdigest()[:16],
        # The page shows and hides songs by itself, so this alone is no reason for a new list.
        "opened": set(asked.getlist("open")),
        "back": f"/artists?{urlencode({'search': search, 'show': show})}",
    }


def _simple(text: str) -> str:
    """Without capitals and accents, so that "bjork" finds Björk."""
    letters = unicodedata.normalize("NFKD", text.casefold())
    return " ".join("".join(c for c in letters if not unicodedata.combining(c)).split())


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
