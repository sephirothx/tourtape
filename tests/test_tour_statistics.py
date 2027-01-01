"""The statistics on the page of a tour."""

import contextlib
import sqlite3

import pytest

from tests.fakes.setlistfm import song
from tests.steps import (
    built_page,
    check_now,
    choose_look,
    connect_lidarr,
    connect_plex,
    enter_key,
    rebuild,
    tour_page,
    track,
)

TUNE = song("Tune", cover="The Original")


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def build(browser, plex_tv, setlistfm, band):
    """Connects everything, tracks the band, whose shows had these songs, and waits until its
    playlist was dealt with."""

    def run(*shows):
        for day, songs in enumerate(shows, start=1):
            setlistfm.add_show(band, f"2026-06-{day:02}", songs)
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


def numbers(page) -> dict[str, int]:
    return {
        figure.dt.get_text(strip=True): int(figure.dd.get_text(strip=True))
        for figure in page.all(".figures div")
    }


def by_album(page) -> dict[str, list[str]]:
    """The songs of each album, as the list has them."""
    found = {}
    for album in page.all(".albums-played > li"):
        songs = [item.span.get_text(strip=True) for item in album.select("ul li")]
        count = album.select_one("summary .dim").get_text(strip=True)
        assert count == f"{len(songs)} song{'' if len(songs) == 1 else 's'}"
        found[album.select_one(".album-name").get_text(strip=True)] = songs
    played = [n for thing, n in numbers(page).items() if thing.startswith("different song")]
    assert [sum(map(len, found.values()))] == played
    return found


def choose(browser, **choices):
    fields = {name.replace("_", "-"): value for name, value in choices.items()}
    browser.submit(browser.open("/settings/playlists"), "Save", **fields)


def use(browser, band, title, chosen):
    """Chooses a track for a song on the tour."""
    page = browser.open(f"/artists/{band.mbid}?fix=1")
    [link] = [a for a in page.all("a[id^=choose-]") if a.get_text(" ", strip=True).endswith(title)]
    browser.post(link["href"], answer="track", track=chosen.key)
    return built_page(browser, band)


def test_four_numbers_sum_a_tour_up(build):
    page = build(["One", "Two", TUNE], ["One", "Two", TUNE], ["One", "Two", "Three"])

    assert numbers(page) == {
        "songs a show": 3,
        "different songs": 4,
        "played at every show": 2,
        "cover": 1,
    }


def test_songs_are_counted_by_album_and_the_most_come_first(browser, build, plex, band):
    for title, album in (("One", "First"), ("Two", "Second"), ("Three", "Second")):
        plex.add_track(band, title, album=album)
    page = build(["One", "Two", "Three", "Lost", TUNE], ["One", "Three", "Lost", TUNE])

    expected = {"Second": ["Three", "Two"], "First": ["One"], "Covers": ["Tune"], "Other": ["Lost"]}
    assert by_album(page) == expected
    assert list(by_album(page)) == list(expected)
    assert by_album(choose_look(browser, page.path, "Song table")) == expected
    # The strip has the same albums, one after the other.
    pieces = [
        (piece.title.get_text(), piece["x"], piece["width"]) for piece in page.all(".strip rect")
    ]
    assert pieces == [
        ("Second: 2 songs", "0.0%", "40.0%"),
        ("First: 1 song", "40.0%", "20.0%"),
        ("Covers: 1 song", "60.0%", "20.0%"),
        ("Other: 1 song", "80.0%", "20.0%"),
    ]


def test_a_song_counts_for_the_earliest_studio_album(browser, build, plex, band):
    plex.add_track(band, "One", album="Live", released="1990-01-01", subformats=("Live",))
    plex.add_track(band, "One", album="Studio", released="1995-01-01")
    plex.add_track(band, "One", album="Again", released="2005-01-01")
    assert by_album(build(["One"])) == {"Studio": ["One"]}

    choose(browser, version="latest")

    page = built_page(browser, band)
    assert page.one(".sheet .album").get_text() == "Again"
    assert by_album(page) == {"Studio": ["One"]}


def test_a_chosen_version_does_not_change_the_album_but_another_title_does(
    browser, build, plex, band
):
    plex.add_track(band, "One", album="Studio", released="1995-01-01")
    live = plex.add_track(
        band, "One (Live)", album="On Stage", released="1999-01-01", subformats=("Live",)
    )
    plex.add_track(band, "Uno", album="Early", released="1991-01-01")
    late = plex.add_track(band, "Uno", album="Late", released="2001-01-01")
    build(["One", "Two"])

    assert by_album(use(browser, band, "One", live)) == {"Studio": ["One"], "Other": ["Two"]}
    assert by_album(use(browser, band, "Two", late)) == {"Early": ["Two"], "Studio": ["One"]}


