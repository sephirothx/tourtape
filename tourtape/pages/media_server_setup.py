"""Connecting the media server: sign in, choose a server, choose a music library. These pages are
a step of the setup wizard, and later change the connection.

The answers are kept as a draft until the last step, so a working connection stays in use
until its replacement is complete.
"""

from dataclasses import asdict

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import settings
from tourtape.access import CONNECTION_DRAFT as DRAFT
from tourtape.access import Refused, TooManyAttempts
from tourtape.media_server import (
    Account,
    Connection,
    MediaServerError,
    SignInExpired,
    SignInNeeded,
)
from tourtape.media_server_sign_in import MediaServerSignIn, Started
from tourtape.pages import keep_session, log_changed, render, services, takes_form
from tourtape.pages.connections import CONNECTIONS, connections_page, works
from tourtape.pages.setup import address as step_address
from tourtape.pages.setup import wizard
from tourtape.pages.sign_in import METHOD
from tourtape.security import SETUP as START

SERVER = f"{START}/server"
LIBRARY = f"{START}/library"

sign_in = MediaServerSignIn(START)


# Signing in


def show_sign_in(request: Request) -> Response:
    """The first step. The media server also sends the user back to it after signing in."""
    started = sign_in.started(request)
    problem = None
    if started:
        try:
            if response := _finish_sign_in(request, started, RedirectResponse(SERVER, 303)):
                return response
        except SignInExpired as error:
            started, problem = None, str(error)
        except (MediaServerError, Refused) as error:
            problem = str(error)
    return _sign_in_page(request, started, problem)


def start_sign_in(request: Request) -> Response:
    try:
        return sign_in.start(request)
    except TooManyAttempts as error:
        return _sign_in_page(request, None, str(error), 429)
    except MediaServerError as error:
        return _sign_in_page(request, None, str(error), 502)


def check_sign_in(request: Request) -> Response:
    """Asked by the waiting page: has the user signed in yet?"""
    if started := sign_in.started(request):
        try:
            done = Response(headers={"HX-Redirect": SERVER})
            return _finish_sign_in(request, started, done) or Response(status_code=204)
        except SignInExpired, Refused:
            pass
        except MediaServerError:
            return Response(status_code=204)
    return Response(headers={"HX-Redirect": START})  # It says so if the sign-in has expired.


def _finish_sign_in(request: Request, started: Started, response: Response) -> Response | None:
    """The response, once the user has signed in."""
    account = sign_in.account(request, started)
    if not account:
        return None
    with services(request).database.write() as conn:
        if not sign_in.use_up(conn, started):
            return response
        key = services(request).access.connect_account(conn, request.state.session, account.id)
        settings.put(conn, DRAFT, {"account": asdict(account)})
    if key:
        keep_session(response, key, https=started.https)
    return response


def _sign_in_page(
    request: Request, started: Started | None, problem: str | None, status: int = 200
) -> Response:
    return render(
        request,
        "setup/sign_in.html",
        status,
        wizard=wizard(request, "media-server"),
        sign_in_url=started and started.url,
        problem=problem,
        # Setup may be open to everyone, but who else began it is nobody's business.
        account=_account(request) if request.state.session else None,
    )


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
    return _servers_page(request, account, **_entered(request))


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
        draft, problem = {"connection": asdict(connection)}, None
    except MediaServerError as error:
        # Kept, so that it needn't be typed again.
        draft, problem = {"entered": {"server_id": server_id, "address": address}}, error
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            settings.put(conn, DRAFT, {"account": asdict(account), **draft})
    except Refused:
        return RedirectResponse(START, 303)
    if problem:
        return _servers_page(request, account, problem, server_id, address)
    return RedirectResponse(LIBRARY, 303)


def _entered(request: Request) -> dict[str, str]:
    """The server and address that were entered last."""
    with services(request).database.read() as conn:
        draft = settings.get(conn, DRAFT) or {}
    if "entered" in draft:
        return draft["entered"]
    connection = _connection(request)
    if not connection:
        return {}
    typed = connection.address if connection.address_typed else ""
    return {"server_id": connection.server_id, "address": typed}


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
        wizard=wizard(request, "media-server", back=START),
        servers=servers,
        server_id=server_id or (servers[0].id if len(servers) == 1 else ""),
        address=address,
        address_example=services(request).media_server.address_example,
        account=account,
        problem=problem and str(problem),
        sign_in_needed=isinstance(problem, SignInNeeded),
    )


