"""Entering and testing the setlist.fm key."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.pages import render, services, takes_form
from tourtape.setlistfm import KeyRefused, SetlistFmError

START = "/setup/setlistfm"


def show(request: Request) -> Response:
    return _page(request)


@takes_form
def save_key(request: Request, form: FormData) -> Response:
    key = form.get("key", "").strip()
    if not key or not all("!" <= character <= "~" for character in key):
        return _page(request, "That doesn't look like a key. Copy the whole key and try again.")
    return _test_and_save(request, key)


def test_again(request: Request) -> Response:
    key = services(request).setlistfm.new_key()
    return _test_and_save(request, key) if key else RedirectResponse(START, 303)


def _test_and_save(request: Request, key: str) -> Response:
    setlistfm = services(request).setlistfm
    problem = None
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
            setlistfm.save_key(conn, key, works=not problem)
    except Refused:
        return RedirectResponse(START, 303)  # Which leads to the sign-in page.
    if problem:
        return _page(request, problem)
    services(request).tracking.go_on()
    return RedirectResponse(START, 303)


def _page(request: Request, problem: str | None = None) -> Response:
    setlistfm = services(request).setlistfm
    return render(
        request,
        "setup/setlistfm.html",
        422 if problem else 200,
        problem=problem,
        connected=setlistfm.key() is not None,
        untested=setlistfm.new_key() is not None,
        requests_today=setlistfm.requests_today(),
        requests_a_day=setlistfm.requests_a_day,
    )


routes = [
    Route(START, show),
    Route(START, save_key, methods=["POST"]),
    Route(f"{START}/test", test_again, methods=["POST"]),
]
