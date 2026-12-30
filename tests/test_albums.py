"""Asking Lidarr for the albums of missing songs."""

import time
from contextlib import suppress
from threading import Thread

import httpx2
import pytest

from tests.fakes.base import Response
from tests.fakes.lidarr import FAILED
from tests.fakes.setlistfm import song
from tests.steps import (
    LIDARR_MODE,
    built_page,
    check_now,
    choose_method,
    connect_lidarr,
    connect_plex,
    enter_key,
    let_time_pass,
    marks,
    sign_in_with_password,
    sign_in_with_plex,
    track,
)

MONITOR = "PUT /api/v1/album/monitor"
SEARCH = "POST /api/v1/command"


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def other(plex):
    return plex.add_artist("Other Band")


@pytest.fixture
def track_all(browser, plex_tv, setlistfm, lidarr):
    """Connects everything, tracks artists who played these songs, and waits for Lidarr."""

    def run(*songs: tuple, connected: bool = True):
        connect_plex(browser, plex_tv)
        enter_key(browser)
        if connected:
            connect_lidarr(browser, lidarr)
        for artist, titles in songs:
            setlistfm.add_show(artist, "2026-06-01", titles)
            track(browser, artist)
        for artist, _ in songs:
            built_page(browser, artist)
        return missing_page(browser)

    return run


@pytest.fixture
def one_album(track_all, lidarr, band):
    """The usual case: one missing song on one album, which can be asked for."""
    lidarr_band = lidarr.add_artist(band)
    album = lidarr.add_album(lidarr_band, "Sample Album", ["Missing Song", "Another"])
    track_all((band, ["Missing Song"]))
    return album


def missing_page(browser):
    """The Missing page, once Lidarr was asked about everything."""
    return browser.wait_for(
        "/missing", lambda page: "every 60s" in page.one("#missing")["hx-trigger"]
    )


def albums(page) -> dict[str, str]:
    """What the page says about the album of each missing song. Nothing if it has none."""
    said = {}
    for row in page.all(".missing-song"):
        offer = row.select_one(".offer")
        text = " ".join(offer.get_text(" ").split()) if offer else ""
        said[row.select_one(".song").get_text(strip=True)] = text
    return said


def confirmation(browser, title: str = "Missing Song"):
    """Follows the button of a missing song."""
    [link] = [
        row.select_one(".offer a")
        for row in browser.open("/missing").all(".missing-song")
        if row.select_one(".song").get_text(strip=True) == title
    ]
    return browser.open(link["href"])


def add(browser, title: str = "Missing Song"):
    return browser.submit(confirmation(browser, title), "Add the whole album")


def requests(page) -> list[str]:
    """What Activity says about each album request, newest first."""
    return [" ".join(entry.get_text(" ").split()) for entry in page.all(".album-request")]


# What gets a button


def test_the_earliest_studio_album_is_offered(track_all, lidarr, band):
    known = lidarr.add_artist(band)
    songs = ["Don't Go", "Rare"]
    lidarr.add_album(known, "Early Single", songs, "1990-01-01", type="Single")
    lidarr.add_album(known, "Best Of", songs, "1991-01-01", secondary=("Compilation",))
    lidarr.add_album(known, "On Stage", songs, "1992-01-01", secondary=("Live",))
    lidarr.add_album(known, "No Date", songs, None)
    lidarr.add_album(known, "Later", songs, "2001-05-01")
    # MusicBrainz has its own way with apostrophes and capitals.
    lidarr.add_album(
        known, "First", ["Don\N{RIGHT SINGLE QUOTATION MARK}t go", "Other"], "1999-05-01"
    )

    page = track_all((band, ["Don't Go", "Rare"]))

    assert albums(page) == {
        "Don't Go": "On First Add album First",
        "Rare": "On Later Add album Later",
    }
    assert lidarr.sent == []


def test_a_solo_does_not_stand_in_for_the_song(track_all, lidarr, band):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "On Drums", ["Old Whale (Drum Solo)"])

    assert albums(track_all((band, ["Old Whale"]))) == {"Old Whale": ""}


def test_a_track_that_includes_a_solo_is_the_song(track_all, lidarr, band):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "On Stage", ["Old Whale (incl. Drum Solo)"])

    assert "On Stage" in albums(track_all((band, ["Old Whale"])))["Old Whale"]


