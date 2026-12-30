"""The missing songs of all tracked artists' latest tours."""

import sqlite3
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlencode

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import entries, missing, originals, playlist_choices, song_choices
from tourtape.access import Refused
from tourtape.albums import NotSent, Offer, Shown, State
from tourtape.library import Artist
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


@dataclass(frozen=True)
class Card:
    """What is missing of an artist's tour."""

    artist: Artist
    tour_label: str
    songs: list[MissingSong]
    without_album: list[MissingSong]  # Those for which none was found.


def show(request: Request) -> Response:
    return render(request, "missing.html", ignored=_just_ignored(request), **_list(request))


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
        ignored = song_choices.count_ignored(conn)
    # Why it takes long: usually the same for all, so that of the first ones is enough.
    unread = next((artist.mbid for artist in waiting if artist.for_shows), None)
    unmatched = next((artist.mbid for artist in waiting if not artist.for_shows), None)
    statuses = tracking.statuses() if not songs else {}
    shown = {
        "songs": songs,
        "cards": _cards(request, songs, lidarr, questions),
        "all_ignored": ignored,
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


def _cards(
    request: Request,
    songs: list[MissingSong],
    lidarr: Shown,
    questions: dict[str, originals.Question],
) -> list[Card]:
    """The artists in the order of their most-played song, each with the most-played first."""
    in_library = {artist.mbid: artist for artist in services(request).library.artists()}
    # An album may still turn up after the user answered, or once MusicBrainz does.
    unsure = {id for id, question in questions.items() if not question.choice}
    nowhere = set(lidarr.reasons or ()) - lidarr.unanswered - unsure
    theirs: dict[str, list[MissingSong]] = {}
    for song in songs:
        theirs.setdefault(song.artist_mbid, []).append(song)
    return [
        Card(
            artist=in_library.get(mbid) or Artist(mbid, mbid, missed[0].artist, None),
            tour_label=missed[0].tour_label,
            songs=missed,
            without_album=[song for song in missed if song.id in nowhere],
        )
        for mbid, missed in theirs.items()
    ]


def _just_ignored(request: Request) -> dict[str, Any] | None:
    """The songs that the user ignored a moment ago on this page, to take that back."""
    mbid = request.query_params.get("artist", "")
    keys = request.query_params.get("ignored", "").split(",")
    with services(request).database.read() as conn:
        songs = [c.song for c in song_choices.of(conn, mbid).values() if c.ignored]
    songs = [song for song in songs if song.key in keys]
    return {"artist": mbid, "songs": songs} if songs else None


@takes_form
def ignore(request: Request, form: FormData) -> Response:
    """Ignores missing songs of one artist, or takes that back."""
    mbid, back = str(form.get("artist", "")), form.get("answer") == "undo"
    keys = str(form.get("songs", "")).split(",")
    access, session = services(request).access, request.state.session
    playlists = services(request).playlists
    try:
        with services(request).database.write() as conn:
            access.confirm(conn, session)
            if back:
                choices = song_choices.of(conn, mbid).values()
                found = {c.song: c.artist for c in choices if c.ignored}
            else:
                found = {s.song: s.artist for s in missing.songs(conn) if s.artist_mbid == mbid}
            found = {song: artist for song, artist in found.items() if song.key in keys}
            now = services(request).clock.now()
            for song, artist in found.items():
                if back:
                    song_choices.let_tourtape_decide(conn, mbid, song)
                    message = "You let Tourtape decide again."
                else:
                    song_choices.ignore(conn, mbid, artist, song)
                    message = "You ignored this song."
                entries.by_user(conn, now, message, mbid, artist, song)
            if found:
                playlists.ask(conn, mbid)
    except Refused:
        return RedirectResponse("/sign-in", 303)
    if not found:
        return RedirectResponse("/missing", 303)
    playlists.go_on(mbid)
    # Back to the same artist, as the page can be long.
    place = f"#artist-{quote(mbid, safe='')}"
    if back:
        return RedirectResponse(f"/missing{place}", 303)
    ignored = urlencode({"artist": mbid, "ignored": ",".join(song.key for song in found)})
    return RedirectResponse(f"/missing?{ignored}{place}", 303)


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
        return RedirectResponse("/missing", 303)  # The page with the button was an old one.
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
    Route("/missing/ignore", ignore, methods=["POST"]),
    Route("/missing/{id}/album", confirm_album),
    Route("/missing/{id}/album", request_album, methods=["POST"]),
]
