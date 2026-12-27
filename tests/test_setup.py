"""The setup wizard, from the first visit to the first check."""

import shutil
from pathlib import Path

import pytest

from tests.harness import ROOT
from tests.steps import (
    CONNECTIONS,
    LIDARR_SETUP,
    SETLISTFM_SETUP,
    SETUP,
    WELCOME,
    activity,
    choose_method,
    connect_lidarr,
    connect_plex,
    ended_check,
    enter_key,
    finish_setup,
    next_step,
    sign_in_to_plex,
    sign_in_with_password,
    sign_in_with_plex,
    start_sign_in,
)

SIGN_IN_STEP = "/setup/sign-in"
ARTISTS_STEP = "/setup/artists"
PASSWORD = "a made-up password"


@pytest.fixture
def band(plex, setlistfm):
    band = plex.add_artist("Sample Band")
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    return band


def step(page) -> str:
    return page.one(".wizard-header p").get_text(strip=True)


def back(browser, page):
    return browser.open(page.one("#back")["href"])


def test_a_new_user_goes_from_the_first_visit_to_the_first_playlist(
    browser, plex_tv, plex, setlistfm, lidarr, band
):
    page = browser.open("/")
    assert (page.path, step(page)) == (WELCOME, "Step 1 of 6")
    assert page.all("nav") == []

    page = browser.open(page.one("#next")["href"])
    assert (page.path, step(page)) == (SETUP, "Step 2 of 6")
    servers = sign_in_to_plex(browser, plex_tv)
    assert step(servers) == "Step 2 of 6"
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")
    assert step(libraries) == "Step 2 of 6"

    page = browser.submit(libraries, "Use this library", library="1")
    assert (page.path, step(page)) == (SETLISTFM_SETUP, "Step 3 of 6")
    page = browser.submit(page, "Test and save the key", key="made-up-key")
    assert "Connected" in page.text

    page = next_step(browser, page)
    assert (page.path, step(page)) == (LIDARR_SETUP, "Step 4 of 6")
    page = connect_lidarr(browser, lidarr, place=LIDARR_SETUP)
    assert "Connected" in page.text

    page = next_step(browser, page)
    assert (page.path, step(page)) == (SIGN_IN_STEP, "Step 5 of 6")
    page = browser.submit(page, "Save", method="either", password=PASSWORD, again=PASSWORD)

    assert (page.path, step(page)) == (ARTISTS_STEP, "Step 6 of 6")
    page = browser.submit(page, "Track Sample Band")
    assert page.path == ARTISTS_STEP
    assert page.one("[role=switch]")["aria-checked"] == "true"

    page = browser.submit(page, "Finish setup")
    assert page.path == "/activity"
    [check] = activity(ended_check(browser))
    assert "Started by you" in check
    assert "Failed" not in check
    assert [playlist.songs for playlist in plex.playlists] == [["One"]]


def test_going_back_keeps_what_was_entered(browser, tourtape, plex_tv, plex, setlistfm, lidarr):
    plex.add_library("3", "Live recordings")
    address = f"localhost:{plex.port}"
    connect_plex(browser, plex_tv, library="3", address=address)
    enter_key(browser, place=SETLISTFM_SETUP)
    next_step(browser, browser.open(SETLISTFM_SETUP))
    connect_lidarr(browser, lidarr, place=LIDARR_SETUP)
    next_step(browser, browser.open(LIDARR_SETUP))
    choose_step = browser.open(SIGN_IN_STEP)
    browser.submit(choose_step, "Save", method="password", password=PASSWORD, again=PASSWORD)
    tourtape.restart()

    page = back(browser, browser.open("/"))
    assert page.path == SIGN_IN_STEP
    assert page.one("[name=method][checked]")["value"] == "password"
    assert "A password is saved" in page.text
    assert next_step(browser, page).path == ARTISTS_STEP  # Without typing it again.

    page = back(browser, page)
    assert page.path == LIDARR_SETUP
    assert page.one("[name=address]")["value"] == lidarr.address
    assert "Both are saved" in page.text

    page = back(browser, page)
    assert page.path == SETLISTFM_SETUP
    assert "it is saved" in page.text

    page = back(browser, page)
    assert page.path == f"{SETUP}/library"
    assert page.one("[name=library][checked]")["value"] == "3"
    page = back(browser, page)
    assert page.path == f"{SETUP}/server"
    assert page.one("[name=server][checked]")["value"] == "sample-machine-1"
    assert address in page.one("[name=address]")["value"]
    page = back(browser, page)
    assert (page.path, "Sample User" in page.text) == (SETUP, True)
    assert next_step(browser, page).path == SETLISTFM_SETUP
    assert back(browser, page).path == WELCOME

    seen = "".join(page.response.text for page in browser.pages)
    for secret in ("made-up-key", "made-up-lidarr-key", PASSWORD, "made-up-account-token"):
        assert secret not in seen