def test_spelling_does_not_decide_which_album_is_offered(track_all, lidarr, band):
    known = lidarr.add_artist(band)
    played = ["Hello Goodbye", "Café Song", "Tune", "Naive", "You & Me", "Epic, Part II"]
    first = [
        "Hello, Goodbye",
        "Cafe Song",
        "Tune - 2011 Remaster",
        "Naïve",
        "You and Me",
        "Epic, Pt. 2",
        "We'll Go!",
        "Só",
        "Sò",
    ]
    lidarr.add_album(known, "On Stage", [*played, "Sólo", "So"], "1960-01-01", secondary=("Live",))
    lidarr.add_album(known, "First", [*first, "Well Go", "Sòlo", "Happy (Sad)"], "1967-01-01")
    lidarr.add_album(known, "Later", [*played, "Happy"], "1990-01-01")

    page = track_all((band, [*played, "Sólo", "So", "Happy"]))

    assert albums(page) == {
        **dict.fromkeys(played, "On First Add album First"),
        "Sólo": "On On Stage Add album On Stage",  # The other accent can be another song.
        "So": "On On Stage Add album On Stage",  # It could be either of the two on First.
        "Happy": "On Later Add album Later",  # So can the title with a bracket.
    }


def test_what_gets_no_button(track_all, lidarr, setlistfm, band, other, plex):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "Colours", ["Song (Blue)", "Song (Red)", "Borrowed", "Twin"])
    lidarr.add_album(lidarr.add_artist(plex.add_artist("Third Band")), "Third", ["Alone"])

    page = track_all(
        (
            band,
            [
                "Unknown Song",
                "Song",  # It could be either of the two.
                song("Borrowed", cover="First Singer"),
                song("Twin", cover="First Singer"),
                "Twin",  # Their own song with the same title.
            ],
        ),
        (other, ["Alone"]),  # Lidarr doesn't have this artist.
    )

    rows = [
        (row.select_one(".song").get_text(strip=True), bool(row.select_one(".offer a")))
        for row in page.all(".missing-song")
    ]
    assert sorted(rows) == [
        ("Alone", False),
        ("Borrowed", False),
        ("Song", False),
        ("Twin", False),
        ("Twin", True),
        ("Unknown Song", False),
    ]
    [offered] = [row for row in page.all(".missing-song") if row.select_one(".offer")]
    assert "Original by" not in offered.get_text()


def test_an_artist_with_only_covers_missing_is_no_matter_for_lidarr(track_all, lidarr, band):
    lidarr.add_album(lidarr.add_artist(band), "Covers", ["Borrowed"])

    track_all((band, [song("Borrowed", cover="First Singer")]))

    assert {request.path for request in lidarr.requests} == {"/api/v1/system/status"}


def test_an_album_that_lidarr_already_gets_or_has_needs_no_button(browser, track_all, lidarr, band):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "Awaited", ["One"], monitored=True)
    lidarr.add_album(known, "Owned", ["Two"]).files = {"Two"}

    page = track_all((band, ["One", "Two"]))

    assert albums(page) == {
        "One": "Lidarr is already set to get Awaited",
        "Two": "Lidarr already has this song, on Owned",
    }
    # Not by typing the address either.
    row = page.all(".missing-song")[0]["id"]
    assert browser.open(f"/missing/{row}/album").path == "/missing"
    browser.post(f"/missing/{row}/album", album=lidarr.albums[0].mbid)
    assert lidarr.sent == []


# Asking for an album


def test_an_album_is_added_after_the_user_confirmed(browser, track_all, lidarr, band):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "On Stage", ["Missing Song", "Same Album"], secondary=("Live",))
    lidarr.add_album(known, "Unrelated", ["Third Song"])
    track_all((band, ["Missing Song", "Same Album", "Third Song"]))

    page = confirmation(browser)

    assert "Add On Stage?" in page.title
    assert "whole album" in page.text
    assert "Album, Live" in page.text  # So that this is no surprise.
    assert lidarr.sent == []

    page = browser.submit(page, "Add the whole album")

    assert page.path == "/missing"
    assert (lidarr.monitored, lidarr.searches) == (["On Stage"], [["On Stage"]])
    assert albums(missing_page(browser)) == {
        "Missing Song": "Requested Lidarr is set to get On Stage",
        "Same Album": "Requested Lidarr is set to get On Stage",
        "Third Song": "On Unrelated Add album Unrelated",
    }
    [entry] = requests(browser.open("/activity"))
    assert "Sample Band" in entry
    assert "Lidarr accepted the album On Stage" in entry


