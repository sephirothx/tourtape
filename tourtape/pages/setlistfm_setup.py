"""Entering and testing the setlist.fm key, in the setup wizard and in Settings."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.pages import in_setup, render, services, takes_form
from tourtape.pages.connections import CONNECTIONS, connections_page, setlistfm_context, works
from tourtape.pages.setup import address, in_wizard, wizard
from tourtape.setlistfm import KeyRefused, SetlistFmError

STEP = address("setlistfm")
FORM = f"{CONNECTIONS}/setlistfm"


def show(request: Request) -> Response:
    return _page(request)


def save_key(request: Request, form: FormData) -> Response:
    key = str(form.get("key", "")).strip()
    if not key or not all("!" <= character <= "~" for character in key):
        return _page(request, "That doesn't look like a key. Copy the whole key and try again.")
    return _test_and_save(request, key)


def test_again(request: Request) -> Response:
    """The key that was put aside, or else the one in use."""
    setlistfm = services(request).setlistfm
    key = setlistfm.new_key() or setlistfm.key()
    return _test_and_save(request, key) if key else _done(request)


def _test_and_save(request: Request, key: str) -> Response:
    setlistfm = services(request).setlistfm
    problem = None
    in_use = key == setlistfm.key()
    try:
        setlistfm.test_key(key)
    except KeyRefused as error:
        problem = (
            f"{error} A new key can take about a minute to work, "
            "so wait a moment and test it again."
        )
    except SetlistFmError as error:
        problem = f"The key could not be tested. {error}"
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            if not problem or not in_use:  # The one in use has no reason to be put aside.
                setlistfm.save_key(conn, key, works=not problem)
    except Refused:
        return _done(request)  # Which leads to the sign-in page.
    if problem:
        return _page(request, problem)
    services(request).tracking.go_on()
    return _done(request)


def _done(request: Request) -> Response:
    return RedirectResponse(STEP, 303) if in_setup(request) else works("setlistfm")


def _page(request: Request, problem: str | None = None) -> Response:
    if not in_setup(request):
        return connections_page(request, setlistfm_problem=problem)
    return render(
        request,
        "setup/setlistfm.html",
        422 if problem else 200,
        wizard=wizard(request, "setlistfm"),
        setlistfm=setlistfm_context(request, problem),
    )


routes = [
    Route(STEP, in_wizard("setlistfm", show)),
    Route(STEP, takes_form(in_wizard("setlistfm", save_key)), methods=["POST"]),
    Route(f"{STEP}/test", in_wizard("setlistfm", test_again), methods=["POST"]),
    Route(FORM, takes_form(save_key), methods=["POST"]),
    Route(f"{FORM}/test", test_again, methods=["POST"]),
]
