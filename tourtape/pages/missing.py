"""The missing songs of all tracked artists' latest tours."""

import sqlite3
from collections.abc import Collection
from dataclasses import dataclass, replace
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
    render,
    render_part,
    services,
    takes_form,
    with_version,
)
from tourtape.security import lead_to

sidebar = SidebarEntry(
    "To do",
    "/missing",
    icon="missing",
    position=30,
    also=("/better-matches",),
    parts=(Part("Missing", "/missing"), Part("Better matches", "/better-matches")),
)


MOST_UNKNOWN = 3  # Artists with a card of their own before their songs were looked for.


@dataclass(frozen=True)
class Card:
    """What is missing of an artist's tour."""

    artist: Artist
    tour_label: str
    songs: list[MissingSong]
    without_album: list[MissingSong]  # Those for which none was found.
    together: Together


@dataclass(frozen=True)
class Together:
    """What one button can do for several songs."""

    albums: int  # So many can be added.
    songs: list[MissingSong]  # Those to ignore. Not one that Lidarr gets or has already.

    @property
    def named(self) -> str:
        """The songs in a form or an address, such as "artist:song.song,artist:song"."""
        theirs: dict[str, list[str]] = {}
        for song in self.songs:
            theirs.setdefault(song.artist_mbid, []).append(_short(song.key))
        return ",".join(f"{mbid}:{'.'.join(keys)}" for mbid, keys in theirs.items())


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
    trouble = tracking.trouble(unread) if unread else None
    playlist_trouble = playlists.show(unmatched).trouble if unmatched else None
    unknown = [artist for artist in waiting if artist.is_unknown]
    shown = {
        "songs": songs,
        "cards": _cards(request, songs, lidarr, questions),
        "together": _together(songs, lidarr),
        "all_ignored": ignored,
        "waiting": waiting,
        # Not while there is trouble: the page says so then.
        "checking": {
            artist.mbid
            for artist in waiting
            if not (trouble if artist.for_shows else playlist_trouble)
        },
        # Those without a card. During the setup there can be many.
        "unknown": [] if len(unknown) > MOST_UNKNOWN else _pictured(request, unknown),
        "many_unknown": len(unknown) if len(unknown) > MOST_UNKNOWN else 0,
        "better": better,
        "lidarr": lidarr,
        "questions": questions,
        "sending": any(o.state == State.SENDING for o in (lidarr.offers or {}).values()),
        "trouble": trouble,
        "playlist_trouble": playlist_trouble,
        "key_missing": services(request).setlistfm.key() is None,
        "tracked": bool(statuses),
        "other_songs_left_out": choices["other-songs"] == "leave_out",
        "any_tour": any(status.tour for status in statuses.values()),
    }
    return with_version(shown)


def _pictured(request: Request, artists: list[missing.Waiting]) -> list[Artist]:
    in_library = {artist.mbid: artist for artist in services(request).library.artists()}
    return [
        in_library.get(one.mbid) or Artist(one.mbid, one.mbid, one.name, None) for one in artists
    ]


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
            together=_together(missed, lidarr),
        )
        for mbid, missed in theirs.items()
    ]


def _together(songs: list[MissingSong], lidarr: Shown) -> Together:
    offers = lidarr.offers or {}
    open_ = [song for song in songs if song.id not in offers or offers[song.id].can_ask]
    return Together(
        albums=len({offers[song.id].album_mbid for song in open_ if song.id in offers}),
        songs=open_,
    )


def _short(key: str) -> str:
    return key[:8]  # There can be hundreds in an address.


def _named(text: str) -> dict[str, set[str]]:
    """The keys of the songs by their artist, from what `Together.named` gives."""
    parts = [part.partition(":") for part in text.split(",")]
    return {mbid: {_short(key) for key in keys.split(".")} for mbid, _, keys in parts if mbid}


def _just_ignored(request: Request) -> dict[str, Any] | None:
    """The songs that the user ignored a moment ago on this page, to take that back."""
    named = request.query_params.get("ignored", "")
    with services(request).database.read() as conn:
        songs = [
            choice.song
            for mbid, keys in _named(named).items()
            for choice in song_choices.of(conn, mbid).values()
            if choice.ignored and _short(choice.song.key) in keys
        ]
    return {"named": named, "songs": songs} if songs else None


@takes_form
def ignore(request: Request, form: FormData) -> Response:
    """Ignores missing songs, or takes that back. No playlist has them either way, so none has to
    be rebuilt."""
    named, back = _named(str(form.get("songs", ""))), form.get("answer") == "undo"
    access, session = services(request).access, request.state.session
    done = []
    try:
        with services(request).database.write() as conn:
            access.confirm(conn, session)
            if back:
                choices = [c for mbid in named for c in song_choices.of(conn, mbid).values()]
                found = [(c.artist_mbid, c.artist, c.song) for c in choices if c.ignored]
            else:
                found = [(s.artist_mbid, s.artist, s.song) for s in missing.songs(conn)]
            now = services(request).clock.now()
            for mbid, artist, song in found:
                if _short(song.key) not in named.get(mbid, ()):
                    continue
                if back:
                    song_choices.stop_ignoring(conn, mbid, song)
                    message = "You let Tourtape decide again."
                else:
                    song_choices.ignore(conn, mbid, artist, song)
                    message = "You ignored this song."
                entries.by_user(conn, now, message, mbid, artist, song)
                done.append(mbid)
    except Refused:
        return lead_to(request, "/sign-in")
    artists = list(dict.fromkeys(done))
    if artists:
        services(request).checks.go_on()  # A song that came back can need an album.
    # Back to the same artist, as the page can be long.
    place = f"#artist-{quote(artists[0], safe='')}" if len(artists) == 1 else ""
    query = "" if back else f"?{urlencode({'ignored': form.get('songs', '')})}"
    return RedirectResponse(f"/missing{query}{place}", 303)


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


