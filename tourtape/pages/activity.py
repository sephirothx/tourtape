"""What each check did, the album requests, and starting a check."""

from typing import Any

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.albums import AlbumRequest
from tourtape.pages import SidebarEntry, render, render_part, services, with_version

ACTIVITY = "/activity"

sidebar = SidebarEntry("Activity", ACTIVITY, icon="activity", position=40)


def show(request: Request) -> Response:
    return render(request, "activity.html", **_activity(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _activity(request)
    return render_part(request, "activity_part.html", context)


def check_now(request: Request) -> Response:
    services(request).checks.start()
    return RedirectResponse(ACTIVITY, 303)


def _activity(request: Request) -> dict[str, Any]:
    checks = services(request).checks
    key_missing = services(request).setlistfm.key() is None
    trouble = services(request).tracking.trouble()
    with services(request).database.read() as conn:
        requests = services(request).albums.requests(conn)
    done = checks.newest_first()
    shown = {
        "running": next((check for check in done if check.running), None),
        "entries": sorted(
            [*done, *requests],
            key=lambda entry: (
                entry.asked_at if isinstance(entry, AlbumRequest) else entry.started_at
            ),
            reverse=True,
        ),
        "tracked": len(services(request).tracking.statuses()),
        "key_missing": key_missing,
        "key_needed": key_missing or (trouble is not None and trouble.key_needed),
        "next_at": checks.next_at(),
        "zone": checks.time_zone,
    }
    return with_version(shown)


routes = [
    Route(ACTIVITY, show),
    Route(f"{ACTIVITY}/part", show_part),
    Route(f"{ACTIVITY}/check", check_now, methods=["POST"]),
]
