"""Whether a song is matched soon after its album arrived in Plex."""

# The fixtures come from test_albums.
# ruff: noqa: F811

import sqlite3
import time
from contextlib import closing

import pytest

from tests.fakes.plex import FAILED as PLEX_FAILED
from tests.fakes.setlistfm import song
from tests.steps import LIDARR_MODE, check_now, is_checking, let_time_pass, marks, rebuild
from tests.test_album_searches import SEARCHED, activity_says, settle
from tests.test_albums import (  # noqa: F401
    add,
    band,
    missing_page,
    one_album,
    other,
    track_all,
)

THERE = "In your library"


def plex_looks(plex) -> int:
    """How often Tourtape looked at the tracks in Plex."""
    return sum(r.path.endswith("/all") and r.query.get("type") == "10" for r in plex.requests)


def check_after_setting_back(browser) -> None:
    """This wakes the thread that waits for a time. The check then waits for setlist.fm, which
    takes up to a minute after the clock was set back."""
    browser.submit(browser.open("/activity"), "Check now")
    let_time_pass(browser, "/activity", lambda page: not is_checking(page), seconds=5)


def looks_again(browser, plex, times: int = 3) -> None:
    """Checks that it looks so often within half an hour. Slow computers get time for it."""
    before, start = plex_looks(plex), browser.app.clock.moment
    while plex_looks(plex) < before + times:
        browser.app.clock.advance(seconds=20)
        assert browser.app.clock.app_is_done(20)
        assert (browser.app.clock.moment - start).total_seconds() <= 30 * 60


def request(browser, title: str = "Missing Song") -> None:
    add(browser, title)
    activity_says(browser, SEARCHED)


def mark_of(browser, artist, title: str = "Missing Song") -> str:
    return marks(browser.open(f"/artists/{artist.mbid}"))[title]


def until_there(browser, artist, title: str = "Missing Song", **step: float) -> None:
    deadline = time.monotonic() + browser.patience_seconds
    while THERE not in (said := mark_of(browser, artist, title)):
        assert time.monotonic() < deadline, said
        browser.app.clock.advance(**(step or {"seconds": 5}))
        browser.app.clock.app_is_done(20)
        time.sleep(0.1)  # After reading all artists, Plex gets a rest in real time.


def test_a_song_is_matched_soon_after_its_arrival(browser, one_album, plex, band):
    request(browser)
    settle(browser, 10)
    assert THERE not in mark_of(browser, band)

    one_album.files = {"Missing Song", "Another"}
    settle(browser, 5, seconds=20)
    plex.add_track(band, "Missing Song")
    before = browser.app.clock.moment
    until_there(browser, band)

    assert (browser.app.clock.moment - before).total_seconds() <= 60
    # The page shows the match a moment before the playlist is there.
    browser.wait_for("/activity", lambda _: plex.playlists and plex.playlists[0].songs)
    assert [playlist.songs for playlist in plex.playlists] == [["Missing Song"]]


def test_songs_that_plex_adds_one_by_one_are_all_matched(browser, track_all, lidarr, plex, band):
    album = lidarr.add_album(lidarr.add_artist(band), "Sample Album", ["One", "Two"])
    track_all((band, ["One", "Two"]))
    request(browser, "One")

    album.files = {"One", "Two"}
    plex.add_track(band, "One")
    until_there(browser, band, "One")
    settle(browser, 20)
    plex.add_track(band, "Two")

    until_there(browser, band, "Two", seconds=30)


def test_a_cover_by_an_artist_who_is_new_to_plex_is_matched(browser, track_all, lidarr, plex, band):
    borrowed = song("Borrowed", cover="First Singer")
    singer = plex.add_artist("First Singer", borrowed["cover"]["mbid"])
    plex.sections["1"].artists.remove(singer)
    album = lidarr.add_album(lidarr.add_artist(singer), "Firsts", ["Borrowed"])
    track_all((band, [borrowed]))
    request(browser, "Borrowed")

    album.files = {"Borrowed"}
    settle(browser, 5, seconds=20)
    plex.sections["1"].artists.append(singer)
    plex.add_track(singer, "Borrowed", album="Firsts")

    until_there(browser, band, "Borrowed")


