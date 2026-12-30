"""Settings, Playlists: the user's choices about how tour playlists are made."""

import pytest

from tests.fakes.setlistfm import song
from tests.steps import (
    activity,
    albums,
    built_page,
    check_now,
    choose_look,
    connect_lidarr,
    connect_plex,
    enter_key,
    marks,
    played,
    rebuild,
    track,
)

PLAYLISTS = "/settings/playlists"
TUNE = song("Tune", cover="The Original")


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def original(plex):
    return plex.add_artist("The Original", TUNE["cover"]["mbid"])


@pytest.fixture
def build(browser, plex_tv, setlistfm, band):
    """Connects everything, tracks the band and waits until its playlist was dealt with."""

    def run(*songs):
        if songs:
            setlistfm.add_show(band, "2026-06-01", songs)
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


@pytest.fixture
def with_rarity(build, plex, setlistfm, band):
    """A tour whose typical set is One and Two. Rare and Lost are the other songs."""
    for title in ("One", "Two", "Rare"):
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    setlistfm.add_show(band, "2026-06-02", ["One", "Two"])
    setlistfm.add_show(band, "2026-06-03", ["One", "Rare"])
    setlistfm.add_show(band, "2026-06-04", ["Two", "Lost"])
    build()
    [playlist] = plex.playlists
    assert playlist.songs == ["One", "Two", "Rare"]
    return playlist


def choose(browser, **choices):
    """Saves these on the tab, and leaves the rest as it is."""
    fields = {name.replace("_", "-"): value for name, value in choices.items()}
    return browser.submit(browser.open(PLAYLISTS), "Save", **fields)


def missing(browser) -> list[str]:
    songs = browser.open("/missing").all(".missing-song .song")
    return [title.get_text(strip=True) for title in songs]


def chosen(page) -> dict[str, str]:
    selects = {
        select["name"]: select.select_one("option[selected]")["value"]
        for select in page.all(".settings-body select")
    }
    return selects | {"playlist-name": page.one("#playlist-name")["value"]}


# The tab


def test_until_the_user_chooses_playlists_are_made_as_before(browser, build):
    build("One")

    assert chosen(browser.open(PLAYLISTS)) == {
        "other-songs": "include",
        "covers": "original",
        "version": "earliest",
        "better-matches": "ask",
        "playlist-name": "{Artist} – {Tour} ({Year})",
    }


def test_the_choices_are_kept(browser, tourtape, build):
    build("One")
    choices = {"other-songs": "leave_out", "covers": "missing", "version": "latest"}
    choices |= {"better-matches": "use"}
    choices["playlist-name"] = "{Year} {Tour}"

    page = browser.submit(browser.open(PLAYLISTS), "Save", **choices)

    assert "Saved" in page.text
    tourtape.restart()
    assert chosen(browser.open(PLAYLISTS)) == choices


def test_what_is_no_choice_changes_nothing(browser, build):
    build("One")
    before = chosen(browser.open(PLAYLISTS))

    browser.post(PLAYLISTS, version="newest", covers="")

    assert chosen(browser.open(PLAYLISTS)) == before


# Songs outside the typical set


def test_other_songs_can_be_left_out(browser, with_rarity, setlistfm, plex, band):
    assert missing(browser) == ["Lost"]
    setlistfm.outage = "down"

    choose(browser, other_songs="leave_out")

    page = built_page(browser, band)
    assert plex.playlists == [with_rarity]
    assert with_rarity.songs == ["One", "Two"]
    assert not with_rarity.was_empty
    assert missing(browser) == []
    assert browser.open("/missing").one(".sidebar #missing-count").get_text(strip=True) == ""
    assert "every song of the typical sets" in browser.open("/missing").text
    for view in ("Song table", "Setlist sheet"):
        page = choose_look(browser, page.path, view)
        assert set(marks(page)) == {"One", "Two", "Rare", "Lost"}
        assert marks(page)["Lost"] == ""
        assert "aren't in the tour playlist" in page.one(".left-out").get_text()
        assert "2 of 2 songs of the typical set are in your library" in page.text
    assert set(played(page, "other")) == {"Rare", "Lost"}

    choose(browser, other_songs="include")

    page = built_page(browser, band)
    assert with_rarity.songs == ["One", "Two", "Rare"]
    assert page.all(".left-out") == []
    assert missing(browser) == ["Lost"]


