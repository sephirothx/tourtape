"""Covers whose original artist setlist.fm gives only by name, without a MusicBrainz ID."""

import pytest

from tests.fakes.setlistfm import song
from tests.steps import (
    activity,
    albums,
    built_page,
    check_now,
    choose_look,
    connect_plex,
    enter_key,
    is_building,
    marks,
    rebuild,
    track,
)

NONE = "None of these"
TUNE = song("Tune", cover="The Original", by_name=True)


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def play(browser, plex_tv, setlistfm, band):
    """Has the band play these songs, and returns their page once the playlist was dealt with."""

    def run(*songs):
        setlistfm.add_show(band, "2026-06-01", songs)
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


@pytest.fixture
def namesakes(plex):
    """Two library artists with the same name, who both have the tune."""
    first, second = plex.add_artist("The Original"), plex.add_artist("The Original")
    plex.add_track(first, "Tune", album="First Album", year=1970)
    plex.add_track(first, "Other", album="Second Album", year=1980)
    plex.add_track(second, "Tune", album="Something Else", year=1990)
    return first, second


def questions(page) -> dict[str, list[str]]:
    """What can be chosen, next to each song that has something to choose."""
    return {
        row.select_one(".song").get_text(strip=True): [
            " ".join(button.get_text(" ").split()) for button in choice.select("button")
        ]
        for row in page.all(".sheet li, .song-table tbody tr")
        if (choice := row.select_one(".original-artist"))
    }


def answer(page) -> str | None:
    """The one that is chosen now."""
    pressed = page.all(".original-artist [aria-pressed=true]")
    return " ".join(pressed[0].get_text(" ").split()) if pressed else None


def choose(browser, artist, button: str):
    page = browser.open(f"/artists/{artist.mbid}")
    [full] = [b for b in next(iter(questions(page).values())) if button in b]
    browser.submit(page, full)
    return built_page(browser, artist)


# One artist with that name


def test_the_only_library_artist_with_that_name_is_used(browser, play, plex, band):
    original = plex.add_artist("the  ORIGINAL")
    plex.add_track(original, "Tune", album="Original Album")
    plex.add_track(original, "Own", album="Original Album")
    plex.add_track(band, "Own", album="Studio")

    page = play(TUNE, song("Own", cover="The Original", by_name=True))

    assert albums(page) == {"Tune": "Original Album", "Own": "Studio"}
    assert "The Original cover · their original" in page.text
    assert questions(page) == {}
    assert plex.playlists[0].songs == ["Tune", "Own"]


def test_an_artist_that_plex_could_not_match_is_found_by_name_too(play, plex):
    plex.add_track(plex.add_artist("The Original", mbid=None), "Tune", album="Original Album")

    assert albums(play(TUNE)) == {"Tune": "Original Album"}


# Several of them


def test_with_several_artists_of_that_name_the_user_chooses(
    browser, tourtape, play, plex, setlistfm, band, namesakes
):
    plex.add_track(band, "One")
    page = play("One", TUNE)
    offered = ["The Original 2 albums: First Album, Second Album"]
    offered += ["The Original 1 album: Something Else", NONE]

    for view in ("Song table", "Setlist sheet"):
        page = choose_look(browser, page.path, view)
        assert marks(page) == {"One": "In your library", "Tune": "Missing"}
        assert questions(page) == {"Tune": offered}
        assert answer(page) is None
    [playlist] = plex.playlists
    assert playlist.songs == ["One"]
    setlistfm.outage = "down"

    page = choose(browser, band, "Something Else")

    assert albums(page)["Tune"] == "Something Else"
    assert playlist.songs == ["One", "Tune"]

    # It can be changed at the same place.
    tourtape.restart()
    for view in ("Song table", "Setlist sheet"):
        page = choose_look(browser, page.path, view)
        assert questions(page) == {"Tune": offered}
        assert answer(page) == offered[1]
    assert albums(choose(browser, band, "First Album"))["Tune"] == "First Album"

    page = choose(browser, band, NONE)

    assert marks(page)["Tune"] == "Missing"
    assert questions(page) == {"Tune": offered}
    assert answer(page) == NONE
    assert playlist.songs == ["One"]


