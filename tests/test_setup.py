"""The setup wizard, from the first visit to the first check."""

import shutil
import time
from pathlib import Path
from threading import Thread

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
    page = next_step(browser, page, method="either", password=PASSWORD, again=PASSWORD)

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
    next_step(browser, choose_step, method="password", password=PASSWORD, again=PASSWORD)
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
    assert back(browser, page).path == WELCOME
    # Forward again, as those steps only have the buttons of their forms.
    servers = browser.open(page.one("main a.button.main")["href"])
    libraries = browser.submit(servers, "Connect")
    assert browser.submit(libraries, "Use this library").path == SETLISTFM_SETUP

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
    next_step(browser, browser.open("/"))
    lidarr.outage = "down"
    connect_lidarr(browser, lidarr, place=LIDARR_SETUP)

    page = browser.open(LIDARR_SETUP)
    assert page.one("[name=address]")["value"] == lidarr.address
    assert "aren't in use yet" in page.text
    assert "Connected" not in page.text
    lidarr.outage = None
    assert "Connected" in browser.submit(page, "Test and save Lidarr").text
    assert all("made-up-lidarr-key" not in page.response.text for page in browser.pages)


def test_next_saves_what_was_entered(
    browser, other_browser, plex_tv, plex, setlistfm, lidarr, clock
):
    """On a step that was done before, too. Nothing may be dropped without a word."""
    connect_plex(browser, plex_tv)
    page = next_step(browser, key="made-up-key")
    assert page.path == LIDARR_SETUP
    page = next_step(browser, page, address=lidarr.address, key="made-up-lidarr-key")
    assert page.path == SIGN_IN_STEP
    next_step(browser, page, method="media_server")

    page = next_step(browser, browser.open(SIGN_IN_STEP), method="either")
    assert (page.path, page.status) == (SIGN_IN_STEP, 422)
    page = next_step(browser, page, method="either", password=PASSWORD, again=PASSWORD)
    assert page.path == ARTISTS_STEP

    assert sign_in_with_password(other_browser, PASSWORD).path == ARTISTS_STEP
    assert "Connected" in browser.open(SETLISTFM_SETUP).text
    assert "Connected" in browser.open(LIDARR_SETUP).text


def test_next_without_a_change_keeps_everything(browser, other_browser, plex_tv, plex, setlistfm):
    connect_plex(browser, plex_tv)
    next_step(browser, key="made-up-key")
    next_step(browser)
    next_step(browser, method="either", password=PASSWORD, again=PASSWORD)
    sign_in_with_password(other_browser, PASSWORD)
    asked = len(setlistfm.requests)

    for path in (SETLISTFM_SETUP, LIDARR_SETUP, SIGN_IN_STEP):
        page = next_step(browser, browser.open(path))
    assert page.path == ARTISTS_STEP

    assert len(setlistfm.requests) == asked
    assert other_browser.open("/artists").path == "/artists"  # Still signed in.
    assert "Connected" in browser.open(SETLISTFM_SETUP).text


def test_next_stays_on_a_step_whose_input_does_not_work(browser, plex_tv, plex, setlistfm, lidarr):
    connect_plex(browser, plex_tv)
    page = next_step(browser, key="refused-key")
    assert page.path == SETLISTFM_SETUP
    assert "refused this key" in page.one(".problem").get_text()
    page = next_step(browser, page)  # It is kept aside, so nothing is lost now.
    assert page.path == LIDARR_SETUP

    page = next_step(browser, page, address=lidarr.address)
    assert "enter the key" in page.one(".problem").get_text()
    assert page.one("[name=address]")["value"] == lidarr.address
    lidarr.outage = "down"
    page = next_step(browser, page, key="made-up-lidarr-key")
    assert "can't reach" in page.one(".problem").get_text()
    assert next_step(browser, page).path == SIGN_IN_STEP

    page = next_step(browser, browser.open(LIDARR_SETUP), address="not an address")
    assert page.path == LIDARR_SETUP
    assert next_step(browser, page, address="").path == SIGN_IN_STEP


@pytest.mark.parametrize("form", ["{address}/", "{host}", " {host}/ "])
def test_next_goes_on_while_lidarr_is_down_however_the_address_was_typed(
    browser, plex_tv, plex, lidarr, form
):
    connect_plex(browser, plex_tv)
    next_step(browser)
    lidarr.outage = "down"
    typed = form.format(address=lidarr.address, host=lidarr.address.removeprefix("http://"))

    page = next_step(browser, address=typed, key="made-up-lidarr-key")
    assert "can't reach" in page.one(".problem").get_text()
    assert next_step(browser, page).path == SIGN_IN_STEP

    # The same address once more is no change either.
    page = next_step(browser, browser.open(LIDARR_SETUP), address=typed)
    assert page.path == SIGN_IN_STEP


def test_next_goes_back_to_the_lidarr_in_use_while_it_is_down(browser, plex_tv, plex, lidarr):
    connect_plex(browser, plex_tv)
    next_step(browser)
    connect_lidarr(browser, lidarr, place=LIDARR_SETUP)
    page = connect_lidarr(browser, lidarr, "127.0.0.1:1", place=LIDARR_SETUP)
    assert "can't reach" in page.one(".problem").get_text()
    lidarr.outage = "down"

    assert next_step(browser, page, address=lidarr.address).path == SIGN_IN_STEP

    page = browser.open(LIDARR_SETUP)
    assert page.one("[name=address]")["value"] == lidarr.address
    assert "Discard" not in page.text


@pytest.mark.parametrize("key", [" refused-key ", "two words"])
def test_next_goes_on_after_any_key_that_failed(browser, plex_tv, plex, setlistfm, key):
    connect_plex(browser, plex_tv)

    page = next_step(browser, key=key)

    assert page.one(".problem")
    assert next_step(browser, page).path == LIDARR_SETUP