def test_leaving_out_other_songs_never_empties_the_playlist(browser, with_rarity, plex, band):
    for _, held in with_rarity.items[:2]:
        held.title = f"Renamed {held.title}"
    rebuild(browser, band)
    assert with_rarity.songs == ["Rare"]

    choose(browser, other_songs="leave_out")

    page = built_page(browser, band)
    assert with_rarity.songs == ["Rare"]
    assert not with_rarity.was_empty
    assert "stays as it was" in page.text
    assert "aren't in the tour playlist" not in page.text


def test_the_playlist_that_an_untracked_artist_leaves_behind_is_described_as_it_is(
    browser, with_rarity, band
):
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")

    choose(browser, other_songs="leave_out")

    assert browser.open(f"/artists/{band.mbid}").all(".left-out") == []
    assert with_rarity.songs == ["One", "Two", "Rare"]


# Covers


def test_covers_can_count_as_missing(browser, build, plex, lidarr, setlistfm, band, original):
    own = song("Own Version", cover="The Original")
    for title in ("One", "Own Version"):
        plex.add_track(band, title)
    for title in ("Tune", "Own Version"):
        plex.add_track(original, title)
    build("One", TUNE, own)
    connect_lidarr(browser, lidarr)
    lidarr.add_album(lidarr.add_artist(band), "Covers", ["Tune"])
    [playlist] = plex.playlists
    assert playlist.songs == ["One", "Tune", "Own Version"]
    assert missing(browser) == []
    setlistfm.outage = "down"

    choose(browser, covers="missing")

    page = built_page(browser, band)
    assert playlist.songs == ["One", "Own Version"]
    assert marks(page)["Tune"] == "Missing"
    assert missing(browser) == ["Tune"]
    page = browser.wait_for(
        "/missing", lambda page: "every 60s" in page.one("#missing")["hx-trigger"]
    )
    assert "On Covers" in page.one(".offer").get_text()  # Their own version.
    assert lidarr.sent == []

    choose(browser, covers="original")

    built_page(browser, band)
    assert playlist.songs == ["One", "Tune", "Own Version"]


def test_a_playlist_of_covers_only_is_not_emptied(browser, build, plex, band, original):
    plex.add_track(original, "Tune")
    build(TUNE)

    choose(browser, covers="missing")

    assert "stays as it was" in built_page(browser, band).text
    assert plex.playlists[0].songs == ["Tune"]
    assert missing(browser) == ["Tune"]


def test_activity_does_not_blame_the_library_for_a_choice(browser, build, plex, band, original):
    plex.add_track(band, "One")
    plex.add_track(original, "Tune")
    build("One", TUNE)
    plex.outage = "down"
    choose(browser, covers="missing")
    assert built_page(browser, band).all(".problem")
    plex.outage = None

    newest = activity(check_now(browser))[0]

    assert "rebuilt with 1 song" in newest
    assert "your library" not in newest


@pytest.mark.parametrize("covers", ["original", "missing"])
def test_activity_tells_what_the_library_did_even_after_a_choice(
    browser, build, plex, band, original, covers
):
    choices = {"covers": covers, "version": "latest", "other_songs": "leave_out"}
    one = plex.add_track(band, "One")
    plex.add_track(band, "Two")
    plex.add_track(original, "Tune")
    build("One", "Two", "Three", TUNE)
    if covers == "original":
        choose(browser, covers="missing")
        built_page(browser, band)
    plex.outage = "down"
    choose(browser, **choices)
    assert built_page(browser, band).all(".problem")
    plex.outage = None
    plex.remove_track(one)
    plex.add_track(band, "Three")

    newest = activity(check_now(browser))[0]

    assert "Now in your library: Three." in newest
    assert "No longer in your library: One." in newest


# Version


