"""Whether Lidarr really searches for the albums that it was asked for."""

# The fixtures come from test_albums and test_find_albums.
# ruff: noqa: F811

import sqlite3
import time
from contextlib import closing

import pytest

from tests.fakes.lidarr import FAILED
from tests.steps import LIDARR_MODE, check_now
from tests.test_albums import (  # noqa: F401
    ADD_ONE,
    add,
    albums,
    band,
    confirmation,
    missing_page,
    one_album,
    other,
    requests,
    submit_ticked,
    track_all,
)
from tests.test_find_albums import add_with_everything, two_new  # noqa: F401

NEW_COLUMNS = {
    "since",
    "album_artist_mbid",
    "by_lidarr",
    "searched_before",
    "files_before",
    "refreshed",
    "set_again",
    "searches",
    "command_id",
    "command_at",
}
OLD_MIGRATIONS = ["071-album-searches", "072-album-arrivals", "074-watch-only-the-library"]
ACCEPTED = "Lidarr accepted the album"
SEARCHED = "Lidarr searched for the album"
NO_SEARCH = "Lidarr shows no search for it"


def activity_says(browser, words: str, **step: float) -> str:
    """Lets time pass until Activity says this about the newest album request."""
    deadline = time.monotonic() + browser.patience_seconds
    while True:
        said = requests(browser.open("/activity"))[0]
        if words in said:
            return said
        assert time.monotonic() < deadline, said
        browser.app.clock.advance(**(step or {"seconds": 5}))
        browser.app.clock.app_is_done(1)


def settle(browser, times: int = 20, **step: float) -> None:
    """Gives Tourtape the chance to do more than it should."""
    for _ in range(times):
        browser.app.clock.advance(**(step or {"seconds": 30}))
        assert browser.app.clock.app_is_done(20)


@pytest.fixture
def garage(track_all, lidarr, musicbrainz, band):
    """An album that Lidarr lacks. The test decides whether it has the artist."""

    def ready():
        lidarr.can_find(band, musicbrainz.add_album(band, "Garage", ["Lost"]), "Garage")
        track_all((band, ["Lost"]))

    return ready


@pytest.mark.parametrize("read_lately", [True, False])
def test_a_new_album_by_a_known_artist_is_searched_once(browser, garage, lidarr, band, read_lately):
    artist = lidarr.add_artist(band)
    lidarr.read_lately = read_lately
    garage()

    add(browser, "Lost")

    activity_says(browser, SEARCHED)
    settle(browser)
    lidarr.rescan(artist)  # Lidarr's own search must not follow days later.
    assert lidarr.searches == [["Garage"]]
    assert "Requested" in albums(missing_page(browser))["Lost"]


def test_an_album_by_a_new_artist_does_not_wait_for_the_scan(browser, garage, lidarr):
    garage()

    add(browser, "Lost")

    activity_says(browser, SEARCHED)
    lidarr.finish_adding(lidarr.artists[0])
    settle(browser)
    assert lidarr.searches == [["Garage"]]
    assert lidarr.monitored == ["Garage"]


