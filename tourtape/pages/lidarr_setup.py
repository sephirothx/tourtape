"""Connecting Lidarr, and whether Tourtape offers to ask it for albums.

This is a page of its own until there are Settings.
"""

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.access import Refused
from tourtape.lidarr import Connection, LidarrError, tidy_address
from tourtape.pages import SidebarEntry, render, services, takes_form

START = "/settings/lidarr"

sidebar = SidebarEntry("Lidarr", START, icon="lidarr", position=52)


def show(request: Request) -> Response:
    return _page(request)


@takes_form
def connect(request: Request, form: FormData) -> Response:
    """Tests the connection, and saves it if it works."""
    lidarr, albums = services(request).lidarr, services(request).albums
    typed, key = str(form.get("address", "")), str(form.get("key", "")).strip()
    try:
        address = tidy_address(typed)
        with services(request).database.read() as conn:
            saved = lidarr.connection(conn)
        if not key and saved and saved.address == address:
            key = saved.key
        elif not key:
            reason = (
                "Tourtape never sends the saved key to another address, so" if saved else "Please"
            )
            return _page(request, f"{reason} enter the key as well.", typed)
        if not all("!" <= character <= "~" for character in key):
            return _page(request, "That doesn't look like a key. Copy the whole key.", typed)
        connection = Connection(address, key)
        lidarr.test(connection)
    except LidarrError as error:
        return _page(request, str(error), typed)
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            albums.connect(conn, connection)
    except Refused:
        return RedirectResponse(START, 303)  # Which leads to the sign-in page.
    albums.go_on()
    return RedirectResponse(START, 303)


@takes_form
def choose_mode(request: Request, form: FormData) -> Response:
    if form.get("mode") in ("ask", "off"):
        with services(request).database.write() as conn:
            services(request).albums.turn(conn, on=form["mode"] == "ask")
        services(request).albums.go_on()
    return RedirectResponse(START, 303)


def _page(request: Request, problem: str | None = None, typed: str | None = None) -> Response:
    lidarr = services(request).lidarr
    with services(request).database.read() as conn:
        connection, asks = lidarr.connection(conn), lidarr.asks(conn)
    return render(
        request,
        "lidarr.html",
        422 if problem else 200,
        problem=problem,
        connected=connection is not None,
        address=typed if typed is not None else connection.address if connection else "",
        asks=asks,
    )


routes = [
    Route(START, show),
    Route(START, connect, methods=["POST"]),
    Route(f"{START}/mode", choose_mode, methods=["POST"]),
]
