"""The newest log entries, without keys and tokens."""

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from tourtape.pages import SidebarEntry, render, services

sidebar = SidebarEntry("Logs", "/logs", icon="logs", position=60)


def show(request: Request) -> Response:
    return render(
        request,
        "logs.html",
        entries=services(request).logs.newest_first(),
        zone=services(request).checks.time_zone,
    )


routes = [Route("/logs", show)]
