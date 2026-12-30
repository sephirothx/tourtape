"""Connecting Lidarr, in the setup wizard and in Settings."""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.lidarr import Connection, LidarrError, tidy_address
from tourtape.pages import in_setup, log_changed, render, services, takes_form
from tourtape.pages.connections import CONNECTIONS, connections_page, lidarr_context, works
from tourtape.pages.setup import address, go_on, in_wizard, wants_next, wizard

STEP = address("lidarr")
FORM = f"{CONNECTIONS}/lidarr"


def show(request: Request) -> Response:
    return _page(request)


def connect(request: Request, form: FormData) -> Response:
    """Tests the connection, and puts it in use if it works."""
    lidarr, albums = services(request).lidarr, services(request).albums
    if "discard" in form:
        return _discard_new_connection(request)
    onward = wants_next(request, form)
    typed, key = str(form.get("address", "")), str(form.get("key", "")).strip()
    if onward and not key and not typed.strip():
        return go_on(request, "lidarr")
    try:
        tidy = tidy_address(typed)
    except LidarrError as error:
        return _page(request, str(error), typed)
    if onward and not key:
        now = lidarr_context(request)
        if tidy == now["address"]:
            return go_on(request, "lidarr")  # It is the saved one, however it was typed.
        if tidy == now["in_use"]:
            _discard(request)  # The user went back from the new one.
            return go_on(request, "lidarr")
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
            before = lidarr.connection(conn)
            if problem:
                lidarr.put_aside(conn, connection)
            else:
                albums.connect(conn, connection)
    except Refused:
        return _done(request)  # Which leads to the sign-in page.
    if problem:
        return _page(request, problem, typed)
    if not before or before.address != connection.address:
        log_changed(request, "lidarr-address")
    if not before or before.key != connection.key:
        log_changed(request, "lidarr-key")
    albums.go_on()
    return go_on(request, "lidarr") if onward else _done(request)


def _discard_new_connection(request: Request) -> Response:
    _discard(request)
    return RedirectResponse(STEP if in_setup(request) else f"{CONNECTIONS}#lidarr", 303)


def _discard(request: Request) -> None:
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            services(request).lidarr.discard_new_connection(conn)
    except Refused:
        pass  # What comes next leads to the sign-in page.


def _done(request: Request) -> Response:
    return RedirectResponse(STEP, 303) if in_setup(request) else works("lidarr")


def _page(request: Request, problem: str | None = None, typed: str | None = None) -> Response:
    frame = wizard(request, "lidarr") if in_setup(request) else None
    if not frame:  # Or setup was finished during the test, in another tab.
        return connections_page(request, lidarr_problem=problem, lidarr_typed=typed)
    return render(
        request,
        "setup/lidarr.html",
        422 if problem else 200,
        wizard=frame,
        lidarr=lidarr_context(request, problem, typed),
    )


routes = [
    Route(STEP, in_wizard("lidarr", show)),
    Route(STEP, takes_form(in_wizard("lidarr", connect)), methods=["POST"]),
    Route(FORM, takes_form(connect), methods=["POST"]),
]