def test_every_link_on_activity_keeps_the_focus_when_the_page_changes(browser, one_album):
    add(browser)
    check_now(browser)

    links = check_now(browser).all("#activity a")

    assert (
        len([link for link in links if link.get_text() == "Sample Band"]) == 5
    )  # Two checks, one request, tracking and the first tour.
    ids = [link.get("id") for link in links]
    assert all(ids)
    assert len(set(ids)) == len(ids)


def test_pressing_twice_sends_once(browser, other_browser, plex_tv, tourtape, one_album, lidarr):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    missing_page(browser)
    sign_in_with_plex(other_browser, plex_tv)
    first, second = confirmation(browser), confirmation(other_browser)
    before = len(lidarr.requests)
    lidarr.gate.clear()
    clicks = [
        Thread(target=visitor.submit, args=[page, "Add the whole album"], daemon=True)
        for visitor, page in ((browser, first), (other_browser, second))
    ]
    for click in clicks:
        click.start()
    deadline = time.monotonic() + 8
    while all(click.is_alive() for click in clicks) or len(lidarr.requests) == before:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    lidarr.gate.set()
    for click in clicks:
        click.join(8)

    assert [visitor.pages[-1].path for visitor in (browser, other_browser)] == ["/missing"] * 2

    # And once more, with the page that was open before.
    page = browser.submit(first, "Add the whole album")

    assert page.path == "/missing"
    assert lidarr.searches == [["Sample Album"]]
    assert len(requests(browser.open("/activity"))) == 1


@pytest.mark.parametrize("change", ["monitored", "gone", "replaced", "down", "refused", "off"])
def test_lidarr_is_looked_at_again_before_anything_is_sent(
    browser, new_browser, plex_tv, one_album, lidarr, change
):
    page = confirmation(browser)
    says = {
        "monitored": "already set to get Sample Album",
        "gone": "doesn't have Sample Album any more",
        "replaced": "doesn't have Sample Album any more",
        "down": "can't reach Lidarr",
        "refused": "refused this key",
        "off": "can't ask Lidarr for this album any more",
    }[change]
    if change == "monitored":
        one_album.monitored = True
    elif change == "gone":
        lidarr.albums.clear()
    elif change == "replaced":  # Another album has the number now.
        one_album.mbid = "00000000-0000-4000-8000-000000000000"
    elif change == "down":
        lidarr.outage = "down"
    elif change == "refused":
        lidarr.key = "another-key"
    else:
        browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")

    page = browser.submit(page, "Add the whole album")

    assert says in page.one(".problem").get_text()
    assert "othing was sent" in page.text
    assert lidarr.sent == []
    assert requests(browser.open("/activity")) == []


def test_nothing_is_sent_if_lidarr_has_the_song_by_now(browser, one_album, lidarr):
    page = confirmation(browser)
    one_album.files = {"Missing Song"}
    check_now(browser)
    missing_page(browser)

    page = browser.submit(page, "Add the whole album")

    assert "already has this song" in page.one(".problem").get_text()
    assert lidarr.sent == []


def test_only_the_album_that_was_confirmed_is_added(browser, one_album, lidarr):
    page = confirmation(browser)
    lidarr.add_album(one_album.artist, "Even Earlier", ["Missing Song"], "1980-01-01")
    check_now(browser)
    assert "On Even Earlier" in albums(missing_page(browser))["Missing Song"]

    page = browser.submit(page, "Add the whole album")

    assert "another album" in page.one(".problem").get_text()
    assert "Add Even Earlier?" in page.title
    assert lidarr.sent == []


def test_nothing_is_sent_if_the_session_ended_meanwhile(
    browser, other_browser, tourtape, one_album, lidarr
):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    missing_page(browser)
    choose_method(browser, "either", "a sample password")
    sign_in_with_password(other_browser, "a sample password")
    page = confirmation(other_browser)
    before = len(lidarr.requests)
    lidarr.gate.clear()
    slow = Thread(target=other_browser.submit, args=[page, "Add the whole album"], daemon=True)
    slow.start()
    deadline = time.monotonic() + 8
    while len(lidarr.requests) == before:
        assert time.monotonic() < deadline
        time.sleep(0.01)

    choose_method(browser, "either", "another password")  # It ends the other sessions.
    lidarr.gate.set()
    slow.join(8)

    assert other_browser.pages[-1].path == "/sign-in"
    assert lidarr.sent == []