# Choosing the library


def show_libraries(request: Request) -> Response:
    connection = _connection(request)
    return _libraries_page(request, connection) if connection else RedirectResponse(SERVER, 303)


@takes_form
def choose_library(request: Request, form: FormData) -> Response:
    connection = _connection(request)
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
    access = services(request).access
    try:
        with services(request).database.write() as conn:
            access.confirm(conn, request.state.session)
            before = services(request).library.choose(conn, connection, library)
            if before and before.connection.account.id != connection.account.id:
                # From now on another account is accepted, so sessions of the old one end.
                access.end_other_sessions(conn, request.state.session)
            settings.remove(conn, DRAFT)
            services(request).playlists.ask(conn)  # What matches may be different there.
    except Refused:
        return RedirectResponse(START, 303)
    old = before and before.connection
    if not old or old.account.id != connection.account.id:
        log_changed(request, "media-server-account")
    if not old or (old.server_id, old.address) != (connection.server_id, connection.address):
        log_changed(request, "media-server-server")
    if not before or before.place != (connection.server_id, library.id):
        log_changed(request, "media-server-library")
    services(request).library.read_in_background()
    services(request).playlists.go_on()
    if wizard(request, "media-server"):
        return RedirectResponse(step_address("setlistfm"), 303)
    return works("media-server") if access.ways_in().method else RedirectResponse(METHOD, 303)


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
    chosen = services(request).library.chosen()
    return render(
        request,
        "setup/library.html",
        status,
        wizard=wizard(request, "media-server", back=SERVER),
        library_id=chosen.library.id
        if chosen and chosen.connection.server_id == connection.server_id
        else None,
        another_account=chosen and chosen.connection.account.id != connection.account.id,
        account_can_sign_in=services(request).access.ways_in().media_server,
        libraries=libraries,
        connection=connection,
        problem=problem and str(problem),
        sign_in_needed=isinstance(problem, SignInNeeded),
    )


def _connection(request: Request) -> Connection | None:
    """The one that is being set up. Without a draft it is the one in use."""
    with services(request).database.read() as conn:
        draft = settings.get(conn, DRAFT)
    if draft:
        return Connection.from_saved(draft["connection"]) if "connection" in draft else None
    chosen = services(request).library.chosen()
    return chosen and chosen.connection


# From Settings


@takes_form
def change(request: Request, form: FormData) -> Response:
    """Starts from the connection in use, and not from a change that was left halfway, which
    may be of another account."""
    try:
        with services(request).database.write() as conn:
            services(request).access.confirm(conn, request.state.session)
            settings.remove(conn, DRAFT)
    except Refused:
        return RedirectResponse(START, 303)
    return RedirectResponse(LIBRARY if form.get("change") == "library" else SERVER, 303)


def test(request: Request) -> Response:
    """Tests the connection in use."""
    chosen = services(request).library.chosen()
    if not chosen:
        return RedirectResponse(START, 303)
    media_server = services(request).media_server
    try:
        connection = media_server.reconnect(chosen.connection)
        libraries = media_server.music_libraries(connection)
    except MediaServerError as error:
        return connections_page(request, media_server_problem=error)
    if chosen.library.id not in {library.id for library in libraries}:
        problem = (
            f"{connection.server_name} answers, but the music library {chosen.library.name} "
            "is gone. Choose another one."
        )
        return connections_page(request, media_server_problem=problem)
    # What failed before gets another chance.
    services(request).library.read_in_background()
    services(request).playlists.go_on()
    return works("media-server")


routes = [
    Route(START, show_sign_in),
    Route(f"{START}/sign-in", start_sign_in, methods=["POST"]),
    Route(f"{START}/sign-in", check_sign_in),
    Route(SERVER, show_servers),
    Route(SERVER, choose_server, methods=["POST"]),
    Route(LIBRARY, show_libraries),
    Route(LIBRARY, choose_library, methods=["POST"]),
    Route(f"{CONNECTIONS}/media-server", test, methods=["POST"]),
    Route(f"{CONNECTIONS}/media-server/change", change, methods=["POST"]),
]