def test_none_of_these_needs_no_rebuild_while_nobody_is_used(browser, play, plex, band, namesakes):
    page = play(TUNE)
    [none] = [button for button in questions(page)["Tune"] if button == NONE]
    plex.requests.clear()

    page = browser.submit(page, none)

    assert answer(page) == NONE
    assert not is_building(page)
    assert plex.requests == []

    choose(browser, band, "First Album")
    assert plex.playlists[0].songs == ["Tune"]
    # Now it takes a song out, so it does need one.
    assert marks(choose(browser, band, NONE)) == {"Tune": "Missing"}


@pytest.fixture
def read_library_again(browser, plex, setlistfm):
    """Reads the library artists again without a rebuild for the band."""
    other = plex.add_artist("Other Band")
    setlistfm.add_show(other, "2026-06-01", ["One"])

    def run():
        track(browser, other)
        rebuild(browser, other)

    return run


def test_the_one_who_is_left_can_be_chosen(
    browser, read_library_again, play, plex, band, namesakes
):
    play(TUNE)
    plex.sections["1"].artists.remove(namesakes[1])
    read_library_again()

    assert marks(choose(browser, band, "First Album")) == {"Tune": "In your library"}


def test_none_of_these_counts_after_the_chosen_one_left(
    browser, read_library_again, play, plex, band, namesakes
):
    play(TUNE)
    choose(browser, band, "First Album")
    plex.sections["1"].artists.remove(namesakes[0])
    read_library_again()

    assert marks(choose(browser, band, NONE)) == {"Tune": "Missing"}


def test_none_of_these_counts_where_the_only_one_was_still_used(
    browser, play, plex, setlistfm, band
):
    plex.add_track(plex.add_artist("The Original"), "Tune")
    other = plex.add_artist("Other Band")
    setlistfm.add_show(other, "2026-06-01", [TUNE])
    play(TUNE)
    track(browser, other)
    assert marks(built_page(browser, other)) == {"Tune": "In your library"}
    plex.add_artist("The Original")
    rebuild(browser, band)

    choose(browser, band, NONE)

    assert marks(built_page(browser, other)) == {"Tune": "Missing"}


def test_the_choice_counts_on_every_tour(browser, play, plex, setlistfm, band, namesakes):
    other, late = plex.add_artist("Other Band"), plex.add_artist("Late Band")
    # Written another way, but the same name.
    same = song("Tune", cover="THE  original", by_name=True)
    for artist in (other, late):
        setlistfm.add_show(artist, "2026-06-01", [same])
    play(TUNE)
    track(browser, other)
    assert marks(built_page(browser, other)) == {"Tune": "Missing"}

    choose(browser, band, "Something Else")

    assert albums(built_page(browser, other)) == {"Tune": "Something Else"}
    track(browser, late)
    assert albums(built_page(browser, late)) == {"Tune": "Something Else"}


def test_the_choice_is_asked_again_when_the_library_changes(browser, play, plex, band, namesakes):
    artists = plex.sections["1"].artists
    first, second = namesakes
    play(TUNE)
    choose(browser, band, "First Album")

    # The one that is left isn't the one that the user chose.
    artists.remove(first)
    page = rebuild(browser, band)
    assert marks(page) == {"Tune": "Missing"}
    assert questions(page) == {"Tune": ["The Original 1 album: Something Else", NONE]}
    assert answer(page) is None

    artists.append(first)
    assert albums(rebuild(browser, band)) == {"Tune": "First Album"}

    # "None of these" says nothing about somebody new.
    choose(browser, band, NONE)
    artists.remove(second)
    page = rebuild(browser, band)
    assert (marks(page), answer(page)) == ({"Tune": "Missing"}, NONE)
    third = plex.add_artist("The Original", mbid=None)
    page = rebuild(browser, band)
    assert (marks(page), answer(page)) == ({"Tune": "Missing"}, None)
    assert "The Original No albums" in questions(page)["Tune"]

    artists.remove(first)
    artists.remove(third)
    assert questions(rebuild(browser, band)) == {}