def test_the_kind_of_album_counts_more_than_the_exact_title(build, plex, band):
    plex.add_track(band, "Cafe", album="Live", released="2005-01-01", subformats=("Live",))
    plex.add_track(band, "Café", album="Studio", released="1995-01-01")

    assert by_album(build(["Cafe"])) == {"Studio": ["Cafe"]}


def test_a_song_that_is_only_on_a_live_album_counts_for_that(build, plex, band):
    plex.add_track(band, "One", album="Live", subformats=("Live",))

    assert by_album(build(["One"])) == {"Live": ["One"]}


def test_a_choice_between_several_songs_tells_the_album(browser, build, plex, band):
    blue = plex.add_track(band, "Epic (Blue)", album="Blue Album")
    plex.add_track(band, "Epic (Red)", album="Red Album")
    assert by_album(build(["Epic", "One"])) == {"Other": ["Epic", "One"]}

    assert by_album(use(browser, band, "Epic", blue)) == {"Blue Album": ["Epic"], "Other": ["One"]}


def test_a_solo_counts_for_the_album_with_exactly_that_title(browser, build, plex, band):
    plex.add_track(band, "Drum Solo", album="Live", subformats=("Live",))
    plex.add_track(band, "One", album="Studio")

    page = build(["One", "Drum Solo"])

    page = browser.wait_for(page.path, lambda page: "Live" in by_album(page))
    assert by_album(page) == {"Live": ["Drum Solo"], "Studio": ["One"]}


def test_a_solo_on_several_albums_counts_for_the_earliest_studio_album(browser, build, plex, band):
    plex.add_track(band, "Drum Solo", album="Live", released="1980-01-01", subformats=("Live",))
    plex.add_track(band, "Drum Solo", album="Late", released="2010-01-01")
    plex.add_track(band, "Drum Solo", album="Early", released="1990-01-01")

    page = build(["One", "Drum Solo"])

    page = browser.wait_for(page.path, lambda page: len(by_album(page)) == 2)
    assert by_album(page) == {"Early": ["Drum Solo"], "Other": ["One"]}


def test_a_better_match_that_is_used_automatically_tells_the_album(browser, build, plex, band):
    mine = plex.add_track(band, "Mine", album="My Album")
    build(["Tune"])
    assert by_album(use(browser, band, "Tune", mine)) == {"My Album": ["Tune"]}
    choose(browser, better_matches="use")
    plex.add_track(band, "Tune", album="New Album")

    check_now(browser)

    assert by_album(built_page(browser, band)) == {"New Album": ["Tune"]}


def test_albums_stay_when_every_song_is_ignored(browser, build, plex, band):
    plex.add_track(band, "One", album="First")
    page = browser.open(f"{build(['One']).path}?fix=1")

    browser.post(page.one("a[id^=choose-]")["href"], answer="ignore")

    assert by_album(built_page(browser, band)) == {"First": ["One"]}


def test_a_chosen_track_by_someone_else_is_on_no_album_of_the_artist(browser, build, plex, band):
    other = plex.add_artist("Side Project")
    plex.add_track(band, "One")
    theirs = plex.add_track(other, "One", album="Side Album")
    build(["One"])

    assert by_album(use(browser, band, "One", theirs)) == {"Other": ["One"]}


def test_the_artists_own_track_on_a_compilation_does_not_change_the_album(
    browser, build, plex, band
):
    several = plex.add_artist("Various Artists")
    plex.add_track(band, "One", album="Studio Album")
    own = plex.add_track(several, "One", album="Compilation")
    theirs = plex.add_track(several, "One", album="Another Compilation")
    own.performer, theirs.performer = band.name, "Somebody Else"
    build(["One"])

    assert by_album(use(browser, band, "One", own)) == {"Studio Album": ["One"]}
    assert by_album(use(browser, band, "One", theirs)) == {"Other": ["One"]}


def test_a_cover_counts_for_an_album_only_if_the_artist_recorded_it(build, plex, band):
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    plex.add_track(original, "Tune", album="Their Album")
    plex.add_track(band, "Own Version", album="Our Album")

    page = build([TUNE, song("Own Version", cover="The Original")])

    assert by_album(page) == {"Our Album": ["Own Version"], "Covers": ["Tune"]}


