"""An artist's page: the switch that tracks them, and their latest tour."""

import sqlite3
from typing import Any
from urllib.parse import quote

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import entries, look, missing, originals, tour_statistics
from tourtape.library import Artist
from tourtape.pages import not_found, render, render_part, services, takes_form, with_version
from tourtape.pages.artists import list_context, looking_for
from tourtape.playlists import Shown
from tourtape.tours import Tour
from tourtape.tracking import name_of


def show(request: Request) -> Response:
    context = _tour(request)
    return render(request, "tour.html", **context) if context else _unknown(request)


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _tour(request)
    if not context:
        return _unknown(request)
    return render_part(request, "tour_part.html", context)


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
        services(request).library.ask(conn)
        playlists.ask(conn, mbid)
    playlists.go_on(mbid)
    return RedirectResponse(_address(request), 303)


@takes_form
def choose_original(request: Request, form: FormData) -> Response:
    """Who the original artist with this name is, on every tour."""
    library, playlists = services(request).library, services(request).playlists
    name, artist = str(form.get("name", "")), str(form.get("artist", ""))
    with services(request).database.write() as conn:
        # "None of these" changes no match while nobody was used.
        changes_matches = artist != originals.NONE or originals.is_used(conn, name)
        changed = originals.choose(conn, name, artist)
        if changed:
            # It counts for the name on every tour, so this is about the artist whose page it is.
            mbid = request.path_params["mbid"]
            title = name_of(conn, mbid)
            message = originals.in_words(conn, name, artist)
            now = services(request).clock.now()
            entries.by_user(conn, now, message, mbid if title else None, title)
        if changed and changes_matches:
            library.ask(conn)
            for mbid in originals.played_by(conn, name):
                playlists.ask(conn, mbid)
    if changed and changes_matches:
        playlists.go_on()
    # Back to the same song, as the page can be long.
    page, at = _address(request), str(form.get("at", ""))
    if request.query_params.get("from") == "missing":
        page, at = "/missing", at.removesuffix("-original")  # The question itself is folded away.
    return RedirectResponse(f"{page}#{quote(at, safe='')}", 303)


def _address(request: Request) -> str:
    return f"/artists/{request.path_params['mbid']}{_asked(request, fixing=_fixing(request))}"


def _fixing(request: Request) -> bool:
    """Whether each song has a link to change its match."""
    return "fix" in request.query_params


def _asked(request: Request, *, fixing: bool) -> str:
    """What the address of this page has at the end."""
    query = looking_for(request.query_params)
    return query + ("&fix=1" if query else "?fix=1") if fixing else query


def _tour(request: Request) -> dict[str, Any] | None:
    mbid = request.path_params["mbid"]
    tracking = services(request).tracking
    # Asked for first: if reading ends right after this, the page asks once more.
    trouble = tracking.trouble(mbid)
    status = tracking.status(mbid)
    artist = _library_artist(request, mbid)
    if not artist and not status.tracked:
        return None
    playlist = services(request).playlists.show(mbid)
    with services(request).database.read() as conn:
        view = look.chosen(conn)["tour"]
        statistics = (
            _statistics(request, conn, status.tour, mbid, playlist) if status.tour else None
        )
    shown = {
        "view": view,
        # A tracked artist can have left the library.
        "artist": artist or Artist(mbid, mbid, status.name, None),
        "in_library": artist is not None,
        "status": status,
        "trouble": trouble if status.waiting else None,
        "playlist": playlist,
        "statistics": statistics,
        "key_missing": services(request).setlistfm.key() is None,
        "looking_for": looking_for(request.query_params),
        "fixing": _fixing(request),
        "asked": _asked(request, fixing=_fixing(request)),
        "fix_or_stop": _asked(request, fixing=not _fixing(request)),
    }
    return with_version(shown)


def _statistics(
    request: Request, conn: sqlite3.Connection, tour: Tour, mbid: str, playlist: Shown
) -> tour_statistics.Statistics:
    songs = [song for song in missing.songs(conn) if song.artist_mbid == mbid]
    found = services(request).albums.show(conn, songs).offers or {} if songs else {}
    offers = {song.song: found[song.id] for song in songs if song.id in found}
    albums = tour_statistics.saved(conn, mbid)
    statistics = tour_statistics.of(tour, mbid, albums, offers)
    if playlist.in_library or albums:
        return statistics
    return tour_statistics.without_albums(statistics)  # Nobody has looked into the library yet.


def _library_artist(request: Request, mbid: str) -> Artist | None:
    artists = services(request).library.artists()
    return next((artist for artist in artists if artist.mbid == mbid), None)


def _unknown(request: Request) -> Response:
    return not_found(request, "Tourtape doesn't know this artist.")


routes = [
    Route("/artists/{mbid}", show),
    Route("/artists/{mbid}/tour", show_part),
    Route("/artists/{mbid}/rebuild", rebuild, methods=["POST"]),
    Route("/artists/{mbid}/original-artist", choose_original, methods=["POST"]),
    Route("/artists/{mbid}/tracking", set_tracking, methods=["POST"]),
]
