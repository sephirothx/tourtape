"""Connecting Lidarr, in the setup wizard and in Settings."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.lidarr import Connection, LidarrError, tidy_address
from tourtape.pages import in_setup, render, services, takes_form
from tourtape.pages.connections import CONNECTIONS, connections_page, lidarr_context, works
from tourtape.pages.setup import address, in_wizard, wizard

STEP = address("lidarr")
FORM = f"{CONNECTIONS}/lidarr"


def show(request: Request) -> Response:
    return _page(request)


def connect(request: Request, form: FormData) -> Response:
    """Tests the connection, and puts it in use if it works."""
    lidarr, albums = services(request).lidarr, services(request).albums
    typed, key = str(form.get("address", "")), str(form.get("key", "")).strip()
    try:
        tidy = tidy_address(typed)
    except LidarrError as error:
        return _page(request, str(error), typed)
    if not key:
        with services(request).database.read() as conn:
            saved = [c for c in (lidarr.new_connection(conn), lidarr.connection(conn)) if c]
        key = next((connection.key for connection in saved if connection.address == tidy), "")
        if not key:
            reason = (
                "Tourtape never sends the saved key to another address, so" if saved else "Please"
            )
            return _page(request, f"{reason} enter the key as well.", typed)
    if not all("!" <= character <= "~" for character in key):
        return _page(request, "That doesn't look like a key. Copy the whole key.", typed)
    connection = Connection(tidy, key)
    problem = None
    try:
        lidarr.test(connection)
    except LidarrError as error:
        problem = str(error)
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            if problem:
                lidarr.put_aside(conn, connection)
            else:
                albums.connect(conn, connection)
    except Refused:
        return _done(request)  # Which leads to the sign-in page.
    if problem:
        return _page(request, problem, typed)
    albums.go_on()
    return _done(request)


def _done(request: Request) -> Response:
    return RedirectResponse(STEP, 303) if in_setup(request) else works("lidarr")


def _page(request: Request, problem: str | None = None, typed: str | None = None) -> Response:
    if not in_setup(request):
        return connections_page(request, lidarr_problem=problem, lidarr_typed=typed)
    return render(
        request,
        "setup/lidarr.html",
        422 if problem else 200,
        wizard=wizard(request, "lidarr"),
        lidarr=lidarr_context(request, problem, typed),
    )


routes = [
    Route(STEP, in_wizard("lidarr", show)),
    Route(STEP, takes_form(in_wizard("lidarr", connect)), methods=["POST"]),
    Route(FORM, takes_form(connect), methods=["POST"]),
]