def test_a_password_that_was_refused_holds_nobody_up(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    next_step(browser)
    next_step(browser)
    page = next_step(browser, method="password", password="short", again="short")
    page = next_step(browser, page, method="media_server")
    assert page.path == ARTISTS_STEP

    page = next_step(browser, browser.open(SIGN_IN_STEP), method="either", password="short")
    assert page.path == SIGN_IN_STEP
    assert next_step(browser, page, method="media_server").path == ARTISTS_STEP


def test_the_media_server_steps_have_one_way_on_that_drops_nothing(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    for path in (SETUP, f"{SETUP}/server", f"{SETUP}/library"):
        assert browser.open(path).all("#next") == []

    # Someone who can't connect now still gets back to where they were.
    page = browser.open(f"{SETUP}/server")
    page = browser.submit(page, "Connect", address="127.0.0.1:1")
    page = browser.submit(page, "Go on without this change")
    assert page.path == SETLISTFM_SETUP
    plex_tv.outage = plex.outage = "down"
    for path in (f"{SETUP}/server", f"{SETUP}/library"):
        assert browser.open(path).all("#next")


def test_the_wizard_says_when_a_step_can_wait(browser, plex_tv, plex, setlistfm):
    connect_plex(browser, plex_tv)
    page = browser.open(SETLISTFM_SETUP)
    assert "No key yet?" in page.text
    assert "have to wait" not in page.text

    page = enter_key(browser, "refused-key", SETLISTFM_SETUP)
    assert "No key yet?" not in page.text
    assert "You don't have to wait" in page.text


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
    next_step(browser)
    assert reopened() == LIDARR_SETUP
    next_step(browser)
    assert reopened() == SIGN_IN_STEP
    next_step(browser, browser.open("/"), method="media_server")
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

    page = next_step(browser, page)
    page = next_step(browser, page)
    page = next_step(browser, page, method="media_server")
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
    next_step(browser)
    page = next_step(browser)
    page = next_step(browser, page, method="password", password=PASSWORD, again=PASSWORD)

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
    next_step(browser)

    assert other_browser.open(LIDARR_SETUP).path == "/sign-in"
    page = sign_in_with_plex(other_browser, plex_tv)
    assert page.path == LIDARR_SETUP

    # Once the first browser chooses a method, the second has to sign in with it.
    page = next_step(other_browser, page)
    next_step(browser, page, method="password", password=PASSWORD, again=PASSWORD)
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


def test_a_page_that_stayed_open_leaves_the_wizard_once_it_is_finished(browser, plex_tv, plex):
    """htmx would otherwise put the whole next page inside the list."""
    connect_plex(browser, plex_tv)
    finish_setup(browser)

    answer = browser.http.get(
        f"{browser.app.url}/setup/artists/list", headers={"HX-Request": "true"}
    )

    assert answer.headers["HX-Redirect"] == "/artists"
    assert answer.text == ""


@pytest.mark.parametrize("step", [SETLISTFM_SETUP, LIDARR_SETUP])
def test_a_test_that_fails_after_setup_was_finished_elsewhere_says_so_in_settings(
    browser, other_browser, tourtape, plex_tv, plex, setlistfm, lidarr, step
):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    connect_plex(browser, plex_tv)
    next_step(browser)
    next_step(browser)
    next_step(browser, method="media_server")
    sign_in_with_plex(other_browser, plex_tv)
    if step == SETLISTFM_SETUP:
        service, fields = setlistfm, {"key": "refused-key"}
    else:
        service, fields = lidarr, {"address": lidarr.address, "key": "refused-key"}
    page = browser.open(step)
    service.gate.clear()
    slow = Thread(target=next_step, args=[browser, page], kwargs=fields, daemon=True)
    slow.start()
    deadline = time.monotonic() + 8
    while not service.requests:
        assert time.monotonic() < deadline
        time.sleep(0.01)

    other_browser.post("/setup/finish")
    service.gate.set()
    slow.join(8)

    page = browser.pages[-1]
    assert page.status == 422
    assert "refused this key" in page.one(".problem").get_text()
    assert page.one(".tabs [aria-current=page]").get_text() == "Connections"


def test_the_plex_account_can_be_tested_in_the_step(browser, plex_tv, plex, clock):
    """Someone who goes on the next day has to show again that it works."""
    connect_plex(browser, plex_tv)
    next_step(browser)
    next_step(browser)
    clock.advance(days=1)
    assert browser.open(SIGN_IN_STEP).all("[name=method][disabled]")

    opened_with = start_sign_in(browser, SIGN_IN_STEP, "Test signing in with Plex")
    assert step(browser.open("/sign-in/media-server")) == "Step 5 of 6"
    plex_tv.approve(opened_with["code"])
    page = browser.open(opened_with["forwardUrl"])

    assert page.path == SIGN_IN_STEP
    assert next_step(browser, page, method="media_server").path == ARTISTS_STEP


def test_a_wrong_password_stays_in_the_step(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    next_step(browser)
    page = next_step(browser)

    page = next_step(browser, page, method="password", password="short", again="short")

    assert "at least 8 characters" in page.one(".problem").get_text()
    assert step(page) == "Step 5 of 6"


def test_the_switch_and_the_search_work_in_the_last_step(browser, tourtape, plex_tv, plex):
    for name in ("Sample Band", "Second Band"):
        plex.add_artist(name)
    plex.add_artist("Unknown Band", mbid=None)
    connect_plex(browser, plex_tv)
    next_step(browser)
    next_step(browser)
    page = next_step(browser, browser.open("/"), method="media_server")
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
