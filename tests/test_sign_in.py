"""Who gets in, and how."""

import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from urllib.parse import parse_qs, urlsplit

import pytest

from tests.harness import ROOT
from tests.steps import (
    SETUP,
    WELCOME,
    artist_names,
    choose_method,
    connect_plex,
    finish_setup,
    sign_in_to_plex,
    sign_in_with_password,
    sign_in_with_plex,
    start_sign_in,
)

SIGN_IN = "/sign-in"
METHOD = "/settings/security"


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/artists",
        "/artists/list",
        "/pictures/artists/17",
        METHOD,
        "/settings",
        "/settings/connections",
        "/settings/search",
        "/setup",
        "/setup/lidarr",
        "/setup/sign-in",
        "/setup/artists",
        "/setup/artists/list",
        "/tours",
        SETUP,
        f"{SETUP}/sign-in",
        f"{SETUP}/server",
        f"{SETUP}/library",
        "/setup/setlistfm",
        "/artists/00000017-1111-4111-8111-111111111111",
        "/artists/00000017-1111-4111-8111-111111111111/tour",
        # What a later version may add is closed too.
        "/a-new-page",
        "/static/a-new-file.js",
        "/static/%2e%2e/static/style.css",
    ],
)
def test_after_setup_everything_needs_a_session(browser, other_browser, plex_tv, plex, path):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)

    page = other_browser.open(path)

    assert page.path == SIGN_IN
    assert "Sample" not in page.text


@pytest.mark.parametrize(
    "path",
    [
        METHOD,
        "/settings/look",
        "/sign-out",
        "/setup/setlistfm",
        "/setup/lidarr",
        "/setup/sign-in",
        "/setup/next",
        "/setup/finish",
        "/settings/connections/media-server",
        "/settings/connections/setlistfm",
        "/settings/connections/media-server/change",
        "/settings/connections/lidarr",
        "/settings/missing-songs",
        "/settings/schedule",
        "/artists/00000017-1111-4111-8111-111111111111/tracking",
        "/a-new-action",
        f"{SETUP}/sign-in",
        f"{SETUP}/server",
        f"{SETUP}/library",
    ],
)
def test_after_setup_every_action_needs_a_session(browser, other_browser, plex_tv, plex, path):
    connect_plex(browser, plex_tv)
    asked = len(plex_tv.requests) + len(plex.requests)

    assert other_browser.post(path, server="sample-machine-1", library="1").path == SIGN_IN
    assert len(plex_tv.requests) + len(plex.requests) == asked


def test_the_first_sign_in_to_plex_claims_the_rest_of_setup(browser, other_browser, plex_tv, plex):
    sign_in_to_plex(browser, plex_tv)

    for step in ("server", "library"):
        page = other_browser.open(f"{SETUP}/{step}")
        assert page.path == WELCOME
        assert "Sample User" not in page.text


def test_a_method_cannot_be_chosen_before_a_library_is_connected(browser, plex_tv, plex):
    """Setup is still open then, so the next visitor could otherwise inherit the password."""
    sign_in_to_plex(browser, plex_tv)

    for path in (METHOD, "/setup/sign-in"):
        assert browser.open(path).path == f"{SETUP}/server"  # Where setup stands.
        browser.post(path, method="password", password=PASSWORD, again=PASSWORD)

    assert connect_plex(browser, plex_tv).path == "/artists"
    assert "Until you choose" in browser.open(METHOD).text


def test_an_unfinished_setup_can_be_taken_over(browser, other_browser, plex_tv, plex):
    sign_in_to_plex(browser, plex_tv)
    plex.add_artist("Sample Band")

    assert artist_names(connect_plex(other_browser, plex_tv)) == ["Sample Band"]
    assert browser.open("/artists").path == SIGN_IN