def test_only_what_was_offered_can_be_chosen(browser, play, band, namesakes):
    page = play(TUNE)
    address = f"{page.path}/original-artist"

    for artist in (band.mbid, "", "media:1"):
        browser.post(address, name="The Original", artist=artist)
    browser.post(address, name="Somebody", artist="none")
    browser.post(address)

    page = built_page(browser, band)
    assert (marks(page), answer(page)) == ({"Tune": "Missing"}, None)


def test_the_way_back_leads_to_the_song(browser, play, band, namesakes):
    page = browser.open(f"{play('One', TUNE).path}?search=band&show=all")
    browser.submit(page, questions(page)["Tune"][0])

    [redirect] = [p.response for p in browser.pages if p.status == 303][-1:]
    to, _, at = redirect.headers["location"].partition("#")
    assert to == f"/artists/{band.mbid}?search=band&show=all"
    assert len(browser.open(to).all(f"#{at}")) == 1


# Names that aren't quite enough


def test_similar_names_are_offered_but_never_picked(play, plex):
    names = {
        "Bjork Sample": "Björk Sample",
        "Edges": "The Edges",
        "AC/DC Sample": "ACDC Sample",
        "Guns N Samples": "Guns N' Samples",
        "One + Two": "One and Two",
    }
    same = {"Salt & Sample": "Salt and Sample", "Destiny’s Sample": "Destiny's Sample"}  # noqa: RUF001
    different = {"Samples": "The Sample", "The Sample Two": "The Sample"}
    songs = []
    for asked, held in (names | same | different).items():
        plex.add_track(plex.add_artist(held), f"By {asked}")
        songs.append(song(f"By {asked}", cover=asked, by_name=True))

    page = play(*songs)

    found = [title for title, mark in marks(page).items() if mark == "In your library"]
    assert found == [f"By {asked}" for asked in same]
    assert {
        title: offered[0].split(" 1 album")[0] for title, offered in questions(page).items()
    } == {f"By {asked}": held for asked, held in names.items()}


def test_the_same_name_wins_over_a_similar_one(play, plex):
    plex.add_track(plex.add_artist("Original"), "Tune", album="Similar")
    plex.add_track(plex.add_artist("The Original"), "Tune", album="Same")

    page = play(TUNE)

    assert (albums(page), questions(page)) == ({"Tune": "Same"}, {})


def test_two_entries_are_one_artist_only_if_their_musicbrainz_id_says_so(play, plex):
    known = plex.add_artist("The Original")
    plex.add_track(plex.add_artist("The Original", known.mbid), "Tune", album="Second Entry")
    other = plex.add_artist("Another")
    plex.add_track(other, "Tone", album="With ID")
    plex.add_track(plex.add_artist("Another", mbid=None), "Tone", album="Without ID")

    page = play(TUNE, song("Tone", cover="Another", by_name=True))

    assert albums(page) == {"Tune": "Second Entry", "Tone": None}
    offered = ["Another 1 album: With ID", "Another 1 album: Without ID", NONE]
    assert questions(page) == {"Tone": offered}


def test_a_musicbrainz_id_wins_over_the_name(browser, play, plex, band):
    """setlist.fm also knows somebody else with this name, so it may mean them."""
    namesake = plex.add_artist("The Original")
    for title in ("With ID", "By Name"):
        plex.add_track(namesake, title, album="By the Namesake")

    page = play(
        song("With ID", cover="The Original"), song("By Name", cover="The Original", by_name=True)
    )

    assert marks(page) == {"With ID": "Missing", "By Name": "Missing"}
    assert list(questions(page)) == ["By Name"]

    # A choice is only about songs without an ID.
    page = choose(browser, band, "By the Namesake")
    assert albums(page) == {"With ID": None, "By Name": "By the Namesake"}