def test_songs_left_out_or_ignored_still_count_for_their_album(browser, build, plex, band):
    for title in ("One", "Two", "Rare"):
        plex.add_track(band, title, album="First")
    page = build(["One", "Two"], ["One", "Two"], ["One", "Rare"])
    choose(browser, other_songs="leave_out")
    page = browser.open(f"{built_page(browser, band).path}?fix=1")
    [link] = [a for a in page.all("a[id^=choose-]") if a.get_text(strip=True).endswith("Two")]
    browser.post(link["href"], answer="ignore")

    assert by_album(built_page(browser, band)) == {"First": ["One", "Two", "Rare"]}


def test_a_missing_song_counts_for_the_album_that_tourtape_offers(
    browser, build, plex, lidarr, band
):
    plex.add_track(band, "One", album="First", released="1997-01-01")
    build(["One", "Two", "Three", "Lost"])
    artist = lidarr.add_artist(band)
    lidarr.add_album(artist, "FIRST", ["Two"], released="1998-02-02")  # The same one.
    lidarr.add_album(artist, "Second", ["Three"])
    connect_lidarr(browser, lidarr)

    page = browser.wait_for(f"/artists/{band.mbid}", lambda page: "Second" in by_album(page))

    assert by_album(page) == {"First": ["One", "Two"], "Second": ["Three"], "Other": ["Lost"]}


def test_an_offered_album_by_the_original_artist_leaves_a_cover_under_covers(
    browser, build, lidarr, band, plex
):
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    build([TUNE])
    lidarr.add_album(lidarr.add_artist(original), "Their Album", ["Tune"])
    connect_lidarr(browser, lidarr)
    browser.wait_for("/missing", lambda page: "Their Album" in page.text)

    assert by_album(browser.open(f"/artists/{band.mbid}")) == {"Covers": ["Tune"]}


def test_an_open_page_follows_when_an_album_is_found(browser, build, lidarr, band):
    asks_for = build(["One"]).one("#tour")["hx-get"]
    assert browser.open(asks_for).status == 204
    lidarr.add_album(lidarr.add_artist(band), "First", ["One"])
    connect_lidarr(browser, lidarr)

    browser.wait_for(asks_for, lambda page: page.status == 200 and "First" in by_album(page))


def test_two_albums_with_the_same_title_are_told_apart_by_the_year(build, plex, band):
    # The fake Plex tells albums apart by their title, so this one is written differently.
    plex.add_track(band, "One", album="Sample Band", released="1991-01-01")
    plex.add_track(band, "Two", album="SAMPLE BAND", released="2011-01-01")
    plex.add_track(band, "Three", album="Sample Band", released="1991-01-01")

    page = build(["One", "Two", "Three"])

    assert by_album(page) == {"Sample Band (1991)": ["One", "Three"], "SAMPLE BAND (2011)": ["Two"]}


def test_from_the_ninth_album_on_they_share_one_piece_of_the_strip(build, plex, band):
    titles = [f"Song {number:02}" for number in range(10)]
    for title in titles:
        plex.add_track(band, title, album=f"Album of {title}")

    page = build(titles)

    assert len(by_album(page)) == 10
    pieces = [piece.title.get_text() for piece in page.all(".strip rect")]
    assert len(pieces) == 9
    assert pieces[-1] == "2 more albums: 2 songs"


def test_albums_are_not_shown_before_the_library_was_looked_through(
    browser, plex_tv, plex, setlistfm, band
):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    plex.outage = "down"
    track(browser, band)

    page = tour_page(browser, band)

    assert numbers(page)["different song"] == 1
    assert page.all(".albums-played, .strip") == []


def test_a_song_that_left_the_library_leaves_its_album(browser, build, plex, band):
    one = plex.add_track(band, "One", album="First")
    plex.add_track(band, "Two", album="First")
    build(["One", "Two"])
    plex.remove_track(one)

    assert by_album(rebuild(browser, band)) == {"First": ["Two"], "Other": ["One"]}


@pytest.mark.parametrize("tracked", [True, False])
def test_a_tour_from_before_the_statistics_has_them_at_once(
    browser, tourtape, build, plex, band, tracked
):
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    plex.add_track(original, "Tune", album="Their Album")
    plex.add_track(band, "One", album="First")
    page = build(["One", TUNE, "Lost"])
    if not tracked:
        browser.submit(page, "Tracking")
    tourtape.stop()
    with contextlib.closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn, conn:
        conn.execute("DROP TABLE song_albums")
        conn.execute("DELETE FROM migrations WHERE name = '065-tour-statistics'")
    plex.outage = "down"

    tourtape.start()

    page = browser.open(f"/artists/{band.mbid}")
    assert by_album(page) == {"First": ["One"], "Covers": ["Tune"], "Other": ["Lost"]}
    plex.outage = None