def test_a_search_that_fails_can_be_started_again(browser, one_album, lidarr):
    lidarr.errors["POST /command"] = FAILED

    add(browser)

    said = albums(missing_page(browser))["Missing Song"]
    assert "Lidarr is set to get Sample Album Lidarr didn't confirm the search" in said
    assert "error 500" in said
    assert "NzbDrone" not in browser.open("/missing").text
    [entry] = requests(browser.open("/activity"))
    assert "Failed" in entry

    lidarr.errors.clear()
    browser.submit(confirmation(browser), "Search again")

    assert lidarr.sent == [MONITOR, SEARCH, SEARCH]
    assert "Requested" in albums(missing_page(browser))["Missing Song"]
    assert len(requests(browser.open("/activity"))) == 2


@pytest.mark.parametrize("carried_out", [True, False])
def test_a_request_without_an_answer_is_cleared_up(browser, one_album, lidarr, carried_out):
    if carried_out:
        lidarr.loses_answers_to = {"PUT /album/monitor"}
    else:
        lidarr.errors["PUT /album/monitor"] = Response(503)

    add(browser)

    said = albums(missing_page(browser))["Missing Song"]
    assert "didn't confirm the request" in said
    assert ("Search again" if carried_out else "Add album") in said
    assert lidarr.searches == []


def test_a_stop_during_a_request_does_not_block_the_next_one(browser, tourtape, one_album, lidarr):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    page = confirmation(browser)
    before = len(lidarr.requests)
    lidarr.gate.clear()

    def press():
        with suppress(httpx2.HTTPError):  # The connection breaks.
            browser.submit(page, "Add the whole album")

    click = Thread(target=press, daemon=True)
    click.start()
    deadline = time.monotonic() + 8
    while len(lidarr.requests) == before:
        assert time.monotonic() < deadline
        time.sleep(0.01)
    tourtape.process.kill()
    lidarr.gate.set()
    click.join(8)
    tourtape.restart()

    assert "Tourtape was stopped" in requests(browser.open("/activity"))[0]
    add(browser)
    assert lidarr.searches == [["Sample Album"]]


def test_a_stop_after_the_album_was_set_is_noticed(browser, tourtape, one_album, lidarr):
    page = confirmation(browser)
    answer = lidarr.handle

    def stop_after_monitoring(request):
        response = answer(request)
        if request.method == "PUT":
            tourtape.process.kill()
        return response

    lidarr.handle = stop_after_monitoring
    with suppress(httpx2.HTTPError):
        browser.submit(page, "Add the whole album")
    lidarr.handle = answer
    tourtape.restart()

    assert "Search again" in albums(missing_page(browser))["Missing Song"]


def test_an_artist_that_lidarr_does_not_monitor_is_pointed_out(browser, one_album, lidarr):
    assert "isn't monitored" not in confirmation(browser).text
    one_album.artist.monitored = False
    check_now(browser)
    missing_page(browser)

    page = confirmation(browser)
    assert "Sample Band isn't monitored in Lidarr" in page.text
    browser.submit(page, "Add the whole album")

    assert lidarr.searches == [["Sample Album"]]
    assert not one_album.artist.monitored  # That is up to the user.


# Keeping the answers fresh


def test_a_check_asks_lidarr_again(browser, track_all, lidarr, band):
    known = lidarr.add_artist(band)
    page = track_all((band, ["Missing Song"]))
    assert albums(page) == {"Missing Song": ""}
    asked = len(lidarr.requests)
    assert browser.open(page.one("#missing")["hx-get"]).status == 204
    assert len(lidarr.requests) == asked  # Looking at pages asks nothing.

    lidarr.add_album(known, "New Album", ["Missing Song"])
    check_now(browser)

    assert "New Album" in albums(missing_page(browser))["Missing Song"]


def test_the_answers_of_another_lidarr_do_not_count(browser, one_album, lidarr, other_lidarr):
    other_lidarr.errors["GET /artist"] = FAILED  # So it says nothing itself.

    connect_lidarr(browser, other_lidarr)

    assert albums(missing_page(browser)) == {"Missing Song": ""}


def test_a_request_to_another_lidarr_does_not_count(browser, one_album, lidarr, other_lidarr, band):
    add(browser)
    known = other_lidarr.add_artist(band)
    same = other_lidarr.add_album(known, "Sample Album", ["Missing Song"], monitored=True)
    same.mbid = one_album.mbid

    connect_lidarr(browser, other_lidarr)

    said = albums(missing_page(browser))["Missing Song"]
    assert said == "Lidarr is already set to get Sample Album"


