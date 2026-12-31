"""One song of an artist on tour: which track Tourtape uses for it, and choosing another one."""

from typing import Any
from urllib.parse import quote

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import entries, missing, originals, song_choices
from tourtape.access import Refused
from tourtape.library import Chosen
from tourtape.media_server import MediaServerError, SignInNeeded, Track
from tourtape.pages import not_found, render, services, takes_form
from tourtape.security import lead_to
from tourtape.song_choices import Choice
from tourtape.spelling import simple
from tourtape.tours import SongId

MOST_FOUND = 50
# Where the user came from and goes back to, besides the artist's page.
PLACES = {
    "missing": ("/missing", "Missing"),
    "better": ("/better-matches", "Better matches"),
    "choices": ("/settings/your-choices", "Your choices"),
    "activity": ("/activity", "Activity"),
}


def show(request: Request, problem: str | None = None) -> Response:
    """Waits for the media server, to show the tracks as they are now."""
    mbid = request.path_params["mbid"]
    with services(request).database.read() as conn:
        found = song_choices.find_song(conn, mbid, request.path_params["key"])
        choice = found and song_choices.of(conn, mbid).get(found[1])
    if not found:
        return _unknown(request)
    artist, song = found
    playlist = services(request).playlists.show(mbid)
    search = request.query_params.get("search", "").strip()
    shown: dict[str, Any] = {"tracks": [], "found": None, "total": 0, "everything": False}
    sign_in_needed = False
    try:
        shown |= services(request).library.ask_now(
            lambda chosen: _tracks(request, chosen, song, search)
        )
    except MediaServerError as error:
        problem = problem or str(error)
        sign_in_needed = isinstance(error, SignInNeeded)
    back, back_label = _back(request, song, artist)
    return render(
        request,
        "song.html",
        409 if problem and request.method == "POST" else 200,
        artist=artist,
        mbid=mbid,
        song=song,
        choice=choice,
        recording=playlist.recordings.get(song),
        looked_for=song in playlist.in_library,
        search=search,
        most_found=MOST_FOUND,
        problem=problem,
        sign_in_needed=sign_in_needed,
        came_from=_came_from(request),
        back=back,
        back_label=back_label,
        **shown,
    )


def _tracks(request: Request, chosen: Chosen, song: SongId, search: str) -> dict[str, Any]:
    library = services(request).library
    artists = [request.path_params["mbid"]]
    if song.original_artist_mbid:
        artists.append(song.original_artist_mbid)
    elif song.original_artist:
        with services(request).database.read() as conn:
            artists.append(originals.look_up(conn, song.original_artist).artist)
    # Each track once, those of the artist on tour first.
    theirs = {
        track.id: track
        for artist in dict.fromkeys(filter(None, artists))
        for track in library.tracks(chosen, artist)
    }
    if search:
        # Theirs too, because Tourtape knows more ways to write a title than the media server.
        found = {id: t for id, t in theirs.items() if simple(search) in simple(t.title)}
        for track in library.search_tracks(chosen, search, MOST_FOUND):
            found.setdefault(track.id, track)
        return {"found": list(found.values())[:MOST_FOUND], "total": len(theirs)}
    everything = "all" in request.query_params
    tracks = song_choices.likely(song.title, theirs.values())
    if everything:
        tracks = sorted(theirs.values(), key=lambda track: (simple(track.title), track.album or ""))
    return {"tracks": tracks, "total": len(theirs), "everything": everything}


@takes_form
def decide(request: Request, form: FormData) -> Response:
    """Uses a track for the song, ignores the song, or forgets what was chosen for it."""
    mbid = request.path_params["mbid"]
    with services(request).database.read() as conn:
        found = song_choices.find_song(conn, mbid, request.path_params["key"])
    if not found:
        return _unknown(request)
    artist, song = found
    library, playlists = services(request).library, services(request).playlists
    access, session = services(request).access, request.state.session
    answer, track, needs_rebuild = form.get("answer"), None, True
    if answer == "track":
        try:
            track = _track(request, str(form.get("track", "")))
        except MediaServerError as error:
            return show(request, str(error))
        if not track:
            return show(request, "This track isn't in your library any more. Choose another one.")
    elif answer not in ("ignore", "reset"):
        return RedirectResponse(request.url.path, 303)
    try:
        with services(request).database.write() as conn:
            access.confirm(conn, session)
            before = song_choices.of(conn, mbid).get(song)
            if message := _in_words(before, answer, track):
                now = services(request).clock.now()
                entries.by_user(conn, now, message, mbid, artist, song)
            if track:
                key = library.key_of(track.artist_id)
                song_choices.choose(conn, mbid, artist, song, track, key)
            elif answer == "ignore":
                # No playlist has a missing song, so ignoring it changes none.
                needs_rebuild = not missing.is_missing(conn, mbid, song)
                song_choices.ignore(conn, mbid, artist, song)
            else:
                song_choices.let_tourtape_decide(conn, mbid, song)
            if needs_rebuild:
                playlists.ask(conn, mbid)
    except Refused:
        return lead_to(request, "/sign-in")
    if needs_rebuild:
        playlists.go_on(mbid)
    return RedirectResponse(_back(request, song, artist)[0], 303)


def _in_words(before: Choice | None, answer: object, track: Track | None) -> str:
    """What the user did, or '' if it stays as it was."""
    if track:
        if before and before.picked and before.picked.id == track.id:
            return ""
        return f"You chose the track {song_choices.named(track.title, track.album)}."
    if answer == "ignore":
        return "" if before and before.ignored else "You ignored this song."
    return "You let Tourtape decide again." if before else ""


def _track(request: Request, id: str) -> Track | None:
    library = services(request).library
    return library.ask_now(lambda chosen: library.track(chosen, id)) if id else None


def _came_from(request: Request) -> str:
    """To keep in the addresses of this page. "fix" is the artist's page while matches are being
    fixed."""
    place = request.query_params.get("from", "")
    return place if place in (*PLACES, "fix") else ""


def _back(request: Request, song: SongId, artist: str) -> tuple[str, str]:
    place = _came_from(request)
    if place in PLACES:
        return PLACES[place]
    mbid = quote(request.path_params["mbid"], safe="")
    return f"/artists/{mbid}{'?fix=1' if place else ''}#song-{song.key}", artist


def _unknown(request: Request) -> Response:
    return not_found(request, "Tourtape doesn't know this song.")


routes = [
    Route("/artists/{mbid}/songs/{key}", show),
    Route("/artists/{mbid}/songs/{key}", decide, methods=["POST"]),
]
