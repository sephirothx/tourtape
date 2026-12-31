"""Settings: the frame around its tabs, the search, and the tabs that are small.

Connections is in connections.py and Security in sign_in.py.
"""

import re
import sqlite3
from collections.abc import Mapping
from dataclasses import replace
from datetime import time
from typing import Any

from starlette.datastructures import FormData
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from tourtape import __version__, look, playlist_choices, song_choices
from tourtape.pages import SidebarEntry, log_changed, render, services, takes_form
from tourtape.releases import notes_url
from tourtape.schedule import Schedule
from tourtape.setting_list import TABS, find, settings_for

SETTINGS = "/settings"
PLAYLISTS = f"{SETTINGS}/playlists"
LOOK = f"{SETTINGS}/look"
YOUR_CHOICES = f"{SETTINGS}/your-choices"
MISSING_SONGS = f"{SETTINGS}/missing-songs"
SCHEDULE = f"{SETTINGS}/schedule"
ABOUT = f"{SETTINGS}/about"

# Connecting the media server again takes several pages, which are those of the setup wizard.
sidebar = SidebarEntry(
    "Settings", SETTINGS, icon="settings", position=50, also=("/setup/media-server",)
)


def render_tab(request: Request, tab: str, *, status: int = 200, **context: Any) -> Response:
    template = f"settings/{tab}.html"
    return render(request, template, status, tabs=TABS, tab=tab, search="", **context)


def show(_: Request) -> Response:
    return RedirectResponse(f"{SETTINGS}/{next(iter(TABS))}", 303)


def search(request: Request) -> Response:
    wanted = request.query_params.get("search", "").strip()
    is_part = "hx-request" in request.headers  # Shown above the open tab, which stays there.
    if not wanted:
        return Response("") if is_part else show(request)
    found = find(settings_for(services(request).media_server.name).values(), wanted)
    template = "settings/results.html" if is_part else "settings/search.html"
    return render(request, template, tabs=TABS, tab=None, search=wanted, found=found)


# Playlists, and how pages look


def show_playlists(request: Request) -> Response:
    with services(request).database.read() as conn:
        chosen, name = playlist_choices.chosen(conn), playlist_choices.name(conn)
    saved = "saved" in request.query_params
    return _playlists_tab(request, chosen=chosen, name=name, saved=saved)


def _playlists_tab(request: Request, **context: Any) -> Response:
    longest_name = playlist_choices.LONGEST_NAME
    return render_tab(request, "playlists", longest_name=longest_name, **context)


@takes_form
def choose_playlists(request: Request, form: FormData) -> Response:
    """Saves everything or, if the name doesn't work, nothing."""
    library, playlists = services(request).library, services(request).playlists
    with services(request).database.write() as conn:
        before = _playlist_settings(conn)
        name = str(form.get(playlist_choices.NAME, playlist_choices.name(conn)))
        problem = playlist_choices.problem_with(name)
        if not problem:
            playlist_choices.choose_name(conn, name)
            playlist_choices.choose(conn, form)
        chosen = playlist_choices.chosen(conn)
        changed = [id for id, value in _playlist_settings(conn).items() if value != before[id]]
        if set(changed) & chosen.keys() - {"better-matches"}:
            library.ask(conn)
            playlists.ask(conn)
        elif "better-matches" in changed:  # This is only about songs with a chosen track.
            for mbid in song_choices.with_track(conn):
                playlists.ask(conn, mbid)
    if problem:
        entered = {id: str(form.get(id, value)) for id, value in chosen.items()}
        return _playlists_tab(request, status=422, problem=problem, chosen=entered, name=name)
    log_changed(request, *changed)
    playlists.go_on()
    return RedirectResponse(f"{PLAYLISTS}?saved", 303)


def _playlist_settings(conn: sqlite3.Connection) -> dict[str, str]:
    return {**playlist_choices.chosen(conn), playlist_choices.NAME: playlist_choices.name(conn)}


@takes_form
def choose_look(request: Request, form: FormData) -> Response:
    with services(request).database.write() as conn:
        before = look.chosen(conn)
        look.choose(conn, form)
        changed = [name for name, value in look.chosen(conn).items() if value != before[name]]
    log_changed(request, *(look.SETTINGS[name] for name in changed))
    back = str(form.get("back", ""))
    # Only to a page of Tourtape. Browsers read "//" and "/\" as the start of another site.
    if not back.startswith("/") or back[1:2] in ("/", "\\"):
        back = "/"
    return RedirectResponse(back, 303)


# Your choices, which are changed on the page of each song (see song.py)


def show_your_choices(request: Request) -> Response:
    with services(request).database.read() as conn:
        choices = song_choices.everyones(conn)
    return render_tab(
        request,
        "your-choices",
        chosen=[choice for choice in choices if not choice.ignored],
        ignored=[choice for choice in choices if choice.ignored],
    )


# Missing songs