def test_an_arrival_is_noticed_after_a_restart(browser, tourtape, one_album, plex, band):
    request(browser)
    tourtape.stop()
    one_album.files = {"Missing Song"}
    plex.add_track(band, "Missing Song")
    browser.app.clock.advance(minutes=30)
    tourtape.start()

    until_there(browser, band)


def test_an_arrival_is_noticed_after_plex_was_away(browser, one_album, plex, band):
    request(browser)
    plex.maintenance = True
    one_album.files = {"Missing Song"}
    settle(browser, 10)
    plex.add_track(band, "Missing Song")

    plex.maintenance = False

    until_there(browser, band)


def test_looking_gets_rarer_and_ends(browser, one_album, plex, band):
    plex.add_track(band, "Old", album="Older")
    request(browser)

    def looks(times: int, **step: float) -> int:
        before = plex_looks(plex)
        for _ in range(times):
            settle(browser, 1, **step)
        return plex_looks(plex) - before

    # A slow computer misses some, as the clock runs on.
    assert 2 <= looks(20, seconds=5) <= 21  # Every 5 seconds, for 2 minutes.
    looks(3, seconds=20)
    assert 1 <= looks(12, seconds=10) <= 7  # Every 20 seconds, for 5 minutes.
    looks(4, seconds=20)
    assert 2 <= looks(24, seconds=15) <= 7  # Every minute, for 15.
    looks(4, minutes=1)
    assert 2 <= looks(30, minutes=1) <= 7  # Every 5 minutes, for 2 hours.
    looks(8, minutes=10)
    assert 2 <= looks(24, minutes=15) <= 7  # Every hour, for 3 days.
    looks(15, hours=5)
    assert looks(10, hours=3) <= 4  # Only for the daily check.


def test_it_ends_once_the_song_is_there(browser, one_album, lidarr, plex, band):
    request(browser)
    one_album.files = {"Missing Song"}
    plex.add_track(band, "Missing Song")
    until_there(browser, band)
    settle(browser, 5, seconds=20)
    before = plex_looks(plex)

    settle(browser, 20, seconds=20)

    assert plex_looks(plex) == before
    assert lidarr.searches == [["Sample Album"]]


def test_the_playlist_is_not_rebuilt_while_nothing_changes(browser, one_album, plex, band):
    """One look is one listing, but a rebuild asks for more."""
    plex.add_track(band, "Something Else", album="Older")
    request(browser)
    one_album.files = {"Missing Song"}
    settle(browser, 5, seconds=20)
    before = plex_looks(plex)

    settle(browser, 10, seconds=60)

    browser.wait_for("/missing", lambda page: "every 60s" in page.one("#missing")["hx-trigger"])
    assert plex_looks(plex) - before <= 11


def test_it_ends_when_the_artist_is_not_tracked_any_more(browser, one_album, plex, band):
    request(browser)
    browser.submit(browser.open("/artists"), f"Track {band.name}")  # The same switch.
    settle(browser, 3, seconds=20)
    before = plex_looks(plex)

    settle(browser, 10)

    assert plex_looks(plex) == before


def test_an_arrival_is_noticed_although_lidarr_is_off(browser, one_album, plex, band):
    request(browser)
    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    settle(browser, 3, seconds=20)

    plex.add_track(band, "Missing Song")

    until_there(browser, band)


@pytest.mark.parametrize("had", [["Old"], []])
def test_the_rest_of_an_album_that_came_late_is_found_soon(
    browser, track_all, lidarr, plex, band, had
):
    lidarr.add_album(lidarr.add_artist(band), "Sample Album", ["One", "Two"])
    for title in had:
        plex.add_track(band, title, album="Older")
    track_all((band, [*had, "One", "Two"]))
    request(browser, "One")
    settle(browser, 12, minutes=30)  # By now it looks only once an hour.
    plex.add_track(band, "One")
    until_there(browser, band, "One", minutes=10)

    plex.add_track(band, "Two")
    before = browser.app.clock.moment
    until_there(browser, band, "Two")

    assert (browser.app.clock.moment - before).total_seconds() <= 120


