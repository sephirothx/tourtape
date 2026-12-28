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
from tourtape.pages import in_setup, render, services
from tourtape.pages.artists import list_context, show_list
from tourtape.security import WELCOME, lead_to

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
    can_go_on: bool = False  # Without its form. Otherwise Next also submits that.


def address(step: str) -> str:
    return f"{WELCOME}/{step}"


def wizard(request: Request, step: str, back: str | None = None) -> Wizard | None:
    """None once setup is finished. `back` is for a step that has several pages."""
    with services(request).database.read() as conn:
        if not setup.reached(conn):
            return None
        can_go_on = step == "media-server" and settings.get(conn, "media_server") is not None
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
        return lead_to(request, AFTERWARDS[step] if finished else "/")

    return guarded


def home(request: Request) -> Response:
    return RedirectResponse(where_it_stands(request) or "/artists", 303)


def welcome(request: Request) -> Response:
    if not where_it_stands(request):
        return RedirectResponse("/artists", 303)
    frame = Wizard(None, 1, len(setup.STEPS) + 1, None)
    return render(request, "setup/welcome.html", wizard=frame)


def wants_next(request: Request, form: FormData) -> bool:
    """Whether Next submitted the form of a step, and not the button that only tests."""
    return in_setup(request) and "next" in form


def go_on(request: Request, step: str) -> Response:
    """Leads to the step after this one."""
    with services(request).database.write() as conn:
        return RedirectResponse(address(setup.go_on(conn, step)), 303)


def leave_media_server(request: Request) -> Response:
    """Goes on with the connection as it is, for example while the media server is down."""
    frame = wizard(request, "media-server")
    return go_on(request, "media-server") if frame and frame.can_go_on else home(request)


def show_artists(request: Request) -> Response:
    services(request).library.read_if_old()
    frame = wizard(request, "artists")
    if not frame:  # Setup was finished meanwhile, in another tab.
        return RedirectResponse(AFTERWARDS["artists"], 303)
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
    Route(f"{WELCOME}/next", in_wizard("media-server", leave_media_server), methods=["POST"]),
    Route(address("artists"), in_wizard("artists", show_artists)),
    Route(f"{address('artists')}/list", in_wizard("artists", show_list)),
    Route(f"{WELCOME}/finish", in_wizard("artists", finish), methods=["POST"]),
]