def test_what_failed_its_test_is_kept_as_well(browser, plex_tv, plex, setlistfm, lidarr):
    servers = sign_in_to_plex(browser, plex_tv)
    nowhere = "127.0.0.1:1"
    browser.submit(servers, "Connect", server="sample-machine-1", address=nowhere)
    page = browser.open("/")
    assert page.path == f"{SETUP}/server"
    assert page.one("[name=address]")["value"] == nowhere

    libraries = browser.submit(page, "Connect", address="")
    browser.submit(libraries, "Use this library", library="1")
    next_step(browser, browser.open("/"), "Go on without a key")
    lidarr.outage = "down"
    connect_lidarr(browser, lidarr, place=LIDARR_SETUP)

    page = browser.open(LIDARR_SETUP)
    assert page.one("[name=address]")["value"] == lidarr.address
    assert "aren't in use yet" in page.text
    assert "Connected" not in page.text
    lidarr.outage = None
    assert "Connected" in browser.submit(page, "Test and save Lidarr").text
    assert all("made-up-lidarr-key" not in page.response.text for page in browser.pages)


def test_setup_goes_on_after_a_restart(browser, tourtape, plex_tv, plex):
    def reopened() -> str:
        tourtape.restart()
        return browser.open("/").path

    servers = sign_in_to_plex(browser, plex_tv)
    assert reopened() == f"{SETUP}/server"
    # The address of a stopped Tourtape is not the one of the next.
    libraries = browser.submit(browser.open(servers.path), "Connect", server="sample-machine-1")
    assert reopened() == f"{SETUP}/library"
    browser.submit(browser.open(libraries.path), "Use this library", library="1")
    assert reopened() == SETLISTFM_SETUP
    next_step(browser, button="Go on without a key")
    assert reopened() == LIDARR_SETUP
    next_step(browser, button="Skip Lidarr")
    assert reopened() == SIGN_IN_STEP
    browser.submit(browser.open("/"), "Save", method="media_server")
    assert reopened() == ARTISTS_STEP


def test_no_step_can_be_opened_before_its_turn(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)

    for path in (LIDARR_SETUP, SIGN_IN_STEP, ARTISTS_STEP, "/setup/artists/list"):
        assert browser.open(path).path == SETLISTFM_SETUP
    browser.post("/setup/next", step="sign-in")
    browser.post("/setup/next", step="nonsense")
    browser.post("/setup/finish")
    assert browser.open("/").path == SETLISTFM_SETUP


def test_a_key_that_is_refused_at_first_holds_nobody_up(
    browser, plex_tv, plex, setlistfm, clock, band
):
    connect_plex(browser, plex_tv)
    page = enter_key(browser, "brand-new-key", SETLISTFM_SETUP)
    assert "about a minute" in page.one(".problem").get_text()

    page = next_step(browser, page, "Go on for now")
    page = next_step(browser, page, "Skip Lidarr")
    page = browser.submit(page, "Save", method="media_server")
    assert "isn't in use yet" in page.text

    setlistfm.keys.add("brand-new-key")
    clock.advance(minutes=1)
    page = browser.submit(page, "Test the key again")
    assert (page.path, "Connected" in page.text) == (SETLISTFM_SETUP, True)
    assert "isn't in use yet" not in browser.open(ARTISTS_STEP).text
    assert all("brand-new-key" not in page.response.text for page in browser.pages)


def test_setup_can_be_finished_without_a_key_and_without_artists(browser, plex_tv, plex):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)

    page = finish_setup(browser)

    assert page.path == "/artists"
    assert "needs a setlist.fm key" in page.text
    assert "No checks yet" in browser.open("/activity").text


def test_setup_can_be_finished_while_the_services_are_down(
    browser, plex_tv, plex, setlistfm, lidarr
):
    connect_plex(browser, plex_tv)
    plex_tv.outage = plex.outage = setlistfm.outage = lidarr.outage = "down"

    enter_key(browser, place=SETLISTFM_SETUP)
    assert back(browser, browser.open(SETLISTFM_SETUP)).form("Next")
    next_step(browser, button="Go on for now")
    page = next_step(browser, button="Skip Lidarr")
    page = browser.submit(page, "Save", method="password", password=PASSWORD, again=PASSWORD)

    assert browser.submit(page, "Finish setup").path == "/artists"


def test_other_pages_work_before_setup_is_finished_and_say_so(browser, plex_tv, plex):
    sign_in_to_plex(browser, plex_tv)
    # Without a music library there is nothing to see yet.
    for path in ("/artists", "/activity", "/settings/schedule", "/a-new-page"):
        assert browser.open(path).path == f"{SETUP}/server"

    page = connect_plex(browser, plex_tv)
    assert page.path == "/artists"
    for path in ("/artists", "/activity", CONNECTIONS):
        page = browser.open(path)
        assert page.path == path
        assert browser.open(page.one(".unfinished a")["href"]).path == SETLISTFM_SETUP

    finish_setup(browser)
    assert browser.open("/artists").all(".unfinished") == []


