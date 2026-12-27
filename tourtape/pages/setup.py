"""The setup wizard: its welcome page, its last step and the way from step to step.

The steps between them belong to the modules that connect something. They show the same forms
here and in Settings.
"""

from collections.abc import Callable
from dataclasses import dataclass
from functools import wraps

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import settings, setup
from tourtape.access import CONNECTION_DRAFT
from tourtape.pages import render, services, takes_form
from tourtape.pages.artists import list_context, show_list
from tourtape.security import WELCOME

# Each step, and where its settings are once setup is finished.
AFTERWARDS = {
    "media-server": "/settings/connections",
    "setlistfm": "/settings/connections",
    "lidarr": "/settings/connections",
    "sign-in": "/settings/security",
    "artists": "/artists",
}


@dataclass(frozen=True)
class Wizard:
    """What is around a step."""

    step: str | None  # None for the welcome page.
    number: int
    total: int
    back: str | None
    can_go_on: bool


def address(step: str) -> str:
    return f"{WELCOME}/{step}"


def wizard(request: Request, step: str, back: str | None = None) -> Wizard | None:
    """None once setup is finished. `back` is for a step that has several pages."""
    with services(request).database.read() as conn:
        if not setup.reached(conn):
            return None
        can_go_on = {
            "media-server": settings.get(conn, "media_server") is not None,
            "sign-in": services(request).access.ways_in(conn).method is not None,
            "artists": False,  # It has its own button.
        }.get(step, True)
    number = setup.STEPS.index(step)
    before = address(setup.STEPS[number - 1]) if number else WELCOME
    if step == "setlistfm":
        before += "/library"  # The last page of that step.
    return Wizard(step, number + 2, len(setup.STEPS) + 1, back or before, can_go_on)


def where_it_stands(request: Request) -> str | None:
    """The page of the wizard to go on with, or None once setup is finished."""
    with services(request).database.read() as conn:
        step = setup.reached(conn)
        draft = settings.get(conn, CONNECTION_DRAFT)
        connected = settings.get(conn, "media_server") is not None
    if step == "media-server" and not connected:
        if not draft:
            return WELCOME
        return f"{address(step)}/{'library' if 'connection' in draft else 'server'}"
    return step and address(step)


def in_wizard(step: str, page: Callable[..., Response]) -> Callable[..., Response]:
    """For each page of a step: leads elsewhere if the step isn't open yet, or not any more."""

    @wraps(page)
    def guarded(request: Request, *form: FormData) -> Response:
        with services(request).database.read() as conn:
            finished, is_open = setup.reached(conn) is None, setup.is_open(conn, step)
        if is_open:
            return page(request, *form)
        return RedirectResponse(AFTERWARDS[step] if finished else "/", 303)

    return guarded


def home(request: Request) -> Response:
    return RedirectResponse(where_it_stands(request) or "/artists", 303)


def welcome(request: Request) -> Response:
    if not where_it_stands(request):
        return RedirectResponse("/artists", 303)
    frame = Wizard(None, 1, len(setup.STEPS) + 1, None, can_go_on=False)
    return render(request, "setup/welcome.html", wizard=frame)


@takes_form
def go_on(request: Request, form: FormData) -> Response:
    """Next, or skipping a step."""
    step = str(form.get("step", ""))
    if step not in setup.STEPS[:-1]:
        return RedirectResponse("/", 303)

    def following(request: Request) -> Response:
        frame = wizard(request, step)
        if not frame or not frame.can_go_on:
            return RedirectResponse(address(step), 303)
        with services(request).database.write() as conn:
            return RedirectResponse(address(setup.go_on(conn, step)), 303)

    return in_wizard(step, following)(request)


def show_artists(request: Request) -> Response:
    services(request).library.read_if_old()
    frame = wizard(request, "artists")
    context = list_context(request, in_setup=True)
    return render(request, "setup/artists.html", wizard=frame, **context)


def finish(request: Request) -> Response:
    with services(request).database.write() as conn:
        setup.finish(conn)
    services(request).checks.start()
    # Activity shows the check. Without an artist there is none.
    tracked = services(request).tracking.statuses()
    return RedirectResponse("/activity" if tracked else "/artists", 303)


routes = [
    Route("/", home),
    Route(WELCOME, welcome),
    Route(f"{WELCOME}/next", go_on, methods=["POST"]),
    Route(address("artists"), in_wizard("artists", show_artists)),
    Route(f"{address('artists')}/list", in_wizard("artists", show_list)),
    Route(f"{WELCOME}/finish", in_wizard("artists", finish), methods=["POST"]),
]
