"""An artist's page: the switch that tracks them, and their latest tour."""

from hashlib import sha256
from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import look
from tourtape.library import Artist
from tourtape.pages import not_found, render, services, takes_form
from tourtape.pages.artists import list_context, looking_for


def show(request: Request) -> Response:
    context = _tour(request)
    return render(request, "tour.html", **context) if context else _unknown(request)


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _tour(request)
    if not context:
        return _unknown(request)
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "tour_part.html", **context)


@takes_form
def set_tracking(request: Request, form: FormData) -> Response:
    mbid = request.path_params["mbid"]
    tracking = services(request).tracking
    if form.get("tracked") == "no":
        tracking.untrack(mbid)
    elif artist := _library_artist(request, mbid):
        tracking.track(mbid, artist.name)
    else:
        return _unknown(request)
    if "hx-request" in request.headers:  # The switch on the artists page.
        context = list_context(request, form, in_setup="in_setup" in form)
        return render(request, "artists_list.html", **context)
    return RedirectResponse("/setup/artists" if "in_setup" in form else _address(request), 303)


def rebuild(request: Request) -> Response:
    """Only asks for it. This never waits for the media server, so the session can't end
    meanwhile."""
    mbid = request.path_params["mbid"]
    playlists = services(request).playlists
    with services(request).database.write() as conn:
        playlists.ask(conn, mbid)
    playlists.go_on(mbid)
    return RedirectResponse(_address(request), 303)


def _address(request: Request) -> str:
    return f"/artists/{request.path_params['mbid']}{looking_for(request.query_params)}"


def _tour(request: Request) -> dict[str, Any] | None:
    mbid = request.path_params["mbid"]
    tracking = services(request).tracking
    # Asked for first: if reading ends right after this, the page asks once more.
    trouble = tracking.trouble(mbid)
    status = tracking.status(mbid)
    artist = _library_artist(request, mbid)
    if not artist and not status.tracked:
        return None
    with services(request).database.read() as conn:
        view = look.chosen(conn)["tour"]
    shown = {
        "view": view,
        # A tracked artist can have left the library.
        "artist": artist or Artist(mbid, mbid, status.name, None),
        "in_library": artist is not None,
        "status": status,
        "trouble": trouble if status.waiting else None,
        "playlist": services(request).playlists.show(mbid),
        "key_missing": services(request).setlistfm.key() is None,
        "looking_for": looking_for(request.query_params),
    }
    return {**shown, "version": sha256(repr(shown).encode()).hexdigest()[:16]}


def _library_artist(request: Request, mbid: str) -> Artist | None:
    artists = services(request).library.artists()
    return next((artist for artist in artists if artist.mbid == mbid), None)


def _unknown(request: Request) -> Response:
    return not_found(request, "Tourtape doesn't know this artist.")


routes = [
    Route("/artists/{mbid}", show),
    Route("/artists/{mbid}/tour", show_part),
    Route("/artists/{mbid}/rebuild", rebuild, methods=["POST"]),
    Route("/artists/{mbid}/tracking", set_tracking, methods=["POST"]),
]