def test_what_was_waited_for_before_an_update_goes_on(browser, tourtape, one_album, plex, band):
    request(browser)
    tourtape.stop()
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn:
        conn.execute("DELETE FROM migrations WHERE name = '074-watch-only-the-library'")
        for column in (
            "address TEXT NOT NULL DEFAULT 'http://lidarr:8686'",
            "files_before INTEGER NOT NULL DEFAULT 0",
            "in_lidarr INTEGER NOT NULL DEFAULT 0",
        ):
            conn.execute(f"ALTER TABLE album_arrivals ADD COLUMN {column}")
        conn.commit()
    tourtape.start()

    plex.add_track(band, "Missing Song")

    until_there(browser, band)


def test_a_new_request_is_looked_at_often_again(browser, one_album, plex):
    """Although the last look at the same album was an hour before the next one."""
    request(browser)
    settle(browser, 8, hours=1)
    one_album.monitored = False
    browser.app.clock.advance(minutes=5)
    check_now(browser)
    missing_page(browser)
    request(browser)

    looks_again(browser, plex)


@pytest.mark.parametrize("fails", [True, False])
def test_albums_that_arrive_together_need_few_rebuilds(
    browser, track_all, lidarr, plex, band, fails
):
    known, titles = lidarr.add_artist(band), ["One", "Two", "Three", "Four", "Five"]
    theirs = [lidarr.add_album(known, f"Album {title}", [title]) for title in titles]
    plex.add_track(band, "Old", album="Older")
    track_all((band, ["Old", *titles]))
    for title in titles:
        request(browser, title)
    for album, title in zip(theirs, titles, strict=True):
        album.files = {title}
        plex.add_track(band, title, album=album.title)
    if fails:
        plex.changes_left = {"PUT": 0}
    before = sum(r.method == "PUT" for r in plex.requests)

    settle(browser, 60, seconds=5)

    if not fails:
        for title in titles:
            until_there(browser, band, title)
    assert sum(r.method == "PUT" for r in plex.requests) - before <= 5  # One for each song.


def test_files_that_came_before_the_search_was_seen_count(
    browser, tourtape, one_album, lidarr, plex, band
):
    one_album.files = {"Another"}
    lidarr.is_slow = True
    add(browser)
    browser.wait_for("/activity", lambda _: lidarr.commands)
    tourtape.stop()
    lidarr.finish()
    one_album.files = {"Another", "Missing Song"}
    plex.add_track(band, "Missing Song")
    browser.app.clock.advance(minutes=10)
    tourtape.start()

    until_there(browser, band)


def test_a_second_entry_for_the_artist_is_noticed(browser, one_album, plex, band):
    plex.add_track(band, "Something Else", album="Older")
    request(browser)
    one_album.files = {"Missing Song"}
    settle(browser, 5, seconds=20)

    plex.add_track(plex.add_artist("Sample Band", band.mbid), "Missing Song")

    until_there(browser, band, seconds=30)


def test_nothing_is_asked_once_the_song_was_found_elsewhere(browser, one_album, lidarr, plex, band):
    request(browser)
    plex.add_track(band, "Missing Song", album="Elsewhere")
    rebuild(browser, band)
    settle(browser, 5, seconds=20)
    before = plex_looks(plex)

    settle(browser, 20)

    assert plex_looks(plex) == before


def test_plex_is_not_asked_all_the_time_while_it_is_away(browser, one_album, plex):
    request(browser)
    plex.maintenance = True
    settle(browser, 5, seconds=20)
    before = len(plex.requests)

    time.sleep(0.5)  # The clock stands still.
    assert len(plex.requests) <= before + 10
    settle(browser, 9, seconds=20)

    assert len(plex.requests) <= before + 40


