"""Connecting the media server: sign in, choose a server, choose a music library.

The answers are kept as a draft until the last step, so a working connection stays in use
until its replacement is complete.
"""

import secrets
from dataclasses import asdict
from datetime import datetime, timedelta

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import settings
from tourtape.media_server import (
    Account,
    Connection,
    MediaServerError,
    SignInExpired,
    SignInNeeded,
)
from tourtape.pages import render, services, takes_form

START = "/setup/media-server"
SERVER = f"{START}/server"
LIBRARY = f"{START}/library"

DRAFT = "media_server_draft"
STARTED = "media_server_sign_in"
COOKIE = "tourtape_sign_in"  # Ties the sign-in to the browser that started it.
SIGN_IN_TIME = timedelta(minutes=30)


# Signing in


def show_sign_in(request: Request) -> Response:
    """The first step. The media server also sends the user back to it after signing in."""
    started = _started_sign_in(request)
    problem = None
    if started:
        try:
            if _finish_sign_in(request, started):
                return RedirectResponse(SERVER, 303)
        except SignInExpired as error:
            _forget_sign_in(request)
            started, problem = None, str(error)
        except MediaServerError as error:
            problem = str(error)
    return render(
        request,
        "setup/sign_in.html",
        sign_in_url=started and started["url"],
        problem=problem,
        account=_account(request),
    )


def start_sign_in(request: Request) -> Response:
    try:
        sign_in = services(request).media_server.start_sign_in(str(request.base_url) + START[1:])
    except MediaServerError as error:
        return render(
            request,
            "setup/sign_in.html",
            502,
            problem=str(error),
            sign_in_url=None,
            account=_account(request),
        )
    key = secrets.token_urlsafe()
    with services(request).database.write() as conn:
        now = services(request).clock.now().isoformat()
        settings.put(conn, STARTED, {**asdict(sign_in), "key": key, "at": now})
    response = RedirectResponse(sign_in.url, 303)
    response.set_cookie(
        COOKIE,
        key,
        max_age=int(SIGN_IN_TIME.total_seconds()),
        path=START,
        secure=request.url.scheme == "https",
        httponly=True,
        samesite="lax",
    )
    return response


def check_sign_in(request: Request) -> Response:
    """Asked by the waiting page: has the user signed in yet?"""
    started = _started_sign_in(request)
    next_step = START  # It says so if the sign-in has expired.
    try:
        if started:
            if not _finish_sign_in(request, started):
                return Response(status_code=204)
            next_step = SERVER
    except SignInExpired:
        pass
    except MediaServerError:
        return Response(status_code=204)
    return Response(headers={"HX-Redirect": next_step})


def _started_sign_in(request: Request) -> dict | None:
    with services(request).database.read() as conn:
        started = settings.get(conn, STARTED)
    if not started or not secrets.compare_digest(
        started["key"].encode(), request.cookies.get(COOKIE, "").encode()
    ):
        return None
    age = services(request).clock.now() - datetime.fromisoformat(started["at"])
    return started if age < SIGN_IN_TIME else None


def _finish_sign_in(request: Request, started: dict) -> bool:
    account = services(request).media_server.finish_sign_in(started["id"])
    if not account:
        return False
    with services(request).database.write() as conn:
        if settings.get(conn, STARTED) == started:
            settings.put(conn, DRAFT, {"account": asdict(account)})
            settings.remove(conn, STARTED)
    return True


def _forget_sign_in(request: Request) -> None:
    with services(request).database.write() as conn:
        settings.remove(conn, STARTED)


def _account(request: Request) -> Account | None:
    """Who signed in last, whether or not the other steps are done."""
    with services(request).database.read() as conn:
        draft = settings.get(conn, DRAFT)
    if draft:
        return Account(**draft["account"])
    chosen = services(request).library.chosen()
    return chosen.connection.account if chosen else None


# Choosing the server


def show_servers(request: Request) -> Response:
    account = _account(request)
    if not account:
        return RedirectResponse(START, 303)
    return _servers_page(request, account)


@takes_form
def choose_server(request: Request, form: FormData) -> Response:
    account = _account(request)
    if not account:
        return RedirectResponse(START, 303)
    server_id, address = form.get("server", ""), form.get("address", "").strip()
    if not server_id:
        return _servers_page(request, account, "Choose a server first.", address=address)
    try:
        connection = services(request).media_server.connect(account, server_id, address or None)
    except MediaServerError as error:
        return _servers_page(request, account, error, server_id, address)
    with services(request).database.write() as conn:
        draft = {"account": asdict(account), "connection": asdict(connection)}
        settings.put(conn, DRAFT, draft)
    return RedirectResponse(LIBRARY, 303)


def _servers_page(
    request: Request,
    account: Account,
    problem: MediaServerError | str | None = None,
    server_id: str = "",
    address: str = "",
) -> Response:
    servers = []
    status = 422 if problem else 200
    try:
        servers = services(request).media_server.servers(account)
    except MediaServerError as error:
        problem = problem or error
    return render(
        request,
        "setup/server.html",
        status,
        servers=servers,
        server_id=server_id or (servers[0].id if len(servers) == 1 else ""),
        address=address,
        account=account,
        problem=problem and str(problem),
        sign_in_needed=isinstance(problem, SignInNeeded),
    )


# Choosing the library


def show_libraries(request: Request) -> Response:
    connection = _draft_connection(request)
    return _libraries_page(request, connection) if connection else RedirectResponse(SERVER, 303)


@takes_form
def choose_library(request: Request, form: FormData) -> Response:
    connection = _draft_connection(request)
    if not connection:
        return RedirectResponse(SERVER, 303)
    try:
        libraries = services(request).media_server.music_libraries(connection)
    except MediaServerError as error:
        return _libraries_page(request, connection, error)
    wanted = form.get("library")
    library = next((library for library in libraries if library.id == wanted), None)
    if not library:
        return _libraries_page(request, connection, "Choose a music library first.")
    services(request).library.choose(connection, library)
    with services(request).database.write() as conn:
        settings.remove(conn, DRAFT)
    return RedirectResponse("/artists", 303)


def _libraries_page(
    request: Request, connection: Connection, problem: MediaServerError | str | None = None
) -> Response:
    libraries = []
    status = 422 if problem else 200
    if not isinstance(problem, MediaServerError):
        try:
            libraries = services(request).media_server.music_libraries(connection)
        except MediaServerError as error:
            problem = error
    return render(
        request,
        "setup/library.html",
        status,
        libraries=libraries,
        connection=connection,
        problem=problem and str(problem),
        sign_in_needed=isinstance(problem, SignInNeeded),
    )


def _draft_connection(request: Request) -> Connection | None:
    with services(request).database.read() as conn:
        draft = settings.get(conn, DRAFT) or {}
    return Connection.from_saved(draft["connection"]) if "connection" in draft else None


routes = [
    Route(START, show_sign_in),
    Route(f"{START}/sign-in", start_sign_in, methods=["POST"]),
    Route(f"{START}/sign-in", check_sign_in),
    Route(SERVER, show_servers),
    Route(SERVER, choose_server, methods=["POST"]),
    Route(LIBRARY, show_libraries),
    Route(LIBRARY, choose_library, methods=["POST"]),
]