def test_the_artist_on_tour_can_have_that_name(play, plex, band):
    own = song("Lost", cover="Sample Band", by_name=True)
    similar = song("Lost Too", cover="The Sample Band", by_name=True)
    page = play(own, similar)
    assert marks(page) == {"Lost": "Missing", "Lost Too": "Missing"}
    assert questions(page) == {}


def test_somebody_else_with_the_name_of_the_artist_on_tour_is_not_picked(play, plex, band):
    plex.add_track(plex.add_artist("SAMPLE BAND"), "Lost", album="By the Other")

    page = play(song("Lost", cover="Sample Band", by_name=True))

    assert marks(page) == {"Lost": "Missing"}
    assert list(questions(page)) == ["Lost"]


@pytest.mark.parametrize("name", ["Various Artists", "[Traditional]"])
def test_what_is_not_an_artist_is_not_looked_for(play, plex, name):
    plex.add_track(plex.add_artist(name), "Tune")
    page = play(song("Tune", cover=name, by_name=True))
    assert (marks(page), questions(page)) == ({"Tune": "Missing"}, {})


# Together with the rest


def test_nothing_is_looked_up_or_asked_if_covers_count_as_missing(
    browser, play, plex, band, namesakes
):
    plex.add_track(plex.add_artist("Another"), "Tone")
    play(TUNE, song("Tone", cover="Another", by_name=True))
    page = browser.open("/settings/playlists")
    browser.submit(page, "Save", covers="missing")
    assert questions(browser.open(f"/artists/{band.mbid}")) == {}
    built_page(browser, band)
    before = len(plex.requests)

    page = rebuild(browser, band)

    assert marks(page) == {"Tune": "Missing", "Tone": "Missing"}
    assert questions(page) == {}
    asked = {request.query.get("artist.id") for request in plex.requests[before:]}
    assert asked <= {None, band.key}

    browser.submit(browser.open("/settings/playlists"), "Save", covers="original")
    assert list(questions(built_page(browser, band))) == ["Tune"]


def test_there_is_nothing_to_choose_for_an_own_recording_or_an_untracked_artist(
    browser, play, plex, band, namesakes
):
    page = play(TUNE)
    browser.submit(page, "Stop tracking")
    assert questions(browser.open(page.path)) == {}
    track(browser, band)
    plex.add_track(band, "Tune", album="Own")

    page = rebuild(browser, band)

    assert (albums(page), questions(page)) == ({"Tune": "Own"}, {})


def test_activity_does_not_blame_the_library_for_the_choice(browser, play, plex, band, namesakes):
    plex.add_track(band, "One")
    play("One", TUNE)
    for button, songs in (("First Album", "2 songs"), (NONE, "1 song")):
        plex.outage = "down"
        choose(browser, band, button)
        plex.outage = None

        newest = activity(check_now(browser))[0]

        assert f"rebuilt with {songs}" in newest
        assert "your library" not in newest


def test_activity_tells_when_the_original_artist_arrives(browser, play, plex, band):
    play("One", TUNE)
    plex.add_track(plex.add_artist("The Original"), "Tune")

    assert "Now in your library: Tune." in activity(check_now(browser))[0]
    assert marks(built_page(browser, band))["Tune"] == "In your library"


def test_activity_does_not_call_a_song_gone_because_a_namesake_arrived(browser, play, plex, band):
    plex.add_track(plex.add_artist("The Original"), "Tune")
    page = play("One", TUNE)
    assert marks(page)["Tune"] == "In your library"
    plex.add_artist("The Original")

    assert "No longer in your library" not in activity(check_now(browser))[0]
    assert list(questions(built_page(browser, band))) == ["Tune"]