def test_the_latest_release_can_win(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One", album="Undated", year=None)
    plex.add_track(band, "One", album="First", year=1990)
    plex.add_track(band, "One", album="Spring", year=2010, released="2010-03-01")
    plex.add_track(band, "One", album="Autumn", year=2010, released="2010-10-01")
    plex.add_track(band, "One", album="Some Day", year=2010)
    plex.add_track(band, "One", album="New Single", year=2020, formats=("Single",))
    plex.add_track(band, "One", album="Newest Hits", year=2022, subformats=("Compilation",))
    plex.add_track(band, "One", album="On Stage", year=2024, subformats=("Live",))
    plex.add_track(band, "Two", album="Only Undated", year=None)
    # The title still comes before the date.
    plex.add_track(band, "Rosé", album="Same Accents", year=1990)
    plex.add_track(band, "Rose", album="Other Accents", year=2020)
    assert albums(build("One", "Two", "Rosé"))["One"] == "First"
    setlistfm.outage = "down"

    choose(browser, version="latest")

    assert albums(built_page(browser, band)) == {
        "One": "Autumn",
        "Two": "Only Undated",
        "Rosé": "Same Accents",
    }
    assert plex.playlists[0].items[0][1].album == "Autumn"


def test_the_latest_release_counts_for_the_original_artist_too(
    browser, build, plex, band, original
):
    plex.add_track(original, "Tune", album="First", year=1970)
    plex.add_track(original, "Tune", album="Again", year=1990)
    build(TUNE)

    choose(browser, version="latest")

    assert albums(built_page(browser, band)) == {"Tune": "Again"}


def test_lidarr_is_still_asked_for_the_earliest_album(browser, build, lidarr, band):
    known = lidarr.add_artist(band)
    lidarr.add_album(known, "First", ["One"], "1990-01-01")
    lidarr.add_album(known, "Later", ["One"], "2010-01-01")
    build("One")

    choose(browser, version="latest")
    built_page(browser, band)
    connect_lidarr(browser, lidarr)

    page = browser.wait_for("/missing", lambda page: page.all(".offer"))
    assert "On First" in page.one(".offer").get_text()


# Playlist name


def test_new_playlists_get_the_chosen_name(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One")
    build("One")
    old = "Sample Band – Sample Tour (2026)"

    choose(browser, playlist_name="  {Year}: {Tour}, {Tour}  by {Artist} ")
    rebuild(browser, band)
    assert plex.playlist_names == [old]
    # What a tour is called can look like a placeholder.
    setlistfm.add_show(band, "2026-06-20", ["One"], tour="The {Year} Tour")
    check_now(browser)

    new = "2026: The {Year} Tour, The {Year} Tour by Sample Band"
    assert plex.playlist_names == [old, new]
    names = [row.get_text(strip=True) for row in browser.open("/tours").all(".tour-row h2")]
    assert sorted(names) == sorted([old, new])


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("   ", "Type a name"),
        ("{Artist} in {City}", "doesn't know {City}"),
        ("{artist}", "doesn't know {artist}"),
        ("{Artist.name}", "doesn't know {Artist.name}"),
        ("{Artist", "curly bracket"),
        ("{{Artist}Tour}", "curly bracket"),
        ("{Tour}\x07", "can't be shown"),
        ("{Artist}\n{Tour}", "can't be shown"),
        ("\N{RIGHT-TO-LEFT OVERRIDE}{Tour}", "can't be shown"),
        ("\N{ZERO WIDTH JOINER}", "Type a name"),
        ("x" * 201, "at most 200 characters"),
    ],
)
def test_a_name_that_does_not_work_is_refused(browser, build, plex, band, name, words):
    plex.add_track(band, "One")
    build("One")
    before = chosen(browser.open(PLAYLISTS))

    page = choose(browser, playlist_name=name, version="latest")

    assert page.status == 422
    assert words in page.one(".problem").get_text()
    assert "Saved" not in page.text
    # What was entered is still there, but nothing was saved.
    if name.isprintable():
        assert chosen(page) == before | {"playlist-name": name, "version": "latest"}
    assert chosen(browser.open(PLAYLISTS)) == before