@dataclass(frozen=True)
class ToAdd:
    """An album that the user can have Lidarr get."""

    offer: Offer
    songs: list[MissingSong]  # Those that it has.


@dataclass(frozen=True)
class Choice:
    """The albums to choose from."""

    albums: list[ToAdd]
    ticked: set[str]  # Their MusicBrainz IDs.
    offers: dict[str, Offer]  # All by their MusicBrainz ID, also those that can't be asked for.
    query: str  # Leads to the same choice.
    song: MissingSong | None  # The one it was opened from.
    everything: frozenset[str] = frozenset()  # New artists by whom Lidarr should get all albums.


def choose_albums(request: Request) -> Response:
    """Names the albums and says what will happen. Nothing is sent to Lidarr yet."""
    choice = _choice(request)
    if not choice or not choice.albums:
        return lead_to(request, "/missing")  # The page with the button was an old one.
    return _show_choice(request, choice)


def _choice(request: Request) -> Choice | None:
    """Of one artist's tour, also if it was opened from a song. Otherwise of all tours. None if
    that song needs no album any more."""
    song_id, mbid = request.query_params.get("song"), request.query_params.get("artist")
    with services(request).database.read() as conn:
        songs = missing.songs(conn)
        offers = services(request).albums.show(conn, songs).offers or {}
    first = chosen_from = None
    if song_id:
        chosen_from = next((song for song in songs if song.id == song_id), None)
        first = chosen_from and offers.get(chosen_from.id)
        if not chosen_from or not first or not first.can_ask:
            return None
        mbid = chosen_from.artist_mbid
        songs.sort(key=lambda s: offers.get(s.id) != first)  # Its album comes first.
    albums: dict[str, ToAdd] = {}
    for song in songs:
        offer = offers.get(song.id)
        if offer and offer.can_ask and mbid in (None, song.artist_mbid):
            albums.setdefault(offer.album_mbid, ToAdd(offer, [])).songs.append(song)
    return Choice(
        albums=list(albums.values()),
        ticked={first.album_mbid} if first else set(albums),
        # Lidarr can have only some songs of an album. It can be asked for because of the others.
        offers={offer.album_mbid: offer for offer in offers.values()}
        | {mbid: to_add.offer for mbid, to_add in albums.items()},
        query=urlencode({"artist": mbid} if mbid else {}),
        song=chosen_from,
    )


def _show_choice(request: Request, choice: Choice, problem: str | None = None) -> Response:
    is_part = "hx-request" in request.headers  # For the pop-up.
    return render(
        request,
        "add_albums_part.html" if is_part else "add_albums.html",
        409 if problem else 200,
        choice=choice,
        problem=problem,
        is_part=is_part,
    )


@takes_form
def add_albums(request: Request, form: FormData) -> Response:
    choice = _choice(request)
    if not choice:
        return lead_to(request, "/missing")
    ticked = [str(mbid) for mbid in form.getlist("album")]
    there = {to_add.offer.album_mbid: to_add for to_add in choice.albums}
    wanted = [there[mbid] for mbid in dict.fromkeys(ticked) if mbid in there]
    everything = frozenset(str(mbid) for mbid in form.getlist("everything"))
    problem = _why_not(choice, ticked, form.getlist("new_artist"), everything)
    if not problem and wanted:
        access, session = services(request).access, request.state.session
        try:
            services(request).albums.request(
                [(to_add.songs[0], to_add.offer) for to_add in wanted],
                lambda conn: access.confirm(conn, session),
                everything,
            )
        except Refused:
            return lead_to(request, "/missing")  # Which leads to the sign-in page.
        except NotSent as error:
            problem = str(error)
            choice = _choice(request) or choice  # It can be different now.
    if problem:
        return _show_choice(
            request, replace(choice, ticked=set(ticked), everything=everything), problem
        )
    if "hx-request" in request.headers:
        return Response(status_code=204)  # The pop-up closes, and the list is asked for again.
    place = f"#{wanted[0].songs[0].id}" if len(wanted) == 1 else ""
    return RedirectResponse(f"/missing{place}", 303)


def _why_not(
    choice: Choice, ticked: list[str], told_new: list[Any], everything: Collection[str]
) -> str | None:
    """Why these albums can't be asked for, in words. The user confirmed what they saw, so if
    anything about that is different now, nothing is sent."""
    if not ticked:
        return "Tick at least one album."
    for mbid in ticked:
        offer = choice.offers.get(mbid)
        if not choice.offers:
            return "Tourtape can't ask Lidarr for albums any more, so nothing was sent."
        if not offer:
            return "Lidarr offers another album for a song now, so nothing was sent."
        if offer.state == State.HAS_SONG:
            return f"Lidarr already has this song, on {offer.title}, so nothing was sent."
        # The other states need no words: it was pressed twice.
        if offer.can_ask and offer.artist_monitored is None and offer.artist_mbid not in told_new:
            return f"Lidarr doesn't have {offer.artist} any more, so nothing was sent."
    artists = {choice.offers[mbid].artist_mbid for mbid in ticked}
    for to_add in choice.albums:  # A script takes care of this in the pop-up.
        if to_add.offer.artist_mbid in set(everything) - artists:
            return f"To get everything by {to_add.offer.artist}, tick an album by them too."
    return None


routes = [
    Route("/missing", show),
    Route("/missing/list", show_part),
    Route("/missing/count", show_count),
    Route("/missing/ignore", ignore, methods=["POST"]),
    Route("/missing/add", choose_albums),
    Route("/missing/add", add_albums, methods=["POST"]),
]
