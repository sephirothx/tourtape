import time
from datetime import timedelta
from threading import Thread

import pytest

from tests.fakes.base import Response
from tests.steps import (
    CONNECTIONS,
    SETLISTFM_SETUP,
    choose_method,
    connect_plex,
    enter_key,
    let_time_pass,
    sign_in_with_password,
    sign_in_with_plex,
    track,
)


@pytest.fixture(autouse=True)
def signed_in(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)


def key_part(page) -> str:
    """What the page says about setlist.fm. In Settings there are other connections as well."""
    [part] = page.all("#setlistfm") or page.all("main")
    return " ".join(part.get_text(" ").split())


@pytest.fixture(params=[SETLISTFM_SETUP, CONNECTIONS])
def place(request):
    """The same form is in the setup wizard and in Settings."""
    return request.param


def test_a_key_that_works_is_saved(browser, setlistfm, place):
    page = browser.open(place)
    assert page.all("a[href='https://www.setlist.fm/settings/api']")
    assert "about a minute" in page.text

    page = enter_key(browser, place=place)

    assert page.status == 200
    assert "Connected" in key_part(page)


def test_a_new_key_that_is_refused_can_be_tested_again_without_typing_it(
    browser, tourtape, setlistfm, clock, place
):
    page = enter_key(browser, "brand-new-key", place)

    assert "refused this key" in page.one(".problem").get_text()
    assert "about a minute" in page.one(".problem").get_text()
    assert "Connected" not in key_part(page)

    setlistfm.keys.add("brand-new-key")
    clock.advance(minutes=1)
    tourtape.restart()
    page = browser.submit(browser.open(place), "Test and save the key")
    assert "Connected" in key_part(page)
    assert page.all(".problem") == []


