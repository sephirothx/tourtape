"""Better matches: tracks that arrived after the user chose another one for a song."""

from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import missing, playlist_choices, song_choices
from tourtape.pages import render, render_part, services, takes_form, with_version

PATH = "/better-matches"  # It belongs to the sidebar entry in missing.py.


def show(request: Request) -> Response:
    return render(request, "better_matches.html", **_list(request))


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
    use = form.get("answer") == "use"
    with services(request).database.write() as conn:
        for choice in song_choices.better_matches(conn):
            # The answer is about the track that was on the page.
            if (choice.artist_mbid, choice.song.key, choice.better.id) != (
                mbid,
                key,
                form.get("track"),
            ):
                continue
            if use:
                song_choices.let_tourtape_decide(conn, mbid, choice.song)
                playlists.ask(conn, mbid)
            elif form.get("answer") == "keep":
                song_choices.keep_mine(conn, choice)
    if use:
        playlists.go_on(mbid)
    return RedirectResponse(PATH, 303)


routes = [
    Route(PATH, show),
    Route(f"{PATH}/list", show_part),
    Route(f"{PATH}/{{mbid}}/{{key}}", answer, methods=["POST"]),
]
