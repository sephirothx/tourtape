"""The missing songs of all tracked artists' latest tours."""

import sqlite3
from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import missing, originals, playlist_choices, song_choices
from tourtape.access import Refused
from tourtape.albums import NotSent, Offer, State
from tourtape.missing import MissingSong
from tourtape.pages import (
    Part,
    SidebarEntry,
    not_found,
    render,
    render_part,
    services,
    takes_form,
    with_version,
)

sidebar = SidebarEntry(
    "To do",
    "/missing",
    icon="missing",
    position=30,
    also=("/better-matches",),
    parts=(Part("Missing", "/missing"), Part("Better matches", "/better-matches")),
)


def show(request: Request) -> Response:
    return render(request, "missing.html", **_list(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _list(request)
    return render_part(request, "missing_part.html", context)


def _list(request: Request) -> dict[str, Any]:
    tracking, playlists = services(request).tracking, services(request).playlists
    with services(request).database.read() as conn:
        songs = missing.songs(conn)
        waiting = missing.waiting(conn)
        better = song_choices.count_better(conn)
        choices = playlist_choices.chosen(conn)
        lidarr = services(request).albums.show(conn, songs)
        questions = _questions(conn, songs) if choices["covers"] == "original" else {}
    # Why it takes long: usually the same for all, so that of the first ones is enough.
    unread = next((artist.mbid for artist in waiting if artist.for_shows), None)
    unmatched = next((artist.mbid for artist in waiting if not artist.for_shows), None)
    statuses = tracking.statuses() if not songs else {}
    shown = {
        "songs": songs,
        "waiting": waiting,
        "better": better,
        "lidarr": lidarr,
        "questions": questions,
        "sending": any(o.state == State.SENDING for o in (lidarr.offers or {}).values()),
        "trouble": tracking.trouble(unread) if unread else None,
        "playlist_trouble": playlists.show(unmatched).trouble if unmatched else None,
        "key_missing": services(request).setlistfm.key() is None,
        "tracked": bool(statuses),
        "other_songs_left_out": choices["other-songs"] == "leave_out",
        "any_tour": any(status.tour for status in statuses.values()),
    }
    return with_version(shown)


def _questions(conn: sqlite3.Connection, songs: list[MissingSong]) -> dict[str, originals.Question]:
    """For which songs the user can choose the original artist, as on the tour page."""
    found = {}
    for song in songs:
        if song.original_artist_mbid or not song.original_artist:
            continue
        if question := originals.question(conn, song.original_artist, song.artist_mbid):
            found[song.id] = question
    return found


def show_count(request: Request) -> Response:
    """The number in the sidebar. Every page asks for it again and again."""
    with services(request).database.read() as conn:
        tally = missing.tally(conn)
    if request.query_params.get("seen") == f"{tally.number}-{tally.waiting}":
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "missing_count.html")


# Asking Lidarr for an album


def confirm_album(request: Request) -> Response:
    """Names the album and says what will happen. Nothing is sent to Lidarr yet."""
    song, offer = _offer(request)
    if not song:
        return not_found(request, "This song isn't missing any more.")
    if not offer or not offer.can_ask:
        return _back_to(song)  # Which says how things stand.
    return render(request, "add_album.html", song=song, offer=offer, problem=None)


@takes_form
def request_album(request: Request, form: FormData) -> Response:
    song, offer = _offer(request)
    if not song:
        return not_found(request, "This song isn't missing any more.")
    problem = None
    if not offer:
        problem = "Tourtape can't ask Lidarr for this album any more, so nothing was sent."
    elif form.get("album") != offer.album_mbid:
        problem = "Lidarr offers another album for this song now, so nothing was sent."
    elif offer.artist_monitored is None and not form.get("new_artist"):
        problem = f"Lidarr doesn't have {offer.artist} any more, so nothing was sent."
    elif offer.state in (State.SENDING, State.SEARCHING):
        return _back_to(song)  # It was pressed twice.
    elif offer.state == State.HAS_SONG:
        problem = f"Lidarr already has this song, on {offer.title}, so nothing was sent."
    else:
        access, session = services(request).access, request.state.session
        try:
            services(request).albums.request(
                song, offer, lambda conn: access.confirm(conn, session)
            )
        except Refused:
            return RedirectResponse("/missing", 303)  # Which leads to the sign-in page.
        except NotSent as error:
            problem = str(error)
            _, offer = _offer(request)  # It can be different now.
    if not problem:
        return _back_to(song)
    if offer and not offer.can_ask:
        offer = None
    return render(request, "add_album.html", 409, song=song, offer=offer, problem=problem)


def _offer(request: Request) -> tuple[MissingSong | None, Offer | None]:
    with services(request).database.read() as conn:
        song = next(
            (song for song in missing.songs(conn) if song.id == request.path_params["id"]), None
        )
        lidarr = services(request).albums.show(conn, [song] if song else [])
    return song, (lidarr.offers or {}).get(song.id) if song else None


def _back_to(song: MissingSong) -> Response:
    return RedirectResponse(f"/missing#{song.id}", 303)


routes = [
    Route("/missing", show),
    Route("/missing/list", show_part),
    Route("/missing/count", show_count),
    Route("/missing/{id}/album", confirm_album),
    Route("/missing/{id}/album", request_album, methods=["POST"]),
]