def test_a_refused_key_does_not_replace_the_one_in_use(browser, plex_tv, plex, setlistfm, clock):
    artist = plex.add_artist("Sample Band")
    setlistfm.add_show(artist, "2026-06-01", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    clock.advance(seconds=5)

    page = enter_key(browser, "mistyped-key")
    assert "earlier key" in page.text

    page = let_time_pass(browser, track(browser, artist), lambda p: "First Song" in p.text)
    assert page.all(".problem") == []


@pytest.mark.parametrize("trouble", ["down", "error", "nonsense"])
def test_a_key_cannot_be_tested_while_setlistfm_is_away(browser, setlistfm, trouble):
    if trouble == "down":
        setlistfm.outage = "down"
    else:
        setlistfm.error = Response(500 if trouble == "error" else 200, b"<p>Oops</p>", "text/html")

    page = enter_key(browser)

    assert "setlist.fm" in page.one(".problem").get_text()
    assert "refused" not in page.one(".problem").get_text()
    assert "Connected" not in key_part(page)


@pytest.mark.parametrize("key", ["", "two words", "ключ"])
def test_what_cannot_be_a_key_is_not_sent(browser, setlistfm, key):
    page = enter_key(browser, key)

    assert "doesn't look like a key" in page.one(".problem").get_text()
    assert setlistfm.requests == []


def test_the_key_is_never_shown_or_logged(browser, tourtape, plex_tv, plex, setlistfm, clock):
    artist = plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    enter_key(browser)
    clock.advance(seconds=5)
    enter_key(browser, "other-secret-key")
    setlistfm.keys.clear()
    let_time_pass(browser, track(browser, artist), lambda page: page.all(".problem"))
    browser.open(SETLISTFM_SETUP)

    seen = tourtape.log + "".join(page.response.text for page in browser.pages)

    assert "made-up-key" not in seen
    assert "other-secret-key" not in seen


def test_the_requests_of_a_day_are_counted_until_midnight_utc(browser, tourtape, setlistfm, clock):
    def count() -> str:
        return browser.open(SETLISTFM_SETUP).one(".requests").get_text(" ", strip=True)

    enter_key(browser)
    clock.advance(seconds=5)
    enter_key(browser)
    assert "2 of 1,440 requests" in count()

    tourtape.restart()
    assert "2 of 1,440 requests" in count()

    clock.set(clock.moment.replace(hour=0) + timedelta(days=1))
    assert "0 of 1,440 requests" in count()


def test_never_more_than_two_requests_a_second(
    browser, other_browser, plex_tv, plex, setlistfm, clock
):
    artists = [plex.add_artist("Sample Band"), plex.add_artist("Second Band")]
    for artist in artists:
        for day in range(1, 31):
            setlistfm.add_show(artist, f"2026-06-{day:02}", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    sign_in_with_plex(other_browser, plex_tv)
    paths = [track(browser, artist) for artist in artists]
    test_meanwhile = Thread(target=enter_key, args=[other_browser], daemon=True)
    test_meanwhile.start()

    everything = 2 + 2 * 3  # Two tests of the key, and three requests for each artist.
    deadline = time.monotonic() + 20
    while test_meanwhile.is_alive() or len(setlistfm.requests) < everything:
        assert time.monotonic() < deadline
        clock.advance(seconds=0.05)  # In small steps, to notice requests that are too close.
        time.sleep(0.02)
    for path in paths:
        let_time_pass(browser, path, lambda page: "First Song" in page.text)

    assert setlistfm.most_in_a_second <= 2


@pytest.mark.parametrize("key", ["made-up-key", "refused-key"])
def test_a_key_is_not_saved_if_the_session_ended_during_its_test(
    browser, other_browser, tourtape, plex_tv, setlistfm, key
):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    choose_method(browser, "either", "a sample password")
    sign_in_with_password(other_browser, "a sample password")
    setlistfm.gate.clear()
    slow = Thread(target=enter_key, args=[other_browser, key], daemon=True)
    slow.start()
    deadline = time.monotonic() + 8
    while not setlistfm.requests:
        assert time.monotonic() < deadline
        time.sleep(0.01)

    choose_method(browser, "either", "another password")  # It ends the other sessions.
    setlistfm.gate.set()
    slow.join(8)

    assert other_browser.pages[-1].path == "/sign-in"
    page = browser.open(SETLISTFM_SETUP)
    assert "Connected" not in key_part(page)
    assert "isn't in use yet" not in page.text


def test_the_saved_key_can_be_tested_without_typing_it(browser, plex_tv, plex, setlistfm, clock):
    enter_key(browser)
    clock.advance(seconds=5)
    page = browser.submit(browser.open(CONNECTIONS), "Test and save the key")
    assert "accepted your key just now" in key_part(page)

    setlistfm.keys.clear()
    clock.advance(seconds=5)
    page = browser.submit(page, "Test and save the key")
    assert "refused this key" in page.one("#setlistfm .problem").get_text()

    # It stays the key in use, for when setlist.fm accepts it again.
    assert "isn't in use yet" not in browser.open(CONNECTIONS).text


def test_reloading_after_a_failed_test_shows_the_form_again(browser, setlistfm, clock, place):
    enter_key(browser, "brand-new-key", place)
    clock.advance(seconds=5)
    page = browser.submit(browser.open(place), "Test and save the key")
    assert page.status == 422

    page = browser.open(page.path)
    assert (page.status, page.path) == (200, place)


def test_a_new_key_that_failed_can_be_discarded(browser, setlistfm, clock, place):
    enter_key(browser, place=place)
    clock.advance(seconds=5)
    page = enter_key(browser, "mistyped-key", place)
    assert "Connected" in key_part(page)  # The earlier one is still there.

    page = browser.submit(page, "Discard the new key")

    assert page.path == place
    assert "isn't in use yet" not in key_part(page)
    assert "Connected" in key_part(page)
    clock.advance(seconds=5)
    page = browser.submit(page, "Test and save the key")
    assert "Connected" in key_part(page)
