"""The web pages. Each module in this folder is found by itself, so adding a page is adding a file.

A module sets `routes`, and `sidebar` if the page has an entry there.
"""

import importlib
import logging
import pkgutil
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import cache, wraps
from hashlib import sha256
from pathlib import Path
from typing import Any

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import BaseRoute
from starlette.templating import Jinja2Templates

from tourtape import cookies, look
from tourtape.access import SESSION_TIME
from tourtape.missing import tally
from tourtape.security import SESSION_COOKIE
from tourtape.services import Services
from tourtape.setting_list import settings_for
from tourtape.setup import reached

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Part:
    """A page of a sidebar entry that has several."""

    label: str
    path: str

    def holds(self, path: str) -> bool:
        return path == self.path or path.startswith(f"{self.path}/")


@dataclass(frozen=True)
class SidebarEntry:
    label: str
    path: str
    icon: str  # A file in templates/icons, without .svg.
    # Artists 10, Tours 20, To do 30, Activity 40, Settings 50, Logs 60
    position: int
    also: tuple[str, ...] = ()  # Other paths that belong to it.
    parts: tuple[Part, ...] = ()  # Shown below it while one of its pages is open.

    def holds(self, path: str) -> bool:
        return any(path == own or path.startswith(f"{own}/") for own in (self.path, *self.also))


def discover() -> tuple[list[BaseRoute], list[SidebarEntry]]:
    modules = [
        importlib.import_module(f"{__name__}.{module.name}")
        for module in pkgutil.iter_modules(__path__)
    ]
    routes = [route for module in modules for route in module.routes]
    sidebar = [module.sidebar for module in modules if hasattr(module, "sidebar")]
    return routes, sorted(sidebar, key=lambda entry: entry.position)


def services(request: Request) -> Services:
    return request.app.state.services


def _shared_context(request: Request) -> dict[str, Any]:
    signed_in = request.state.session is not None
    releases = services(request).releases
    with services(request).database.read() as conn:
        chosen = look.chosen(conn)
        missing_tally = tally(conn) if signed_in else None
        newer = releases.newer(conn) if signed_in else None
        unfinished = signed_in and reached(conn) is not None
    media_server_name = services(request).media_server.name
    return {
        "look": chosen,
        "sidebar": request.app.state.sidebar,
        "media_server_name": media_server_name,
        "settings": settings_for(media_server_name),
        "setup_unfinished": unfinished,
        "signed_in": signed_in,
        "installed": releases if signed_in else None,  # Nobody else may see the version.
        "newer_version": newer,
        "missing_tally": missing_tally,  # None if signed out: nobody else may see it.
    }


_templates = Jinja2Templates(
    directory=Path(__file__).parent.parent / "templates", context_processors=[_shared_context]
)


@cache
def _static(name: str) -> str:
    """The address of a style sheet or script. It changes with the content, as browsers keep files
    for a while without asking, and an update would show new pages with old styles."""
    content = (Path(__file__).parent.parent / "static" / name).read_bytes()
    return f"/static/{name}?{sha256(content).hexdigest()[:16]}"


_templates.env.globals["static"] = _static


def render(request: Request, template: str, status_code: int = 200, **context: Any) -> Response:
    return _templates.TemplateResponse(request, template, context, status_code=status_code)


def with_version(shown: dict[str, Any]) -> dict[str, Any]:
    """What a page shows, with a version that changes whenever any of it does."""
    return {**shown, "version": sha256(repr(shown).encode()).hexdigest()[:16]}


def render_part(request: Request, template: str, context: dict[str, Any]) -> Response:
    """The changing part of a page, which asks for it again and again. `context` comes from
    `with_version`."""
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, template, **context)


def log_changed(request: Request, *ids: str) -> None:
    """Notes in the log which settings the user changed. Never what they are now, as it can be
    a key. Call it once the change is committed."""
    known = settings_for(services(request).media_server.name)
    for id in ids:
        log.info("The setting %s, %s, was changed", known[id].label, known[id].place)


def in_setup(request: Request) -> bool:
    """Whether this is a page of the setup wizard. Some forms are there and in Settings."""
    return request.url.path.startswith("/setup/")


def not_found(request: Request, message: str) -> Response:
    return render(request, "not_found.html", 404, message=message)


def keep_session(response: Response, key: str, *, https: bool) -> None:
    """Signs the browser in: hands it the key of its new session."""
    cookies.put(response, SESSION_COOKIE, key, SESSION_TIME, https=https)


def takes_form(
    page: Callable[[Request, FormData], Response],
) -> Callable[[Request], Awaitable[Response]]:
    """For a page that reads a submitted form. Pages are plain functions, run in threads."""

    @wraps(page)
    async def endpoint(request: Request) -> Response:
        return await run_in_threadpool(page, request, await request.form())

    return endpoint
