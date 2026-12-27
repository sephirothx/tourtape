"""Entering and testing the setlist.fm key."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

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
    services(request).setlistfm.enter_key(key)
    return test_key(request)


def test_key(request: Request) -> Response:
    setlistfm = services(request).setlistfm
    if setlistfm.has_new_key():
        try:
            setlistfm.test_new_key()
        except KeyRefused as error:
            return _page(
                request,
                f"{error} A new key can take about a minute to work, "
                "so wait a moment and test it again.",
            )
        except SetlistFmError as error:
            return _page(request, f"The key could not be tested. {error}")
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
        untested=setlistfm.has_new_key(),
        requests_today=setlistfm.requests_today(),
        requests_a_day=setlistfm.requests_a_day,
    )


routes = [
    Route(START, show),
    Route(START, save_key, methods=["POST"]),
    Route(f"{START}/test", test_key, methods=["POST"]),
]