def test_setup_can_go_on_in_a_second_browser(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    next_step(browser, button="Go on without a key")

    assert other_browser.open(LIDARR_SETUP).path == "/sign-in"
    page = sign_in_with_plex(other_browser, plex_tv)
    assert page.path == LIDARR_SETUP

    # Once the first browser chooses a method, the second has to sign in with it.
    page = next_step(other_browser, page, "Skip Lidarr")
    browser.submit(page, "Save", method="password", password=PASSWORD, again=PASSWORD)
    assert other_browser.open("/").path == "/sign-in"
    assert sign_in_with_password(other_browser, PASSWORD).path == ARTISTS_STEP


def test_once_finished_the_wizard_leads_to_settings_and_needs_a_session(
    browser, other_browser, plex_tv, plex, setlistfm
):
    connect_plex(browser, plex_tv)
    stale = browser.open(SETLISTFM_SETUP)
    finish_setup(browser)

    places = {
        WELCOME: "/artists",
        SETLISTFM_SETUP: CONNECTIONS,
        LIDARR_SETUP: CONNECTIONS,
        SIGN_IN_STEP: "/settings/security",
        ARTISTS_STEP: "/artists",
    }
    for path, afterwards in places.items():
        assert browser.open(path).path == afterwards
        assert other_browser.open(path).path == "/sign-in"
    for path in (SETUP, f"{SETUP}/server", f"{SETUP}/library", f"{ARTISTS_STEP}/list"):
        assert other_browser.open(path).path == "/sign-in"
    for path in (
        "/setup/next",
        "/setup/finish",
        SETLISTFM_SETUP,
        f"{SETLISTFM_SETUP}/test",
        LIDARR_SETUP,
        SIGN_IN_STEP,
        f"{SETUP}/sign-in",
        f"{SETUP}/server",
        f"{SETUP}/library",
    ):
        assert other_browser.post(path).path == "/sign-in"
    # A page of the wizard that stayed open changes nothing any more.
    browser.submit(stale, "Test and save the key", key="made-up-key")
    assert setlistfm.requests == []
    assert browser.post("/setup/finish").path == "/artists"
    # Only connecting the media server again still uses the pages of its step.
    page = browser.open(SETUP)
    assert page.path == SETUP
    assert page.all("nav.sidebar") and not page.all(".wizard-header")


def test_the_plex_account_can_be_tested_in_the_step(browser, plex_tv, plex, clock):
    """Someone who goes on the next day has to show again that it works."""
    connect_plex(browser, plex_tv)
    next_step(browser, button="Go on without a key")
    next_step(browser, button="Skip Lidarr")
    clock.advance(days=1)
    assert browser.open(SIGN_IN_STEP).all("[name=method][disabled]")

    opened_with = start_sign_in(browser, SIGN_IN_STEP, "Test signing in with Plex")
    assert step(browser.open("/sign-in/media-server")) == "Step 5 of 6"
    plex_tv.approve(opened_with["code"])
    page = browser.open(opened_with["forwardUrl"])

    assert page.path == SIGN_IN_STEP
    assert browser.submit(page, "Save", method="media_server").path == ARTISTS_STEP


def test_a_wrong_password_stays_in_the_step(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    next_step(browser, button="Go on without a key")
    page = next_step(browser, button="Skip Lidarr")

    page = browser.submit(page, "Save", method="password", password="short", again="short")

    assert "at least 8 characters" in page.one(".problem").get_text()
    assert step(page) == "Step 5 of 6"


def test_the_switch_and_the_search_work_in_the_last_step(browser, tourtape, plex_tv, plex):
    for name in ("Sample Band", "Second Band"):
        plex.add_artist(name)
    plex.add_artist("Unknown Band", mbid=None)
    connect_plex(browser, plex_tv)
    next_step(browser, button="Go on without a key")
    next_step(browser, button="Skip Lidarr")
    page = browser.submit(browser.open("/"), "Save", method="media_server")
    assert "Can't be tracked" in page.text

    page = browser.submit(page, "Search", search="second")
    assert page.path == ARTISTS_STEP
    assert "Second Band" in page.text and "Sample Band" not in page.text
    switch = page.form("Track Second Band")
    data = {field["name"]: field["value"] for field in switch.select("input")}
    answer = browser.http.post(
        tourtape.url + switch["hx-post"],
        data={**data, "search": "band"},
        headers={"Origin": tourtape.url, "HX-Request": "true"},
    )

    assert "1 tracked of 3" in answer.text
    assert "/setup/artists/list" in answer.text  # It stays the list of this step.


def test_someone_who_was_set_up_before_there_was_a_wizard_does_not_see_it(
    browser, tourtape, plex_tv, plex, tmp_path
):
    """Connected by an earlier version, and never asked how to sign in."""
    migrations = Path(shutil.copytree(ROOT / "tourtape/migrations", tmp_path / "migrations"))
    (migrations / "012-setup.sql").unlink()
    tourtape.stop()
    shutil.rmtree(tourtape.data_dir)
    tourtape.migrations_dir = migrations
    tourtape.start()
    connect_plex(browser, plex_tv)
    tourtape.migrations_dir = None
    tourtape.restart()

    page = browser.open("/")
    assert page.path == "/artists"
    assert page.all(".unfinished") == []

    browser.submit(page, "Sign out")
    assert sign_in_with_plex(browser, plex_tv).path == "/settings/security"
    assert "Saved" in choose_method(browser, "password", PASSWORD).text
