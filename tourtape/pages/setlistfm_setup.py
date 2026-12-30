"""Entering and testing the setlist.fm key, in the setup wizard and in Settings."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.pages import in_setup, log_changed, render, services, takes_form
from tourtape.pages.connections import CONNECTIONS, connections_page, setlistfm_context, works
from tourtape.pages.setup import address, go_on, in_wizard, wants_next, wizard
from tourtape.setlistfm import KeyRefused, SetlistFmError

STEP = address("setlistfm")
FORM = f"{CONNECTIONS}/setlistfm"


def show(request: Request) -> Response:
    return _page(request)


def save_key(request: Request, form: FormData) -> Response:
    """Tests the key and puts it in use if it works. Without one, tests the saved key again."""
    setlistfm = services(request).setlistfm
    onward = wants_next(request, form)
    if "discard" in form:
        return _discard_new_key(request)
    key = str(form.get("key", "")).strip()
    if not key and onward:
        return go_on(request, "setlistfm")
    key = key or setlistfm.new_key() or setlistfm.key() or ""
    if not key or not all("!" <= character <= "~" for character in key):
        return _page(request, "That doesn't look like a key. Copy the whole key and try again.")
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
    if not in_use:
        log_changed(request, "setlistfm-key")
    services(request).tracking.go_on()
    return go_on(request, "setlistfm") if onward else _done(request)


def _discard_new_key(request: Request) -> Response:
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            services(request).setlistfm.discard_new_key(conn)
    except Refused:
        pass  # What comes next leads to the sign-in page.
    return RedirectResponse(STEP if in_setup(request) else f"{CONNECTIONS}#setlistfm", 303)


def _done(request: Request) -> Response:
    return RedirectResponse(STEP, 303) if in_setup(request) else works("setlistfm")


def _page(request: Request, problem: str | None = None) -> Response:
    frame = wizard(request, "setlistfm") if in_setup(request) else None
    if not frame:  # Or setup was finished during the test, in another tab.
        return connections_page(request, setlistfm_problem=problem)
    return render(
        request,
        "setup/setlistfm.html",
        422 if problem else 200,
        wizard=frame,
        setlistfm=setlistfm_context(request, problem),
    )


routes = [
    Route(STEP, in_wizard("setlistfm", show)),
    Route(STEP, takes_form(in_wizard("setlistfm", save_key)), methods=["POST"]),
    Route(FORM, takes_form(save_key), methods=["POST"]),
]
