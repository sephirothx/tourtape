"""The Logs page, and that no key or token gets into it or into the output."""

import socket
from urllib.parse import urlsplit

import pytest

from tests.fakes.base import Response
from tests.steps import (
    activity,
    artists_page,
    built_page,
    check_now,
    connect_plex,
    ended_check,
    enter_key,
    track,
)

KEY = "made-up/key+1"  # In an address it looks different.
ENCODED = "made-up%2Fkey%2B1"
UNKNOWN = "never-seen-before"


@pytest.fixture
def band(plex, setlistfm):
    band = plex.add_artist("Sample Band")
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    setlistfm.keys = {KEY}
    return band


@pytest.fixture
def followed(browser, plex_tv, band):
    connect_plex(browser, plex_tv)
    enter_key(browser, KEY)
    track(browser, band)
    built_page(browser, band)
    return band


def assert_hidden(browser, tourtape, *secrets):
    """Neither the page nor the output has them, but they have the entry they were in."""
    page = browser.open("/logs").text
    for text in (page, tourtape.log, browser.open("/activity").text):
        for secret in secrets:
            assert secret not in text
    for text in (page, tourtape.log):
        assert "Unexpected answer" in text
        assert "[hidden]" in text


@pytest.mark.parametrize("restarts", [False, True])
def test_a_key_in_an_answer_of_setlistfm_is_not_logged(
    browser, tourtape, followed, setlistfm, restarts
):
    if restarts:
        tourtape.restart()
    text = f"{KEY} https://api.example/?x-api-key={ENCODED}&apikey={UNKNOWN} token: '{UNKNOWN}'"
    show = {**setlistfm.shows[0].row(), "eventDate": text}
    setlistfm.error = Response.json(
        {"type": "setlists", "itemsPerPage": 20, "page": 1, "total": 1, "setlist": [show]}
    )

    [check] = activity(check_now(browser))

    assert "Failed" in check
    assert_hidden(browser, tourtape, KEY, ENCODED, UNKNOWN)


@pytest.mark.parametrize(
    "written",
    [
        "made-up%2fkey%2b1",
        "made%2Dup%2Fkey%2B1",
        "made-up%252Fkey%252B1",
        "made-up/key 1",
        r"made-up\/key+1",
        r"made-up\\/key\u002B1",
    ],
)
def test_a_key_is_recognised_however_it_is_written(browser, tourtape, followed, setlistfm, written):
    show = {**setlistfm.shows[0].row(), "eventDate": f"before {written} after"}
    setlistfm.error = Response.json(
        {"type": "setlists", "itemsPerPage": 20, "page": 1, "total": 1, "setlist": [show]}
    )

    check_now(browser)

    page = browser.open("/logs").text
    for text in (page, tourtape.log):
        assert "before [hidden] after" in text


def test_names_that_end_like_a_key_stay_readable(browser, followed, plex, setlistfm):
    band = plex.add_artist("Mickey")
    setlistfm.add_show(followed, "2026-06-20", ["One"], tour="Turkey: Part Two")
    setlistfm.add_show(band, "2026-06-01", ["One"], tour="Skeleton Key: Live")
    browser.app.clock.advance(minutes=6)
    artists_page(browser)
    browser.wait_for("/artists", lambda page: "Mickey" in page.text)
    setlistfm.gate.clear()
    browser.submit(browser.open("/activity"), "Check now")
    track(browser, band)
    setlistfm.gate.set()

    [check] = activity(ended_check(browser))

    logs = browser.open("/logs").text
    for text in (check, logs):
        assert "New tour: Turkey: Part Two, based on 1 show." in text
        assert "New tour: Skeleton Key: Live, based on 1 show." in text
    assert "Checked Mickey: New tour" in logs


def test_a_long_address_does_not_hold_up_other_pages(browser, tourtape):
    address = urlsplit(tourtape.url)
    with socket.create_connection((address.hostname, address.port), timeout=5) as connection:
        path = "a-" * 15_000
        connection.sendall(f"GET /{path} HTTP/1.1\r\nHost: {address.netloc}\r\n\r\n".encode())
        connection.recv(1)
        connection.settimeout(5)

    assert browser.open("/setup/media-server").status == 200


def test_a_token_in_an_answer_of_plex_is_not_logged(browser, tourtape, followed, plex):
    plex.sections["1"].tracks[0].year = f"{plex.token} /a?X-Plex-Token={plex.token}"

    assert "Failed" in activity(check_now(browser))[0]

    assert_hidden(browser, tourtape, plex.token)


def test_a_key_in_the_address_of_a_page_is_not_logged(browser, tourtape, followed):
    browser.open(f"/artists?search={ENCODED}")

    assert "/artists?search=[hidden]" in tourtape.log
    assert "GET /artists" not in browser.open("/logs").text  # Page views only fill it up.


def test_logs_show_what_a_check_did_and_why_something_failed(browser, followed, setlistfm):
    setlistfm.errors[followed.mbid] = Response(500, b"", "text/html")
    check_now(browser)

    page = browser.open("/logs")

    newest = page.all(".log")[0].get_text(" ", strip=True)
    assert "The check ended" in newest
    assert "Could not read the shows of Sample Band" in page.text
    assert "error 500" in page.text


def test_only_the_newest_entries_are_kept(browser, tourtape, followed):
    address = urlsplit(tourtape.url)
    for _ in range(510):
        with socket.create_connection((address.hostname, address.port)) as connection:
            connection.sendall(b"This is not HTTP\r\n\r\n")
            connection.recv(1)  # Each is logged before it is answered.

    entries = browser.open("/logs").all(".log")

    assert len(entries) == 500
    assert all("Invalid HTTP request" in entry.get_text() for entry in entries)