def test_two_artists_who_wait_for_albums_by_the_same_one(
    browser, track_all, lidarr, plex, band, other
):
    alpha, beta = song("Alpha", cover="First Singer"), song("Beta", cover="First Singer")
    singer = plex.add_artist("First Singer", alpha["cover"]["mbid"])
    plex.add_track(singer, "Old")
    known = lidarr.add_artist(singer)
    first = lidarr.add_album(known, "Album A", ["Alpha"])
    second = lidarr.add_album(known, "Album B", ["Beta"])
    track_all((band, [alpha]), (other, [beta]))
    request(browser, "Alpha")
    request(browser, "Beta")
    plex.add_track(singer, "Alpha", album="Album A")
    plex.add_track(singer, "Beta", album="Album B")

    first.files = {"Alpha"}
    until_there(browser, band, "Alpha")
    second.files = {"Beta"}

    until_there(browser, other, "Beta")


def test_taking_back_that_a_song_is_ignored_goes_on_waiting(browser, one_album, lidarr, plex, band):
    request(browser)
    page = browser.submit(browser.open("/missing"), "Ignore Missing Song")
    settle(browser, 5)
    before = plex_looks(plex)
    settle(browser, 5)
    assert plex_looks(plex) == before

    browser.submit(page, "Undo")
    one_album.files = {"Missing Song"}
    settle(browser, 5, seconds=20)
    plex.add_track(band, "Missing Song")

    until_there(browser, band)


def test_an_artist_who_just_came_to_plex_is_found_at_once(browser, track_all, lidarr, plex, band):
    """Although Tourtape read the artists a moment ago."""
    borrowed = song("Borrowed", cover="First Singer")
    singer = plex.add_artist("First Singer", borrowed["cover"]["mbid"])
    plex.sections["1"].artists.remove(singer)
    album = lidarr.add_album(lidarr.add_artist(singer), "Firsts", ["Borrowed"])
    track_all((band, [borrowed]))
    request(browser, "Borrowed")
    rebuild(browser, band)  # Which reads them.
    album.files = {"Borrowed"}
    settle(browser, 3, seconds=20)

    plex.sections["1"].artists.append(singer)
    plex.add_track(singer, "Borrowed", album="Firsts")
    before = browser.app.clock.moment
    until_there(browser, band, "Borrowed")

    assert (browser.app.clock.moment - before).total_seconds() <= 120


def test_waiting_goes_on_after_the_clock_was_set_back(browser, one_album, plex):
    request(browser)
    settle(browser, 5, seconds=20)
    browser.app.clock.advance(hours=-3)
    check_after_setting_back(browser)

    looks_again(browser, plex)  # The clock is only right again after 3 hours.


def test_a_clock_that_is_set_back_a_little_delays_nothing(browser, one_album, plex, band):
    plex.add_track(band, "Old", album="Older")
    request(browser)
    settle(browser, 21, minutes=5)  # By now it looks every 5 minutes.
    browser.app.clock.advance(minutes=-50)
    check_after_setting_back(browser)

    looks_again(browser, plex, times=1)


def test_an_artist_whom_plex_can_not_list_does_not_hold_up_the_others(
    browser, track_all, lidarr, plex, band, other
):
    first = lidarr.add_album(lidarr.add_artist(band), "Album A", ["Alpha"])
    second = lidarr.add_album(lidarr.add_artist(other), "Album B", ["Beta"])
    plex.add_track(other, "Old")
    track_all((band, ["Alpha"]), (other, ["Old", "Beta"]))
    request(browser, "Alpha")
    request(browser, "Beta")
    answer, failed = plex.handle, []

    def handle(asked):
        if asked.query.get("type") == "10" and asked.query.get("artist.id") == band.key:
            failed.append(asked)
            return PLEX_FAILED
        return answer(asked)

    plex.handle = handle
    first.files = {"Alpha"}
    browser.wait_for("/activity", lambda _: settle(browser, 1, seconds=20) or failed)
    second.files = {"Beta"}
    settle(browser, 9, seconds=20)
    plex.add_track(other, "Beta", album="Album B")
    before = browser.app.clock.moment

    until_there(browser, other, "Beta")

    assert (browser.app.clock.moment - before).total_seconds() <= 180