def test_the_search_waits_until_lidarr_has_read_the_album(browser, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    lidarr.is_slow = True

    add(browser, "Lost")
    settle(browser)

    assert [command["name"] for command in lidarr.commands] == ["RefreshArtist"]
    assert ACCEPTED in requests(browser.open("/activity"))[0]
    lidarr.is_slow = False
    lidarr.finish()
    activity_says(browser, SEARCHED)
    assert lidarr.searches == [["Garage"]]


def test_an_album_that_lidarr_forgot_to_read_is_read(browser, garage, lidarr, band):
    """It came while Lidarr was in the middle of reading the artist."""
    lidarr.add_artist(band)
    garage()
    push = lidarr._push
    lidarr._push = lambda name, **body: None if name == "RefreshArtist" else push(name, **body)

    add(browser, "Lost")

    activity_says(browser, SEARCHED)
    assert [command["name"] for command in lidarr.commands] == ["RefreshAlbum", "AlbumSearch"]


def test_an_album_that_can_not_be_read_is_not_searched(browser, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    lidarr._carry_out = lambda command: command.update(status="failed")

    add(browser, "Lost")

    assert "couldn't read" in activity_says(browser, "Failed")
    assert "Search again" in albums(missing_page(browser))["Lost"]
    assert "AlbumSearch" not in [command["name"] for command in lidarr.commands]


def test_everything_by_a_new_artist_is_left_to_lidarr(browser, two_new, lidarr):
    add_with_everything(browser, browser.open("/missing/add"), *two_new.values())
    missing_page(browser)
    settle(browser)
    assert lidarr.searches == []

    lidarr.finish_adding(lidarr.artists[0])

    activity_says(browser, SEARCHED)
    settle(browser)
    assert sorted(lidarr.searches) == [["First"], ["Second"]]


def test_everything_that_lidarr_never_searches_is_asked_for_once(browser, two_new, lidarr):
    """Such as when it is set to never scan the folder after reading an artist."""
    first, _ = two_new.values()
    add_with_everything(browser, browser.open("/missing/add"), first)

    activity_says(browser, SEARCHED, minutes=5)

    assert lidarr.searches == [["First"]]


def test_several_albums_by_a_new_artist_are_each_searched_once(browser, two_new, lidarr):
    submit_ticked(browser, browser.open("/missing/add"), *two_new.values())
    missing_page(browser)

    browser.wait_for("/activity", lambda _: settle(browser, 1) or len(lidarr.searches) == 2)
    lidarr.finish_adding(lidarr.artists[0])
    settle(browser)

    assert sorted(lidarr.searches) == [["First"], ["Second"]]


def test_a_search_without_indexers_is_tried_twice_and_then_shown(browser, one_album, lidarr):
    lidarr.indexers = 0

    add(browser)

    assert NO_SEARCH in activity_says(browser, "Failed")
    settle(browser)
    assert [command["name"] for command in lidarr.commands] == ["AlbumSearch"] * 2
    said = albums(missing_page(browser))["Missing Song"]
    assert NO_SEARCH in said
    assert "Search again" in said

    lidarr.indexers = 1
    browser.submit(confirmation(browser), ADD_ONE)
    activity_says(browser, SEARCHED)
    assert lidarr.searches == [["Sample Album"]]


def test_a_failed_search_is_forgotten_once_lidarr_has_the_song(browser, one_album, lidarr):
    lidarr.indexers = 0
    add(browser)
    activity_says(browser, "Failed")

    one_album.files = {"Missing Song"}  # Such as from a feed.
    check_now(browser)

    said = albums(missing_page(browser))["Missing Song"]
    assert "Lidarr already has this song" in said
    assert NO_SEARCH not in said


def test_a_slow_search_is_not_started_again(browser, one_album, lidarr):
    lidarr.is_slow = True

    add(browser)
    settle(browser, minutes=5)

    assert len(lidarr.commands) == 1
    assert ACCEPTED in requests(browser.open("/activity"))[0]
    lidarr.finish()
    activity_says(browser, SEARCHED, minutes=5)


def test_an_earlier_search_does_not_count(browser, one_album, lidarr):
    one_album.searched = "2020-01-01T00:00:00Z"
    lidarr.indexers = 0

    add(browser)

    assert NO_SEARCH in activity_says(browser, "Failed")


def test_a_search_goes_on_after_a_restart(browser, tourtape, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    lidarr.is_slow = True
    add(browser, "Lost")
    settle(browser, 2)

    tourtape.stop()
    lidarr.is_slow = False
    lidarr.finish()
    tourtape.start()

    activity_says(browser, SEARCHED)
    assert lidarr.searches == [["Garage"]]


def test_a_search_whose_answer_got_lost_is_recognised(browser, one_album, lidarr):
    lidarr.loses_answers_to = {"POST /command"}

    add(browser)

    activity_says(browser, SEARCHED)
    settle(browser)
    assert lidarr.searches == [["Sample Album"]]


def test_lidarr_out_of_reach_only_delays_the_search(browser, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    lidarr.errors["GET /command"] = FAILED

    add(browser, "Lost")
    settle(browser, 5)
    assert lidarr.searches == []
    lidarr.errors.clear()

    activity_says(browser, SEARCHED)
    assert lidarr.searches == [["Garage"]]


@pytest.mark.parametrize("is_slow", [True, False])
def test_files_from_before_do_not_count_as_a_search(browser, one_album, lidarr, is_slow):
    one_album.files = {"Another Song"}
    lidarr.indexers = 0
    lidarr.is_slow = is_slow

    add(browser)
    settle(browser, 5)

    assert SEARCHED not in requests(browser.open("/activity"))[0]
    lidarr.is_slow = False
    lidarr.finish()
    assert NO_SEARCH in activity_says(browser, "Failed")


def test_new_files_count_as_a_search(browser, one_album, lidarr):
    """Lidarr can lose the time of a search, but not what it found."""
    lidarr.is_slow = True
    add(browser)
    browser.wait_for("/activity", lambda _: lidarr.commands)

    one_album.files = {"Missing Song"}
    lidarr.commands.clear()

    activity_says(browser, SEARCHED)
    assert lidarr.commands == []


def test_a_long_queue_in_lidarr_is_waited_for(browser, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    lidarr.is_slow = True
    add(browser, "Lost")

    settle(browser, 20, minutes=5)

    assert ACCEPTED in requests(browser.open("/activity"))[0]
    lidarr.is_slow = False
    lidarr.finish()
    activity_says(browser, SEARCHED, minutes=5)
    assert lidarr.searches == [["Garage"]]


def test_a_hiccup_does_not_use_up_the_only_reading(browser, garage, lidarr, band):
    lidarr.add_artist(band)
    garage()
    push = lidarr._push
    lidarr._push = lambda name, **body: None if name == "RefreshArtist" else push(name, **body)
    lidarr.errors["POST /command"] = FAILED

    add(browser, "Lost")
    settle(browser, 3)
    lidarr.errors.clear()

    activity_says(browser, SEARCHED)
    assert lidarr.searches == [["Garage"]]


@pytest.mark.parametrize("has_searched", [True, False])
def test_after_days_without_tourtape_it_looks_once_and_sends_nothing(
    browser, tourtape, garage, lidarr, band, has_searched
):
    lidarr.add_artist(band)
    garage()
    lidarr.is_slow = True
    add(browser, "Lost")
    settle(browser, 2)
    tourtape.stop()
    lidarr.is_slow = False
    lidarr.finish()
    if has_searched:
        lidarr.albums[0].searched = "2026-07-01T13:00:00Z"
    sent = len(lidarr.sent)

    browser.app.clock.advance(hours=30)
    tourtape.start()

    activity_says(browser, SEARCHED if has_searched else "a day")
    settle(browser)
    assert len(lidarr.sent) == sent


def test_many_albums_are_not_asked_about_all_the_time(browser, tourtape, one_album, lidarr):
    lidarr.is_slow = True
    add(browser)
    browser.wait_for("/activity", lambda _: lidarr.commands)
    tourtape.stop()
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn:
        names = [row[1] for row in conn.execute("PRAGMA table_info(album_requests)")]
        columns = ", ".join(name for name in names if name != "id")
        conn.executemany(
            f"INSERT INTO album_requests ({columns}) SELECT {columns} FROM album_requests"
            " WHERE id = (SELECT min(id) FROM album_requests) AND ?",
            [(True,)] * 59,
        )
        conn.commit()

    def looks() -> int:
        return sum(request.path.endswith("/command") for request in lidarr.requests)

    before = looks()
    tourtape.start()
    browser.wait_for("/activity", lambda _: looks() >= before + 60)
    settle(browser, 10, seconds=10)

    assert looks() <= before + 120


@pytest.mark.parametrize("change", ["off", "removed"])
def test_no_search_for_what_the_user_took_back(browser, garage, lidarr, band, change):
    lidarr.add_artist(band)
    garage()
    lidarr.is_slow = True
    add(browser, "Lost")
    settle(browser, 2)

    if change == "off":
        browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    else:
        lidarr.albums.clear()
    lidarr.is_slow = False
    lidarr.finish()
    settle(browser)

    assert lidarr.searches == []
    if change == "off":
        assert "a day" in activity_says(browser, "Failed", hours=5)
        browser.submit(browser.open(LIDARR_MODE), "Save", mode="ask")
        settle(browser)
        assert lidarr.searches == []
    else:
        activity_says(browser, "Failed")


@pytest.mark.parametrize("was_searched", [True, False])
def test_requests_from_before_the_update_are_only_looked_at(
    browser, tourtape, one_album, lidarr, was_searched
):
    """Earlier versions took it for granted that Lidarr searches."""
    add(browser)
    activity_says(browser, SEARCHED)
    lidarr.searches.clear()
    if not was_searched:
        one_album.searched = None
    tourtape.stop()
    sent = len(lidarr.sent)
    columns = "asked_at, artist_mbid, artist_name, song, album_mbid, album_title, state"
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn:
        old = {row[1] for row in conn.execute("PRAGMA table_info(album_requests)")}
        for column in old & NEW_COLUMNS:
            conn.execute(f"ALTER TABLE album_requests DROP COLUMN {column}")
        conn.execute("DELETE FROM migrations WHERE name IN (?, ?, ?)", OLD_MIGRATIONS)
        conn.execute("DROP TABLE album_arrivals")
        conn.execute(  # It comes first, so that it isn't the newest on Activity.
            f"INSERT INTO album_requests (id, {columns}, address)"
            f" SELECT 0, {columns}, 'http://other:8686' FROM album_requests"
        )
        conn.commit()
    tourtape.start()

    activity_says(browser, SEARCHED if was_searched else NO_SEARCH)

    settle(browser)
    assert len(lidarr.sent) == sent
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn:
        elsewhere = conn.execute("SELECT state, searches FROM album_requests WHERE id = 0")
        assert elsewhere.fetchone() == ("searching", 0)
    assert ("Search again" in albums(missing_page(browser))["Missing Song"]) != was_searched


def test_an_old_request_ends_although_lidarr_is_off(browser, tourtape, one_album, lidarr):
    add(browser)
    activity_says(browser, SEARCHED)
    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    tourtape.stop()
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn:
        conn.execute("UPDATE album_requests SET state = 'accepted', since = NULL")  # As migrated.
        conn.commit()
    tourtape.start()

    activity_says(browser, "a day", hours=5)


def test_an_album_that_a_refresh_unmonitors_is_set_again_and_searched(
    browser, garage, lidarr, band
):
    """Lidarr saves the artist's albums as they were before the user asked for this one."""
    artist = lidarr.add_artist(band)
    album = lidarr.add_album(artist, "Garage", ["Lost"])
    garage()
    lidarr.is_slow = True
    lidarr._push("RefreshArtist", artistIds=[artist.id])
    add(browser, "Lost")
    settle(browser, 3)
    assert lidarr.searches == []

    lidarr.is_slow = False
    lidarr.finish()

    activity_says(browser, SEARCHED)
    assert album.monitored
    assert lidarr.searches == [["Garage"]]


def test_an_album_that_does_not_stay_monitored_is_set_again_only_once(
    browser, garage, lidarr, band
):
    artist = lidarr.add_artist(band)
    album = lidarr.add_album(artist, "Garage", ["Lost"])
    garage()
    lidarr._push("RefreshArtist", artistIds=[artist.id])
    answer = lidarr.handle

    def handle(request):
        response = answer(request)
        if len(lidarr.sent) > 1:
            album.monitored = False  # It gets lost again.
        return response

    lidarr.errors["GET /command"] = FAILED
    lidarr.handle = handle
    add(browser, "Lost")
    album.monitored = False
    lidarr.errors.clear()

    assert "isn't monitored" in activity_says(browser, "Failed")
    settle(browser)
    assert lidarr.sent == ["PUT /api/v1/album/monitor"] * 2
    assert lidarr.searches == []


def test_an_album_that_the_user_unmonitored_is_not_set_again(browser, one_album, lidarr):
    lidarr.errors["GET /command"] = FAILED
    add(browser)

    one_album.monitored = False
    lidarr.errors.clear()

    assert "isn't monitored" in activity_says(browser, "Failed")
    assert lidarr.sent == ["PUT /api/v1/album/monitor"]
    assert not one_album.monitored


def test_no_second_search_for_an_album_that_the_user_unmonitored(browser, one_album, lidarr):
    lidarr.indexers = 0
    add(browser)
    browser.wait_for("/activity", lambda _: lidarr.commands)

    one_album.monitored = False

    assert "isn't monitored" in activity_says(browser, "Failed")
    assert len(lidarr.commands) == 1
    assert not one_album.monitored


def test_a_clock_that_is_set_back_does_not_end_a_request(browser, one_album, lidarr):
    lidarr.is_slow = True
    add(browser)
    settle(browser, 2)

    browser.app.clock.advance(hours=-3)
    settle(browser, 3)

    assert ACCEPTED in requests(browser.open("/activity"))[0]
    lidarr.finish()
    # What waits for a time goes on once the clock shows it again.
    activity_says(browser, SEARCHED, minutes=10)
    assert lidarr.searches == [["Sample Album"]]


def test_a_long_search_for_everything_is_waited_for(browser, two_new, lidarr):
    first, _ = two_new.values()
    add_with_everything(browser, browser.open("/missing/add"), first)
    artist = lidarr.artists[0]
    lidarr.is_slow = True
    lidarr._push("MissingAlbumSearch", artistId=artist.id)
    artist.is_new = False

    settle(browser, 20, minutes=10)

    assert "AlbumSearch" not in [command["name"] for command in lidarr.commands]


@pytest.mark.parametrize("everything", [True, False])
def test_a_second_album_that_lidarr_added_itself_is_searched_too(
    browser, two_new, lidarr, everything
):
    """Lidarr was told of it along with the artist, and has set it before Tourtape gets there."""
    first, second = two_new.values()
    answer = lidarr.handle

    def handle(request):
        response = answer(request)
        if request.method == "POST" and request.path.endswith("/album"):
            album = lidarr.add_album(lidarr.artists[0], "Second", ["Two"], monitored=True)
            album.mbid = second
        return response

    page = browser.open("/missing/add")
    lidarr.handle = handle
    if everything:
        add_with_everything(browser, page, first, second)
    else:
        submit_ticked(browser, page, first, second)
    missing_page(browser)

    deadline = time.monotonic() + browser.patience_seconds
    while len(lidarr.searches) < 2:  # Although Lidarr never gets to its own search.
        assert time.monotonic() < deadline, lidarr.searches
        settle(browser, 1, minutes=5)
    settle(browser)

    assert sorted(lidarr.searches) == [["First"], ["Second"]]
    assert len(requests(browser.open("/activity"))) == 2