def test_a_setup_finished_elsewhere_cannot_be_taken_over(browser, other_browser, plex_tv, plex):
    plex_tv.accounts["a-guests-token"] = {"id": 1000002, "title": "Sample Guest"}
    code = start_sign_in(other_browser)["code"]
    connect_plex(browser, plex_tv)

    plex_tv.approve(code, "a-guests-token")

    assert other_browser.open(SETUP).path == SIGN_IN
    assert other_browser.open("/artists").path == SIGN_IN


def test_the_sign_in_page_gets_what_it_needs_to_look_right(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    page = other_browser.open(SIGN_IN)

    files = [tag.get("href") or tag["src"] for tag in page.all("link[href], script[src], img")]
    assert len(files) >= 4
    for file in files:
        assert other_browser.open(file).path == file.partition("?")[0]
    assert page.all("nav") == []


def test_the_user_can_sign_out(browser, plex_tv, plex):
    page = connect_plex(browser, plex_tv)
    cookies = dict(browser.http.cookies)

    assert browser.submit(page, "Sign out").path == SIGN_IN
    assert browser.open("/artists").path == SIGN_IN

    browser.http.cookies.update(cookies)  # A copy of the old cookie is worthless.
    assert browser.open("/artists").path == SIGN_IN


def test_signing_out_ends_the_sessions_of_http_and_https(
    browser, new_browser, tourtape, plex_tv, plex
):
    """A browser that came both ways sends two cookies. Neither may be left to anyone."""
    connect_plex(browser, plex_tv)
    choose_method(browser, "password", PASSWORD)
    sessions = [
        new_browser().http.post(
            tourtape.url + SIGN_IN,
            data={"password": PASSWORD},
            headers={"Origin": tourtape.url.replace("http", scheme)},
        )
        for scheme in ("http", "https")
    ]
    sent = [response.headers["set-cookie"].partition(";")[0] for response in sessions]

    new_browser().http.post(
        f"{tourtape.url}/sign-out", headers={"Origin": tourtape.url, "Cookie": "; ".join(sent)}
    )

    for cookie in sent:
        answer = new_browser().http.get(f"{tourtape.url}/artists", headers={"Cookie": cookie})
        assert answer.headers["location"] == SIGN_IN


def test_a_page_that_stayed_open_leads_to_the_sign_in_page_when_the_session_ends(
    browser, plex_tv, plex, clock
):
    asks_for = connect_plex(browser, plex_tv).one("#artists")["hx-get"]
    clock.advance(days=89)
    assert browser.open(asks_for, {"HX-Request": "true"}).status == 200
    clock.advance(days=2)

    page = browser.open(asks_for, {"HX-Request": "true"})

    # A redirect would put the sign-in page inside the list.
    assert page.response.headers["HX-Redirect"] == SIGN_IN
    assert page.text == ""


def test_pages_are_not_kept_by_the_browser(browser, plex_tv, plex):
    page = connect_plex(browser, plex_tv)

    assert page.response.headers["cache-control"] == "no-store"


# The three methods

PASSWORD = "a made-up password"
GUEST = {"id": 1000002, "title": "Sample Guest"}


def buttons(page):
    return [button.get_text(strip=True) for button in page.all("main button")]


def test_until_a_method_is_chosen_the_connected_plex_account_is_accepted(
    browser, new_browser, plex_tv, plex
):
    plex_tv.accounts["a-guests-token"] = GUEST
    connect_plex(browser, plex_tv)

    assert "isn't the account" in sign_in_with_plex(new_browser(), plex_tv, "a-guests-token").text
    owner = new_browser()
    assert sign_in_with_plex(owner, plex_tv).path == "/setup/setlistfm"  # Setup goes on.
    assert owner.open("/artists").path == "/artists"


def test_the_password_works_while_plex_is_down(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", PASSWORD)
    plex_tv.outage = plex.outage = "down"

    assert buttons(other_browser.open(SIGN_IN)) == ["Sign in"]
    assert "is wrong" in sign_in_with_password(other_browser, "another password").text
    assert other_browser.open("/artists").path == SIGN_IN
    assert sign_in_with_password(other_browser, PASSWORD).path == "/artists"


def test_with_only_a_password_the_plex_account_is_refused(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    page = other_browser.open(SIGN_IN)
    opened_with = start_sign_in(other_browser, SIGN_IN, "Sign in with Plex")
    choose_method(browser, "password", PASSWORD)
    plex_tv.approve(opened_with["code"])

    # Neither a sign-in from before the change nor a page that is still open gets anyone in.
    assert "only its password" in other_browser.open(opened_with["forwardUrl"]).text
    assert other_browser.submit(page, "Sign in with Plex").path == SIGN_IN
    assert other_browser.open("/artists").path == SIGN_IN


def test_only_the_plex_account_that_made_the_connection_is_accepted(
    browser, other_browser, plex_tv, plex
):
    plex_tv.accounts["a-guests-token"] = GUEST
    connect_plex(browser, plex_tv)
    finish_setup(browser)
    assert buttons(other_browser.open(SIGN_IN)) == ["Sign in with Plex"]

    page = sign_in_with_plex(other_browser, plex_tv, "a-guests-token")
    assert page.status == 403
    assert "isn't the account that connected Tourtape" in page.text
    assert other_browser.open("/artists").path == SIGN_IN

    # The name may change. The account stays the same.
    plex_tv.accounts["made-up-account-token"]["title"] = "New Name"
    assert sign_in_with_plex(other_browser, plex_tv).path == "/artists"


def test_with_either_both_work(browser, new_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "either", PASSWORD)

    first, second = new_browser(), new_browser()
    assert buttons(first.open(SIGN_IN)) == ["Sign in", "Sign in with Plex"]
    assert sign_in_with_password(first, PASSWORD).path == "/artists"
    assert sign_in_with_plex(second, plex_tv).path == "/artists"


def test_the_sign_in_page_goes_on_when_the_user_has_signed_in_to_plex(
    browser, other_browser, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    finish_setup(browser)
    code = start_sign_in(other_browser, SIGN_IN, "Sign in with Plex")["code"]
    check = other_browser.open("/sign-in/media-server").one("[hx-get]")["hx-get"]
    assert other_browser.open(check).status == 204

    plex_tv.approve(code)

    assert other_browser.open(check).response.headers["HX-Redirect"] == "/"
    assert other_browser.open("/").path == "/artists"


def test_another_browser_gains_nothing_from_a_sign_in(browser, new_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    first, second = new_browser(), new_browser()
    first_code = start_sign_in(first, SIGN_IN, "Sign in with Plex")["code"]
    start_sign_in(second, SIGN_IN, "Sign in with Plex")  # Doesn't disturb the first one.
    plex_tv.approve(first_code)

    second.open("/sign-in/media-server")
    first.open("/sign-in/media-server")

    assert second.open("/artists").path == SIGN_IN
    assert first.open("/artists").path == "/artists"


def test_when_plex_is_down_sessions_go_on_and_the_sign_in_page_says_why(
    browser, other_browser, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    choose_method(browser, "media_server")
    code = start_sign_in(other_browser, SIGN_IN, "Sign in with Plex")["code"]
    plex_tv.approve(code)
    plex_tv.outage = "down"

    assert "can't reach plex.tv" in other_browser.open("/sign-in/media-server").text
    page = other_browser.submit(other_browser.open(SIGN_IN), "Sign in with Plex")
    assert "can't reach plex.tv" in page.text
    assert other_browser.open("/artists").path == SIGN_IN
    assert browser.open("/artists").path == "/artists"


def test_the_token_of_a_sign_in_is_not_kept(browser, other_browser, tourtape, plex_tv, plex):
    connect_plex(browser, plex_tv)
    plex_tv.accounts["a-second-token"] = plex_tv.accounts["made-up-account-token"]

    sign_in_with_plex(other_browser, plex_tv, "a-second-token")

    assert other_browser.open("/artists").path == "/artists"
    assert b"a-second-token" not in tourtape.stored()
    assert "a-second-token" not in tourtape.log


def test_passwords_and_session_keys_are_not_stored_readably(browser, tourtape, plex_tv, plex):
    connect_plex(browser, plex_tv)
    choose_method(browser, "password", PASSWORD)

    data = tourtape.stored()
    assert b"$argon2id$" in data
    for secret in (PASSWORD, *browser.http.cookies.values()):
        assert secret.encode() not in data
        assert secret not in tourtape.log


# Changing the method


def test_a_plex_method_can_be_chosen_only_after_a_test(browser, plex_tv, plex, clock):
    plex_tv.accounts["a-guests-token"] = GUEST
    connect_plex(browser, plex_tv)
    choose_method(browser, "password", PASSWORD)
    clock.advance(hours=2)  # What worked long ago proves nothing.

    page = browser.open(METHOD)
    assert [r["value"] for r in page.all("[name=method][disabled]")] == ["media_server", "either"]
    for method in ("media_server", "either"):
        refused = browser.post(METHOD, method=method, password=PASSWORD, again=PASSWORD)
        assert "First test" in refused.text

    assert "isn't the account" in try_plex(browser, plex_tv, "a-guests-token").text
    assert browser.open(METHOD).all("[name=method][disabled]")

    page = try_plex(browser, plex_tv, "made-up-account-token")
    assert page.path == METHOD
    assert page.all("[name=method][disabled]") == []
    assert "Saved" in choose_method(browser, "media_server").text


def try_plex(browser, plex_tv, token):
    opened_with = start_sign_in(browser, METHOD, "Test signing in with Plex")
    plex_tv.approve(opened_with["code"], token)
    return browser.open(opened_with["forwardUrl"])


def test_a_password_has_to_be_typed_twice_and_not_be_too_short(
    browser, other_browser, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    form = browser.open(METHOD)

    for password, again, problem in [
        ("", "", "at least 8 characters"),
        ("short", "short", "at least 8 characters"),
        (PASSWORD, "a made-up passwort", "not the same"),
    ]:
        page = browser.submit(form, "Save", method="password", password=password, again=again)
        assert problem in page.one(".problem").get_text()

    assert buttons(other_browser.open(SIGN_IN)) == ["Sign in with Plex"]  # Nothing changed.


def test_a_new_password_can_be_set_with_either_without_a_new_test(
    browser, other_browser, plex_tv, plex, clock
):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "either", PASSWORD)
    clock.advance(days=1)

    assert "Saved" in choose_method(browser, "either", "another password").text

    assert "is wrong" in sign_in_with_password(other_browser, PASSWORD).text
    assert sign_in_with_password(other_browser, "another password").path == "/artists"


def test_a_change_signs_out_every_other_browser(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    choose_method(browser, "password", PASSWORD)
    sign_in_with_password(other_browser, PASSWORD)

    choose_method(browser, "password", "another password")

    assert browser.open("/artists").path == "/artists"
    assert other_browser.open("/artists").path == SIGN_IN


def test_connecting_another_plex_account_changes_who_is_accepted(
    browser, new_browser, plex_tv, plex
):
    plex_tv.accounts["a-guests-token"] = GUEST
    connect_plex(browser, plex_tv)
    finish_setup(browser)
    old = new_browser()
    sign_in_with_plex(old, plex_tv)

    code = start_sign_in(browser)["code"]
    plex_tv.approve(code, "a-guests-token")
    servers = browser.open(SETUP)
    assert old.open("/artists").path == "/artists"  # Nothing changes before the last step.
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")
    page = browser.submit(libraries, "Use this library", library="1")
    assert page.path == "/settings/connections"

    assert old.open("/artists").path == SIGN_IN
    assert "isn't the account" in sign_in_with_plex(old, plex_tv).text
    assert sign_in_with_plex(new_browser(), plex_tv, "a-guests-token").path == "/artists"


def test_connecting_again_with_the_same_account_signs_nobody_out(
    browser, other_browser, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    sign_in_with_plex(other_browser, plex_tv)

    connect_plex(browser, plex_tv)

    assert other_browser.open("/artists").path == "/artists"


@contextmanager
def held_back(tourtape, plex, action):
    """Runs an action that waits for Plex's answer during the block, and ends after it."""
    asked = len(plex.requests)
    plex.gate.clear()
    with ThreadPoolExecutor(1) as pool:
        waiting = pool.submit(action)
        try:
            deadline = time.monotonic() + 8
            while len(plex.requests) == asked:
                assert time.monotonic() < deadline, "Plex was not asked"
                time.sleep(0.01)
            yield
        finally:
            plex.gate.set()
        waiting.result()


@pytest.mark.parametrize("step", ["server", "library"])
@pytest.mark.parametrize("ending", ["reset", "new password"])
def test_a_slow_change_of_the_account_fails_when_its_session_has_ended(
    browser, new_browser, tourtape, plex_tv, plex, step, ending
):
    plex_tv.accounts["a-guests-token"] = GUEST
    tourtape.timeout_seconds = 30
    tourtape.restart()
    connect_plex(browser, plex_tv)
    choose_method(browser, "either", PASSWORD)
    guest = new_browser()
    sign_in_with_password(guest, PASSWORD)
    plex_tv.approve(start_sign_in(guest)["code"], "a-guests-token")
    guest.open(SETUP)
    if step == "library":
        guest.post(f"{SETUP}/server", server="sample-machine-1")

    def change():
        guest.post(f"{SETUP}/{step}", server="sample-machine-1", library="1")

    owner = browser
    with held_back(tourtape, plex, change):
        if ending == "reset":
            code = re.search(r"[0-9A-F]{4}(-[0-9A-F]{4})+", run_reset(tourtape.data_dir))[0]
            owner = new_browser()
            owner.post(SIGN_IN, code=code)
        else:
            choose_method(owner, "either", "another password")

    assert guest.open("/artists").path == SIGN_IN
    assert owner.open("/artists").path == "/artists"
    # Nothing is left of the guest's attempt either, which the owner could finish by mistake.
    assert "Sample Guest" not in owner.open(f"{SETUP}/server").text
    assert "isn't the account" in sign_in_with_plex(new_browser(), plex_tv, "a-guests-token").text
    assert sign_in_with_plex(new_browser(), plex_tv).status == 200


@pytest.mark.parametrize("step", ["server", "library"])
def test_a_slow_step_fails_when_setup_was_taken_over(
    browser, other_browser, tourtape, plex_tv, plex, step
):
    plex_tv.accounts["a-guests-token"] = GUEST
    tourtape.timeout_seconds = 30
    tourtape.restart()
    plex_tv.approve(start_sign_in(other_browser)["code"], "a-guests-token")
    other_browser.open(SETUP)
    if step == "library":
        other_browser.post(f"{SETUP}/server", server="sample-machine-1")

    def go_on():
        other_browser.post(f"{SETUP}/{step}", server="sample-machine-1", library="1")

    with held_back(tourtape, plex, go_on):
        servers = sign_in_to_plex(browser, plex_tv)

    assert "Sample User" in browser.open(servers.path).text
    libraries = browser.submit(servers, "Connect", server="sample-machine-1")
    browser.submit(libraries, "Use this library", library="1")
    assert browser.open("/artists").path == "/artists"
    assert other_browser.open("/artists").path == SIGN_IN
    assert "isn't the account" in sign_in_with_plex(other_browser, plex_tv, "a-guests-token").text


def test_the_last_step_says_that_another_account_will_be_accepted(browser, plex_tv, plex):
    plex_tv.accounts["a-guests-token"] = GUEST
    connect_plex(browser, plex_tv)
    warning = "only Sample Guest can sign in to Tourtape with Plex"

    same = browser.submit(sign_in_to_plex(browser, plex_tv), "Connect", server="sample-machine-1")
    assert "can sign in to Tourtape" not in same.text

    plex_tv.approve(start_sign_in(browser)["code"], "a-guests-token")
    other = browser.submit(browser.open(SETUP), "Connect", server="sample-machine-1")
    assert warning in other.text


def test_one_device_cannot_crowd_out_the_plex_sign_ins_of_others(
    browser, new_browser, plex_tv, plex, clock
):
    connect_plex(browser, plex_tv)
    owner, stranger = new_browser(), new_browser()
    stranger.http.headers["X-Forwarded-For"] = "192.0.2.20"
    opened_with = start_sign_in(owner, SIGN_IN, "Sign in with Plex")

    answers = []
    for _ in range(250):
        clock.advance(seconds=0.01)
        answers.append(stranger.post("/sign-in/media-server").status)

    assert answers == [303] * 20 + [429] * 230
    plex_tv.approve(opened_with["code"])
    assert owner.open(opened_with["forwardUrl"]).path == "/setup/setlistfm"
    clock.advance(minutes=31)
    assert stranger.post("/sign-in/media-server").response.is_redirect


# Wrong passwords


def test_repeated_wrong_passwords_are_slowed_down(browser, new_browser, plex_tv, plex, clock):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", PASSWORD)
    guesser = new_browser()

    for _ in range(5):
        assert "is wrong" in sign_in_with_password(guesser, "a wrong guess").text
    page = sign_in_with_password(guesser, PASSWORD)  # Even the right one has to wait now.
    assert page.status == 429
    assert "Try again in 30 seconds" in page.text

    clock.advance(seconds=31)
    assert "is wrong" in sign_in_with_password(guesser, "a wrong guess").text
    clock.advance(seconds=31)
    assert "Try again in" in sign_in_with_password(guesser, "a wrong guess").text

    # Another device isn't held up. The header stands in for one, as a proxy would send it.
    elsewhere = new_browser()
    elsewhere.http.headers["X-Forwarded-For"] = "192.0.2.20"
    assert sign_in_with_password(elsewhere, PASSWORD).path == "/artists"

    clock.advance(seconds=31)
    assert sign_in_with_password(guesser, PASSWORD).path == "/artists"


def test_a_clock_that_is_set_back_makes_the_wait_no_longer(
    browser, new_browser, plex_tv, plex, clock
):
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", PASSWORD)
    guesser = new_browser()
    for _ in range(5):
        sign_in_with_password(guesser, "a wrong guess")

    clock.advance(hours=-1)

    assert "Try again in 30 seconds" in sign_in_with_password(guesser, PASSWORD).text
    clock.advance(seconds=31)
    assert sign_in_with_password(guesser, PASSWORD).path == "/artists"


# Resetting


def run_reset(data_dir) -> str:
    done = subprocess.run(
        [sys.executable, "-m", "tourtape", "reset-sign-in", "--data", str(data_dir)],
        cwd=ROOT,
        env={"PATH": os.environ["PATH"], "PYTHONDONTWRITEBYTECODE": "1"},
        capture_output=True,
        text=True,
        timeout=20,
    )
    return done.stdout + done.stderr


def test_a_reset_on_the_server_lets_a_locked_out_user_in(
    browser, new_browser, tourtape, plex_tv, plex
):
    """The worst case: the password is forgotten and Plex is down. The app keeps running."""
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    finish_setup(browser, "password", PASSWORD)
    plex_tv.outage = plex.outage = "down"

    code = re.search(r"[0-9A-F]{4}(-[0-9A-F]{4})+", run_reset(tourtape.data_dir))[0]

    for readable in (code, code.replace("-", "")):
        assert readable.encode() not in tourtape.stored()
    assert browser.open("/artists").path == SIGN_IN  # Everyone is signed out.
    owner, stranger = new_browser(), new_browser()
    assert stranger.open("/").path == SIGN_IN  # Setup doesn't open again.
    assert stranger.post(SIGN_IN, password=PASSWORD).path == SIGN_IN
    wrong = stranger.submit(stranger.open(SIGN_IN), "Sign in with the code", code="0000-0000")
    assert "code is wrong" in wrong.text

    page = owner.submit(owner.open(SIGN_IN), "Sign in with the code", code=code.lower())
    assert page.path == METHOD
    assert "code is wrong" in stranger.post(SIGN_IN, code=code).text  # It works once.
    assert "Saved" in choose_method(owner, "password", "another password").text
    assert artist_names(owner.open("/artists")) == ["Sample Band"]
    assert sign_in_with_password(stranger, "another password").path == "/artists"
    assert code not in tourtape.log


def test_only_the_first_wrong_code_is_logged(browser, other_browser, tourtape, plex_tv, plex):
    connect_plex(browser, plex_tv)
    other_browser.post(SIGN_IN, code="0000-0000")  # There is none yet.
    for times in (1, 2):
        run_reset(tourtape.data_dir)
        for _ in range(3):
            assert "code is wrong" in other_browser.post(SIGN_IN, code="0000-0000").text

        assert tourtape.log.count("A sign-in from") == times


def test_an_unused_reset_code_ends_when_a_method_is_chosen(
    browser, other_browser, tourtape, plex_tv, plex
):
    connect_plex(browser, plex_tv)
    code = re.search(r"[0-9A-F]{4}(-[0-9A-F]{4})+", run_reset(tourtape.data_dir))[0]
    sign_in_with_plex(browser, plex_tv)
    choose_method(browser, "password", PASSWORD)

    assert buttons(other_browser.open(SIGN_IN)) == ["Sign in"]
    assert "code is wrong" in other_browser.post(SIGN_IN, code=code).text


def test_a_reset_says_when_there_is_nothing_to_reset(browser, tourtape, tmp_path):
    assert "Setup isn't finished" in run_reset(tourtape.data_dir)
    assert "no Tourtape data" in run_reset(tmp_path / "elsewhere")
    assert not (tmp_path / "elsewhere").exists()
    assert browser.open("/").path == WELCOME


# Cookies


@pytest.mark.parametrize("scheme", ["http", "https"])
def test_cookies_suit_the_way_the_browser_came(
    browser, new_browser, tourtape, plex_tv, scheme, plex
):
    """Behind a proxy with https, Tourtape itself is asked over http."""
    connect_plex(browser, plex_tv)
    choose_method(browser, "either", PASSWORD)
    origin = {"Origin": tourtape.url.replace("http", scheme)}

    signed_in = new_browser().http.post(
        tourtape.url + SIGN_IN, data={"password": PASSWORD}, headers=origin
    )
    visitor = new_browser()
    started = visitor.http.post(f"{tourtape.url}{SIGN_IN}/media-server", headers=origin)
    fragment = parse_qs(urlsplit(started.headers["location"]).fragment.lstrip("?"))
    assert fragment["forwardUrl"] == [f"{origin['Origin']}{SIGN_IN}/media-server"]
    plex_tv.approve(fragment["code"][0])
    cookie = started.headers["set-cookie"].partition(";")[0]
    returned = visitor.http.get(f"{tourtape.url}{SIGN_IN}/media-server", headers={"Cookie": cookie})

    for response in (signed_in, started, returned):
        attributes = response.headers["set-cookie"].lower().split("; ")
        assert "httponly" in attributes
        assert "samesite=lax" in attributes
        assert ("secure" in attributes) == (scheme == "https")
    session = {"Cookie": signed_in.headers["set-cookie"].partition(";")[0]}
    assert new_browser().http.get(f"{tourtape.url}/artists", headers=session).status_code == 200