def show_missing_songs(request: Request) -> Response:
    lidarr = services(request).lidarr
    with services(request).database.read() as conn:
        connected, asks = lidarr.connection(conn) is not None, lidarr.asks(conn)
    return render_tab(
        request,
        "missing-songs",
        connected=connected,
        mode="ask" if asks else "off",
        saved="saved" in request.query_params,
    )


@takes_form
def choose_mode(request: Request, form: FormData) -> Response:
    if form.get("mode") not in ("ask", "off"):
        return RedirectResponse(MISSING_SONGS, 303)
    with services(request).database.write() as conn:
        before = services(request).lidarr.asks(conn)
        services(request).albums.turn(conn, on=form["mode"] == "ask")
    if before != (form["mode"] == "ask"):
        log_changed(request, "lidarr-mode")
    services(request).albums.go_on()
    return RedirectResponse(f"{MISSING_SONGS}?saved", 303)


# Schedule


def show_schedule(request: Request) -> Response:
    schedule = services(request).checks.schedule()
    chosen = {
        "checks": "on" if schedule.on else "off",
        "every": str(schedule.every),
        "unit": "weeks" if schedule.weeks else "days",
        "weekday": str(schedule.weekday),
        "time": schedule.at.isoformat("minutes"),
    }
    return _schedule_tab(request, chosen, saved="saved" in request.query_params)


def _schedule_tab(request: Request, chosen: Mapping[str, Any], **context: Any) -> Response:
    checks = services(request).checks
    return render_tab(
        request,
        "schedule",
        chosen=chosen,
        next_at=checks.next_at(),
        zone=checks.time_zone,
        **context,
    )


def _log_schedule(request: Request, before: Schedule, now: Schedule) -> None:
    changed = []
    if now.on != before.on:
        changed.append("scheduled-checks")
    rhythm = replace(now, on=before.on, at=before.at)
    if not rhythm.is_like(before):
        changed.append("check-interval")
    if now.at != before.at:
        changed.append("check-time")
    log_changed(request, *changed)


@takes_form
def choose_schedule(request: Request, form: FormData) -> Response:
    checks = services(request).checks
    before = checks.schedule()
    every, at = str(form.get("every", "")), str(form.get("time", ""))
    problem = None
    if form.get("checks") == "off":  # The other fields are hidden then, and stay as they were.
        checks.choose(replace(checks.schedule(), on=False))
    elif not re.fullmatch(r"0?[1-9]|[1-9][0-9]", every):
        problem = "Type a whole number from 1 to 99."
    elif not re.fullmatch(r"([01][0-9]|2[0-3]):[0-5][0-9]", at):
        problem = "Type a time between 00:00 and 23:59."
    elif (
        form.get("checks") != "on"
        or form.get("unit") not in ("days", "weeks")
        or form.get("weekday") not in map(str, range(7))
    ):
        problem = "Choose one of the options."
    else:
        weeks, weekday = form["unit"] == "weeks", int(form["weekday"])
        checks.choose(Schedule(True, int(every), weeks, weekday, time.fromisoformat(at)))
    if problem:
        return _schedule_tab(request, form, status=422, problem=problem)
    _log_schedule(request, before, checks.schedule())
    return RedirectResponse(f"{SCHEDULE}?saved", 303)


# About


def show_about(request: Request) -> Response:
    releases = services(request).releases
    with services(request).database.read() as conn:
        looks, failed = releases.looks(conn), releases.failed(conn)
        newer = releases.newer(conn)
    return render_tab(
        request,
        "about",
        installed=__version__,
        commit=releases.commit[:7],
        notes_url=notes_url(__version__),
        newer_url=notes_url(newer) if newer else None,
        looks=looks,
        failed=failed,
        saved="saved" in request.query_params,
    )


@takes_form
def choose_new_versions(request: Request, form: FormData) -> Response:
    if form.get("look") not in ("on", "off"):
        return RedirectResponse(ABOUT, 303)
    releases, on = services(request).releases, form["look"] == "on"
    with services(request).database.write() as conn:
        before = releases.looks(conn)
        releases.turn(conn, on=on)
    if on != before:
        log_changed(request, "new-versions")
    if on:
        releases.look()  # The page waits for GitHub, so that it can say what was found.
        services(request).checks.go_on()
    return RedirectResponse(f"{ABOUT}?saved", 303)


routes = [
    Route(SETTINGS, show),
    Route(f"{SETTINGS}/search", search),
    Route(PLAYLISTS, show_playlists),
    Route(PLAYLISTS, choose_playlists, methods=["POST"]),
    Route(LOOK, choose_look, methods=["POST"]),
    Route(YOUR_CHOICES, show_your_choices),
    Route(MISSING_SONGS, show_missing_songs),
    Route(MISSING_SONGS, choose_mode, methods=["POST"]),
    Route(SCHEDULE, show_schedule),
    Route(SCHEDULE, choose_schedule, methods=["POST"]),
    Route(ABOUT, show_about),
    Route(ABOUT, choose_new_versions, methods=["POST"]),
]