# Off, or out of reach


def test_off_means_that_lidarr_is_never_asked(browser, tourtape, one_album, lidarr):
    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    asked = len(lidarr.requests)

    tourtape.restart()
    check_now(browser)
    page = missing_page(browser)

    assert albums(page) == {"Missing Song": ""}
    assert "Lidarr is turned off" in page.text
    assert len(lidarr.requests) == asked

    browser.submit(browser.open(LIDARR_MODE), "Save", mode="ask")
    assert "Add album" in albums(missing_page(browser))["Missing Song"]


def test_nothing_more_arrives_at_lidarr_once_it_is_turned_off(browser, tourtape, one_album, lidarr):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    missing_page(browser)
    before = len(lidarr.requests)
    lidarr.gate.clear()
    browser.submit(browser.open(LIDARR_MODE), "Save", mode="ask")  # It asks Lidarr again.
    browser.wait_for("/missing", lambda _: len(lidarr.requests) > before)

    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    arrived = list(lidarr.requests)
    lidarr.gate.set()
    check_now(browser)

    assert lidarr.requests == arrived


def test_without_lidarr_missing_songs_are_only_listed(browser, track_all, lidarr, band):
    page = track_all((band, ["Missing Song"]), connected=False)

    assert albums(page) == {"Missing Song": ""}
    assert page.all(".lidarr-trouble") == []
    assert lidarr.requests == []


def test_everything_else_works_while_lidarr_is_away(
    browser, other, one_album, plex, setlistfm, lidarr, clock
):
    lidarr.outage = "down"
    plex.add_track(other, "Owned")
    setlistfm.add_show(other, "2026-06-01", ["Owned", "New One"])
    track(browser, other)

    assert marks(built_page(browser, other)) == {"Owned": "In your library", "New One": "Missing"}
    page = browser.wait_for("/missing", lambda page: page.all(".lidarr-trouble"))
    assert "can't reach Lidarr" in page.one(".lidarr-trouble").get_text()
    # What Lidarr said before still shows.
    assert "Add album" in albums(page)["Missing Song"]
    assert "Failed" not in check_now(browser).text
    missing_page(browser)  # Lidarr is asked after the check.

    lidarr.outage = None
    lidarr.add_album(lidarr.add_artist(other), "Other Album", ["New One"])
    clock.advance(minutes=15)
    page = browser.wait_for("/missing", lambda page: "Other Album" in page.text)
    assert missing_page(browser).all(".lidarr-trouble") == []


def test_one_artists_failure_does_not_stop_the_others(track_all, lidarr, band, other):
    broken = lidarr.add_artist(band)
    lidarr.errors[f"GET artistId={broken.id}"] = FAILED
    lidarr.add_album(lidarr.add_artist(other), "Other Album", ["Two"])

    page = track_all((band, ["One"]), (other, ["Two"]))

    assert albums(page) == {"One": "", "Two": "On Other Album Add album Other Album"}
    assert "about Sample Band" in page.one(".lidarr-trouble").get_text()


@pytest.mark.parametrize("wrong", [{"id": 10**30}, {"title": {"a": 1}}, {"title": "\ud800"}])
def test_an_answer_that_makes_no_sense_is_trouble_with_that_artist(
    track_all, lidarr, band, other, wrong
):
    broken = lidarr.add_artist(band)
    album = lidarr.add_album(broken, "Odd Album", ["One"])
    lidarr.errors[f"GET /album?artistId={broken.id}"] = Response.json([{**album.row(), **wrong}])
    track = album.tracks()[0] | {"albumId": wrong.get("id", album.id)}
    lidarr.errors[f"GET /track?artistId={broken.id}"] = Response.json([track])
    lidarr.add_album(lidarr.add_artist(other), "Other Album", ["Two"])

    page = track_all((band, ["One"]), (other, ["Two"]))

    assert albums(page) == {"One": "", "Two": "On Other Album Add album Other Album"}
    trouble = page.one(".lidarr-trouble").get_text()
    assert "doesn't understand" in trouble
    assert "about Sample Band" in trouble


def test_the_open_list_keeps_up_while_an_artist_has_trouble(browser, plex_tv, band):
    connect_plex(browser, plex_tv)
    track(browser, band)  # There is no setlist.fm key yet.

    page = let_time_pass(browser, "/missing", lambda page: page.all(".problem"))

    assert "every 3s" in page.one("#missing")["hx-trigger"]
