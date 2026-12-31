"""Whether a song is matched soon after Lidarr got its album."""

# The fixtures come from test_albums.
# ruff: noqa: F811

import time

import pytest

from tests.fakes.setlistfm import song
from tests.steps import LIDARR_MODE, check_now, marks, rebuild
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


def lidarr_looks(lidarr) -> int:
    """How often Tourtape looked for the album in Lidarr."""
    return sum("foreignAlbumId" in r.query for r in lidarr.requests if r.path.endswith("/album"))


def plex_looks(plex) -> int:
    """How often Tourtape looked at the tracks in Plex."""
    return sum(r.path.endswith("/all") and r.query.get("type") == "10" for r in plex.requests)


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
        time.sleep(0.03)


def test_a_song_is_matched_within_a_minute_of_its_arrival(browser, one_album, plex, band):
    request(browser)
    settle(browser, 10)
    assert THERE not in mark_of(browser, band)

    one_album.files = {"Missing Song", "Another"}
    settle(browser, 5, seconds=20)
    plex.add_track(band, "Missing Song")
    before = browser.app.clock.moment
    until_there(browser, band)

    assert (browser.app.clock.moment - before).total_seconds() <= 60
    assert [playlist.songs for playlist in plex.playlists] == [["Missing Song"]]


def test_plex_is_left_alone_until_lidarr_has_the_album(browser, one_album, plex, band):
    request(browser)
    settle(browser, 3, seconds=10)
    before = plex_looks(plex)

    settle(browser, 20)

    assert plex_looks(plex) == before


def test_what_it_had_of_the_album_before_is_no_arrival(browser, one_album, plex, band):
    one_album.files = {"Another"}
    request(browser)
    before = plex_looks(plex)

    settle(browser, 10)
    assert plex_looks(plex) == before
    plex.add_track(band, "Missing Song")
    one_album.files = {"Another", "Missing Song"}

    until_there(browser, band)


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


def test_looking_gets_rarer_and_ends(browser, one_album, lidarr, plex):
    request(browser)
    settle(browser, 2, seconds=20)

    def looks(times: int, **step: float) -> int:
        before = lidarr_looks(lidarr)
        settle(browser, times, **step)
        return lidarr_looks(lidarr) - before

    assert 8 <= looks(24, seconds=10) <= 13  # Every 20 seconds, for 5 minutes.
    looks(4, seconds=20)
    assert 4 <= looks(24, seconds=15) <= 7  # Every minute, for 15.
    looks(4, minutes=1)
    assert 4 <= looks(30, minutes=1) <= 7  # Every 5 minutes, for 2 hours.
    looks(8, minutes=10)
    assert 4 <= looks(24, minutes=15) <= 7  # Every hour, for 3 days.
    looks(15, hours=5)
    assert looks(10, hours=3) == 0


def test_it_ends_once_the_song_is_there(browser, one_album, lidarr, plex, band):
    request(browser)
    one_album.files = {"Missing Song"}
    plex.add_track(band, "Missing Song")
    until_there(browser, band)
    settle(browser, 5, seconds=20)
    before = lidarr_looks(lidarr), plex_looks(plex)

    settle(browser, 20, seconds=20)

    assert (lidarr_looks(lidarr), plex_looks(plex)) == before
    assert lidarr.searches == [["Sample Album"]]


def test_the_playlist_is_not_rebuilt_while_nothing_changes(browser, one_album, plex, band):
    """One look is one listing, but a rebuild asks for more."""
    plex.add_track(band, "Something Else", album="Older")
    request(browser)
    one_album.files = {"Missing Song"}
    settle(browser, 5, seconds=20)
    before = plex_looks(plex)

    settle(browser, 10, seconds=60)

    assert "every 60s" in browser.open("/missing").one("#missing")["hx-trigger"]
    assert plex_looks(plex) - before <= 11


@pytest.mark.parametrize("change", ["off", "removed", "untracked"])
def test_it_ends_when_there_is_nothing_to_wait_for(browser, one_album, lidarr, plex, band, change):
    request(browser)
    if change == "off":
        browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    elif change == "removed":
        lidarr.albums.clear()
    else:
        browser.submit(browser.open("/artists"), f"Track {band.name}")  # The same switch.
    settle(browser, 3, seconds=20)
    before = lidarr_looks(lidarr)

    settle(browser, 10)

    assert lidarr_looks(lidarr) == before


def test_a_new_request_is_looked_at_often_again(browser, tourtape, one_album, lidarr):
    """Although the last look at the same album was an hour before the next one."""
    request(browser)
    settle(browser, 8, hours=1)
    one_album.monitored = False
    browser.app.clock.advance(minutes=5)
    check_now(browser)
    missing_page(browser)
    request(browser)
    settle(browser, 2, seconds=20)
    before = lidarr_looks(lidarr)

    settle(browser, 9, seconds=20)

    assert lidarr_looks(lidarr) - before >= 5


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
        assert {mark_of(browser, band, title) for title in titles} == {THERE}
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
    before = lidarr_looks(lidarr)

    settle(browser, 20)

    assert lidarr_looks(lidarr) == before