def test_a_song_that_was_ignored_while_its_album_arrived(browser, track_all, lidarr, plex, band):
    album = lidarr.add_album(lidarr.add_artist(band), "Sample Album", ["One", "Two"])
    track_all((band, ["One", "Two"]))
    request(browser, "One")
    page = browser.submit(browser.open("/missing"), "Ignore Two")
    album.files = {"One", "Two"}
    plex.add_track(band, "One")
    plex.add_track(band, "Two")
    until_there(browser, band, "One")
    settle(browser, 3, seconds=20)

    browser.submit(page, "Undo")

    until_there(browser, band, "Two")


def test_reading_all_artists_leaves_plex_time_to_rest(browser, track_all, lidarr, plex, band):
    """As it can take long, and many artists can be new to Plex."""
    songs = [song(f"Song {n}", cover=f"Singer {n}") for n in range(5)]
    for number, borrowed in enumerate(songs):
        singer = plex.add_artist(f"Singer {number}", borrowed["cover"]["mbid"])
        plex.sections["1"].artists.remove(singer)
        lidarr.add_album(lidarr.add_artist(singer), f"Album {number}", [f"Song {number}"])
    track_all((band, songs))
    for number in range(5):
        request(browser, f"Song {number}")
    answer, readings = plex.handle, []

    def handle(asked):
        if asked.query.get("type") == "8":
            readings.append(asked)
            time.sleep(0.3)
        return answer(asked)

    plex.handle = handle
    started = time.monotonic()
    settle(browser, 100, seconds=5)

    # Without a rest, about ten would fit.
    assert 1 <= len(readings) <= 2 + (time.monotonic() - started) / 3


def test_a_scan_that_goes_on_is_not_followed_track_by_track(browser, one_album, plex, band):
    plex.add_track(band, "Old", album="Older")
    request(browser)
    settle(browser, 3, seconds=20)

    def listings() -> int:
        """Unlike `plex_looks`, this counts a long listing once, and not each of its pages."""
        return sum(
            r.query.get("type") == "10" and r.headers["x-plex-container-start"] == "0"
            for r in plex.requests
        )

    before, answer = listings(), plex.handle

    def handle(asked):
        time.sleep(0.05)  # So that each look finds something new.
        return answer(asked)

    plex.handle = handle
    newest = plex.add_track(band, "Track", album="Newer")
    browser.app.clock.advance(minutes=1)
    browser.wait_for("/activity", lambda _: listings() > before)

    for number in range(60):
        time.sleep(0.05)
        browser.app.clock.advance(seconds=0.05)  # Less than the pause between two looks.
        added = plex.add_track(band, f"Track {number}", album="Newer")
        plex.remove_track(newest)  # Only to keep the listing short.
        newest = added

    assert 1 <= listings() - before <= 4  # Two for a look and the rebuild after it.


def test_a_new_artist_is_found_although_the_token_of_plex_changed(
    browser, track_all, lidarr, plex, plex_tv, band
):
    borrowed = song("Borrowed", cover="First Singer")
    singer = plex.add_artist("First Singer", borrowed["cover"]["mbid"])
    plex.sections["1"].artists.remove(singer)
    lidarr.add_album(lidarr.add_artist(singer), "Firsts", ["Borrowed"])
    track_all((band, [borrowed]))
    request(browser, "Borrowed")
    rebuild(browser, band)  # Which reads the artists.

    plex.token = "another-made-up-token"
    plex_tv.offer(plex)
    plex.sections["1"].artists.append(singer)
    plex.add_track(singer, "Borrowed", album="Firsts")
    before = browser.app.clock.moment
    until_there(browser, band, "Borrowed")

    assert (browser.app.clock.moment - before).total_seconds() <= 120
