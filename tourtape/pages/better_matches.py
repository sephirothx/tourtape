"""Better matches: tracks that arrived after the user chose another one for a song."""

from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import entries, missing, playlist_choices, song_choices
from tourtape.access import Refused
from tourtape.media_server import MediaServerError
from tourtape.pages import render, render_part, services, takes_form, with_version

PATH = "/better-matches"  # It belongs to the sidebar entry in missing.py.


def show(request: Request, problem: str | None = None) -> Response:
    status = 409 if problem else 200
    return render(request, "better_matches.html", status, problem=problem, **_list(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    return render_part(request, "better_matches_part.html", _list(request))


def _list(request: Request) -> dict[str, Any]:
    with services(request).database.read() as conn:
        return with_version(
            {
                "choices": song_choices.better_matches(conn),
                "waiting": bool(missing.waiting(conn)),
                "asks": playlist_choices.chosen(conn)["better-matches"] == "ask",
            }
        )


@takes_form
def answer(request: Request, form: FormData) -> Response:
    mbid, key = request.path_params["mbid"], request.path_params["key"]
    playlists = services(request).playlists
    access, session = services(request).access, request.state.session
    use, problem = form.get("answer") == "use", None
    if use:
        # It may have left since the last rebuild. Then the user's own track is all there is.
        library, track = services(request).library, str(form.get("track", ""))
        try:
            if not library.ask_now(lambda chosen: library.track(chosen, track)):
                problem = "This track isn't in your library any more, so your choice stays."
        except MediaServerError as error:
            return show(request, str(error))
    try:
        with services(request).database.write() as conn:
            access.confirm(conn, session)
            for choice in song_choices.better_matches(conn):
                # The answer is about the track that was on the page.
                if (choice.artist_mbid, choice.song.key, choice.better.id) != (
                    mbid,
                    key,
                    form.get("track"),
                ):
                    continue
                better = song_choices.named(choice.better.title, choice.better.album)
                message = ""
                if use:
                    if not problem:
                        message = f"You accepted the better match {better}."
                        song_choices.let_tourtape_decide(conn, mbid, choice.song)
                    playlists.ask(conn, mbid)
                elif form.get("answer") == "keep":
                    message = f"You kept your track instead of {better}."
                    song_choices.keep_mine(conn, choice)
                if message:
                    now = services(request).clock.now()
                    entries.by_user(conn, now, message, mbid, choice.artist, choice.song)
    except Refused:
        return RedirectResponse("/sign-in", 303)
    if use:
        playlists.go_on(mbid)
    if problem:
        return show(request, problem)
    return RedirectResponse(PATH, 303)


routes = [
    Route(PATH, show),
    Route(f"{PATH}/list", show_part),
    Route(f"{PATH}/{{mbid}}/{{key}}", answer, methods=["POST"]),
]
