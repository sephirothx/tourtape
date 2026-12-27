"""What each check did, the album requests, starting a check, and when the daily one runs."""

import re
from datetime import time
from hashlib import sha256
from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape.albums import AlbumRequest
from tourtape.pages import SidebarEntry, render, services, takes_form

ACTIVITY = "/activity"
CHECK_TIME = "/settings/check"

sidebar = SidebarEntry("Activity", ACTIVITY, icon="activity", position=40)


def show(request: Request) -> Response:
    return render(request, "activity.html", **_activity(request))


def show_part(request: Request) -> Response:
    """The changing part of the page. The page asks for it again and again."""
    context = _activity(request)
    if request.query_params.get("seen") == context["version"]:
        return Response(status_code=204)  # Nothing new, so the page is left as it is.
    return render(request, "activity_part.html", **context)


def check_now(request: Request) -> Response:
    services(request).checks.start()
    return RedirectResponse(ACTIVITY, 303)


def _activity(request: Request) -> dict[str, Any]:
    checks = services(request).checks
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
        "next_at": checks.next_at(),
        "zone": checks.time_zone,
    }
    return {**shown, "version": sha256(repr(shown).encode()).hexdigest()[:16]}


# The time of the daily check. This is a page of its own until there are Settings.


def show_time(request: Request) -> Response:
    return _time_page(request)


@takes_form
def choose_time(request: Request, form: FormData) -> Response:
    chosen = str(form.get("time", ""))
    if not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", chosen):
        return _time_page(request, "Type a time between 00:00 and 23:59.")
    services(request).checks.choose_time(time.fromisoformat(chosen))
    return RedirectResponse(ACTIVITY, 303)


def _time_page(request: Request, problem: str | None = None) -> Response:
    checks = services(request).checks
    return render(
        request,
        "check_time.html",
        422 if problem else 200,
        problem=problem,
        time=checks.daily_time().isoformat("minutes"),
        zone=checks.time_zone,
    )


routes = [
    Route(ACTIVITY, show),
    Route(f"{ACTIVITY}/part", show_part),
    Route(f"{ACTIVITY}/check", check_now, methods=["POST"]),
    Route(CHECK_TIME, show_time),
    Route(CHECK_TIME, choose_time, methods=["POST"]),
]
