"""The Connections tab of Settings: the media server, setlist.fm and Lidarr on one page.

The module of each connection has its handlers. They come back here to show how it went.
"""

from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.media_server import SignInNeeded
from tourtape.pages import services
from tourtape.pages.settings import render_tab

CONNECTIONS = "/settings/connections"


def show(request: Request) -> Response:
    return connections_page(request)


def works(connection: str) -> Response:
    """Leads back to a connection that just passed its test, and says so there."""
    return RedirectResponse(f"{CONNECTIONS}?works={connection}#{connection}", 303)


def connections_page(
    request: Request,
    *,
    media_server_problem: Exception | str | None = None,
    setlistfm_problem: str | None = None,
    lidarr_problem: str | None = None,
    lidarr_typed: str | None = None,
) -> Response:
    problem = media_server_problem or setlistfm_problem or lidarr_problem
    return render_tab(
        request,
        "connections",
        status=422 if problem else 200,
        works=None if problem else request.query_params.get("works"),
        media_server={
            "chosen": services(request).library.chosen(),
            "problem": media_server_problem and str(media_server_problem),
            "sign_in_needed": isinstance(media_server_problem, SignInNeeded),
        },
        setlistfm=setlistfm_context(request, setlistfm_problem),
        lidarr=lidarr_context(request, lidarr_problem, lidarr_typed),
    )


def setlistfm_context(request: Request, problem: str | None = None) -> dict[str, Any]:
    setlistfm = services(request).setlistfm
    return {
        "problem": problem,
        "connected": setlistfm.key() is not None,
        "untested": setlistfm.new_key() is not None,
        "requests_today": setlistfm.requests_today(),
        "requests_a_day": setlistfm.requests_a_day,
    }


def lidarr_context(
    request: Request, problem: str | None = None, typed: str | None = None
) -> dict[str, Any]:
    lidarr = services(request).lidarr
    with services(request).database.read() as conn:
        connection, untested = lidarr.connection(conn), lidarr.new_connection(conn)
    shown = untested or connection
    return {
        "problem": problem,
        "connected": connection is not None,
        "in_use": connection and connection.address,
        "untested": untested is not None,
        "address": typed if typed is not None else shown.address if shown else "",
    }


def back_to_tab(_: Request) -> Response:
    """For an address that only takes forms, if it is opened again after a form had a problem."""
    return RedirectResponse(CONNECTIONS, 303)


routes = [
    Route(CONNECTIONS, show),
    *(Route(f"{CONNECTIONS}/{form}", back_to_tab) for form in ("media-server", "setlistfm")),
    Route(f"{CONNECTIONS}/setlistfm/test", back_to_tab),
    Route(f"{CONNECTIONS}/lidarr", back_to_tab),
]
