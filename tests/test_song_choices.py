"""Choosing a track from the library for a song, ignoring a song, and better matches."""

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
    is_building,
    let_time_pass,
    marks,
    rebuild,
    track,
)

BUTTON = "Choose from my library"
BETTER = "/better-matches"
CHOICES = "/settings/your-choices"
RUSSIAN = "Нас не догонят"  # noqa: RUF001
TUNE = song("Tune", cover="The Original")


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def other(plex):
    return plex.add_artist("Other Band")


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
def mine(browser, play, plex, band):
    """The user chose the track Mine for the missing song Tune. One is in the library too."""
    plex.add_track(band, "One")
    chosen = plex.add_track(band, "Mine", album="My Album")
    use(browser, song_page(browser, play("One", "Tune"), "Tune"), "Mine")
    built_page(browser, band)
    return chosen


def words(tag) -> str:
    return " ".join(tag.get_text(" ").split())


def song_page(browser, page, title: str, fixing: bool = False):
    """Opens the page of a song by its link on another page."""
    if fixing:
        page = browser.open(page.one("#fix-matches")["href"])
    [link] = [
        a
        for a in page.all("a[id^=choose-], a[id$=-choose], .row a.button")
        if words(a).endswith(title)
    ]
    return browser.open(link["href"])


def offered(page) -> list[str]:
    return [words(row.h3) for row in page.all(".tracks .row")]


def use(browser, page, title: str, album: str = ""):
    """Presses the button of a track, and returns where that leads."""
    [button] = [
        words(b)
        for b in page.all(".tracks button")
        if f": {title}, " in words(b) and album in words(b)
    ]
    return browser.submit(page, button)


def set_better(browser, value: str) -> None:
    browser.submit(browser.open("/settings/playlists"), "Save", **{"better-matches": value})


def better(browser) -> list[str]:
    return [words(row.select_one(".row-text")) for row in browser.open(BETTER).all(".better-match")]


def to_do(browser) -> str:
    return browser.open("/artists").one("#missing-count").get_text(strip=True)


def missing(browser) -> list[str]:
    return [words(title) for title in browser.open("/missing").all(".missing-song .song")]


def answer(browser, button: str):
    [full] = [words(b) for b in browser.open(BETTER).all("button") if words(b).startswith(button)]
    return browser.submit(browser.open(BETTER), full)


# Choosing


def test_a_track_with_another_title_is_chosen_for_a_missing_song(browser, play, plex, band):
    plex.add_track(band, "Show Me Love", album="Wrong Lane")
    plex.add_track(band, "Nas Ne Dagonyat", album="Wrong Lane")
    plex.add_track(band, "Clowns", album="Wrong Lane")
    play(RUSSIAN)
    assert plex.playlists == []

    page = song_page(browser, browser.open("/missing"), RUSSIAN)
    # The order goes by the sound of the title.
    assert offered(page)[0] == "Nas Ne Dagonyat"
    after = use(browser, page, "Nas Ne Dagonyat")

    assert after.path == "/missing"
    page = built_page(browser, band)
    assert marks(page) == {RUSSIAN: "In your library"}
    assert albums(page) == {RUSSIAN: "Wrong Lane"}
    assert "You chose Nas Ne Dagonyat" in words(page.one(".sheet"))
    assert plex.playlists[0].songs == ["Nas Ne Dagonyat"]
    assert missing(browser) == []


@pytest.mark.parametrize("view", ["Setlist sheet", "Song table"])
def test_the_tour_page_leads_to_the_choice_and_back(browser, play, plex, band, view):
    plex.add_track(band, "Other")
    page = play("Tune")
    page = choose_look(browser, page.path, view)
    assert [words(a) for a in page.all("a[id^=choose-]")] == ["Missing : choose a track for Tune"]

    after = use(browser, song_page(browser, page, "Tune"), "Other")

    assert after.path == f"/artists/{band.mbid}"
    assert marks(built_page(browser, band)) == {"Tune": "In your library"}


def test_a_match_is_changed_only_after_fix_matches(browser, play, plex, band):
    plex.add_track(band, "Tune", album="Studio", released="1990-01-01")
    plex.add_track(band, "Tune", album="Later", released="2000-01-01")
    page = play("Tune")
    assert albums(page) == {"Tune": "Studio"}
    assert page.all("a[id^=choose-]") == []

    page = song_page(browser, page, "Tune", fixing=True)
    assert "Tourtape uses Tune , from Studio" in words(page.one(".notice"))
    use(browser, page, "Tune", album="Later")

    # Exactly this recording, although the rules prefer the other one.
    assert albums(built_page(browser, band)) == {"Tune": "Later"}
    assert plex.playlists[0].items[0][1].album == "Later"
    page = browser.open(f"/artists/{band.mbid}?fix=1")
    assert "fix=1" in page.one("#tour")["hx-get"]
    assert words(page.one("#fix-matches")) == "Done"
    assert "fix" not in page.one("#fix-matches")["href"]


def test_only_a_few_tracks_are_suggested_and_all_can_be_shown(browser, play, plex, band):
    for number in range(9):
        plex.add_track(band, f"Something {number}")
    plex.add_track(band, "The Tone")
    page = song_page(browser, play("Tune"), "Tune")

    assert (offered(page)[0], len(offered(page))) == ("The Tone", 5)

    page = browser.open(page.one("a[href*='all=1']")["href"])
    assert offered(page) == [*(f"Something {n}" for n in range(9)), "The Tone"]
    use(browser, page, "Something 7")
    assert marks(built_page(browser, band)) == {"Tune": "In your library"}


def test_the_whole_library_can_be_searched(browser, play, plex, band):
    plex.add_track(band, "One")
    guest = plex.add_artist("Side Project", mbid=None)
    plex.add_track(guest, "Hidden Tune", album="Side Album")
    page = song_page(browser, play("One", "Tune"), "Tune")
    assert offered(page) == ["One"]

    page = browser.submit(page, "Search", search="hidden")
    assert offered(page) == ["Hidden Tune"]
    assert "by Side Project, from Side Album (1997)" in words(page.one(".tracks"))
    use(browser, page, "Hidden Tune")

    assert "You chose Hidden Tune by Side Project" in built_page(browser, band).text
    assert plex.playlists[0].songs == ["One", "Hidden Tune"]
    page = browser.submit(page, "Search", search="<b>nothing")
    assert "“<b>nothing”" in page.text


def test_for_a_cover_the_original_artists_tracks_are_suggested_too(browser, play, plex, band):
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    plex.add_track(original, "Tuna", album="First")
    page = song_page(browser, play(TUNE), "Tune")

    assert offered(page) == ["Tuna"]
    # What the user chose counts, whatever the setting for covers says.
    browser.submit(browser.open("/settings/playlists"), "Save", covers="missing")
    use(browser, page, "Tuna")
    assert marks(built_page(browser, band)) == {"Tune": "In your library"}


def test_a_choice_counts_on_the_next_tour_but_not_for_other_artists(
    browser, other, mine, plex, setlistfm, band
):
    plex.add_track(other, "Mine")
    setlistfm.add_show(other, "2026-06-01", ["Tune"])
    setlistfm.add_show(band, "2026-07-01", ["Tune"], tour="Next Tour")
    track(browser, other)
    assert marks(built_page(browser, other)) == {"Tune": "Missing"}

    check_now(browser)

    page = built_page(browser, band)
    assert "Next Tour" in page.text
    assert marks(page) == {"Tune": "In your library"}


def test_a_chosen_track_that_is_gone_is_replaced_by_one_with_its_title(browser, mine, plex, band):
    plex.remove_track(mine)
    page = rebuild(browser, band)
    # The choice is kept, but there is nothing to use.
    assert marks(page)["Tune"] == "Missing"
    assert "It isn't in your library any more" in words(
        song_page(browser, page, "Tune").one(".notice")
    )

    plex.add_track(band, "Mine", album="Again")

    assert albums(rebuild(browser, band))["Tune"] == "Again"
    assert better(browser) == []


def test_another_performer_on_a_compilation_never_takes_the_place(browser, play, plex, band):
    various = plex.add_artist("Various Artists", mbid=None)
    chosen = plex.add_track(various, "Hurt", album="Comp A")
    chosen.performer = "Johnny Sample"
    page = browser.submit(song_page(browser, play("Tune"), "Tune"), "Search", search="hurt")
    use(browser, page, "Hurt")
    assert "You chose Hurt by Johnny Sample" in built_page(browser, band).text

    plex.remove_track(chosen)
    plex.add_track(various, "Hurt", album="Comp B").performer = "Nine Samples"
    assert marks(rebuild(browser, band))["Tune"] == "Missing"

    plex.add_track(various, "Hurt", album="Comp C").performer = "Johnny Sample"
    assert albums(rebuild(browser, band))["Tune"] == "Comp C"


def test_a_chosen_recording_with_a_new_id_is_still_used(browser, play, plex, band):
    plex.add_track(band, "Tune", album="Studio", released="1990-01-01")
    later = plex.add_track(band, "Tune", album="Later", released="2000-01-01")
    use(browser, song_page(browser, play("Tune"), "Tune", fixing=True), "Tune", album="Later")
    built_page(browser, band)
    plex.remove_track(later)
    plex.add_track(band, "Tune", album="Later", released="2000-01-01")

    assert albums(rebuild(browser, band))["Tune"] == "Later"
    assert better(browser) == []


@pytest.mark.parametrize("album", ["My Album", "Best Of"])
def test_a_new_name_or_a_guest_does_not_lose_a_chosen_track(browser, mine, plex, band, album):
    plex.remove_track(mine)
    plex.add_track(band, "Mine", album=album).performer = "Sample Band feat. Guest"
    assert albums(rebuild(browser, band))["Tune"] == album

    band.name = "The Renamed Band"
    plex.remove_track(next(t for t in plex.sections["1"].tracks if t.title == "Mine"))
    plex.add_track(band, "Mine", album=album)

    assert albums(rebuild(browser, band))["Tune"] == album


def test_activity_does_not_call_a_song_new_because_a_choice_was_taken_back(
    browser, play, plex, band
):
    plex.add_track(band, "Tune")
    chosen = plex.add_track(band, "Mine")
    use(browser, song_page(browser, play("Tune"), "Tune", fixing=True), "Mine")
    built_page(browser, band)
    plex.remove_track(chosen)
    page = song_page(browser, rebuild(browser, band), "Tune")
    plex.outage = "down"
    browser.submit(page, "Let Tourtape decide")
    built_page(browser, band)
    plex.outage = None

    assert "your library" not in activity(check_now(browser))[0]
    assert marks(built_page(browser, band)) == {"Tune": "In your library"}


def test_the_artist_of_a_chosen_track_can_get_an_id_later(browser, play, plex, band):
    guest = plex.add_artist("Side Project", mbid=None)
    chosen = plex.add_track(guest, "Hidden Tune")
    page = browser.submit(song_page(browser, play("Tune"), "Tune"), "Search", search="hidden")
    use(browser, page, "Hidden Tune")
    built_page(browser, band)
    guest.mbid = "99999999-1111-4111-8111-111111111111"
    plex.remove_track(chosen)
    plex.add_track(guest, "Hidden Tune", album="New Entry")

    assert albums(rebuild(browser, band))["Tune"] == "New Entry"


def test_an_id_that_means_another_track_by_now_is_not_used(browser, mine, plex, band):
    plex.remove_track(mine)
    impostor = plex.add_track(band, "Something Else")
    impostor.key, impostor.guid = mine.key, "plex://track/another"

    assert marks(rebuild(browser, band))["Tune"] == "Missing"


def test_a_choice_can_be_taken_back(browser, mine, plex, band):
    page = song_page(browser, browser.open(f"/artists/{band.mbid}"), "Tune", fixing=True)
    assert "You chose Mine" in words(page.one(".notice"))
    assert "Your choice" in words(page.one(".tracks"))

    browser.submit(page, "Let Tourtape decide")

    assert marks(built_page(browser, band))["Tune"] == "Missing"
    assert plex.playlists[0].songs == ["One"]


def test_taking_ignore_back_during_a_rebuild_is_no_news_of_the_library(browser, play, plex, band):
    for title in ("One", "Two"):
        plex.add_track(band, title)
    browser.submit(song_page(browser, play("One", "Two"), "Two", fixing=True), "Ignore this song")
    path = song_page(browser, built_page(browser, band), "Two", fixing=True).path
    handle = plex.handle

    def take_back_meanwhile(request):
        if request.query.get("type") == "10":
            plex.handle = handle
            browser.post(path, answer="reset")
        return handle(request)

    plex.handle = take_back_meanwhile
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Rebuild")
    page = built_page(browser, band)

    assert plex.handle == handle
    assert marks(page)["Two"] == "In your library"
    assert "Now in your library" not in browser.open("/activity").text


def test_activity_does_not_blame_the_library_for_a_choice(browser, mine, plex, band):
    page = song_page(browser, browser.open(f"/artists/{band.mbid}"), "Tune", fixing=True)
    plex.outage = "down"
    browser.submit(page, "Let Tourtape decide")
    built_page(browser, band)  # The rebuild has failed, so the check does it.
    plex.outage = None
    assert "your library" not in activity(check_now(browser))[0]

    page = song_page(browser, built_page(browser, band), "Tune")
    use(browser, page, "Mine")
    assert "your library" not in activity(check_now(browser))[0]

    plex.remove_track(mine)
    assert "No longer in your library: Tune." in activity(check_now(browser))[0]


def test_a_choice_survives_a_restart_and_another_library(browser, tourtape, plex_tv, mine, band):
    tourtape.restart()
    assert marks(rebuild(browser, band))["Tune"] == "In your library"

    # Its ID may mean another track there, but the title and the artist still count.
    connect_plex(browser, plex_tv)
    assert marks(rebuild(browser, band))["Tune"] == "In your library"


def test_the_id_of_a_chosen_track_is_forgotten_with_its_library(browser, plex_tv, plex, mine, band):
    plex.add_library("2", "Another Library")
    there = plex.add_artist("Sample Band", band.mbid, library="2")
    connect_plex(browser, plex_tv, library="2")
    assert marks(rebuild(browser, band))["Tune"] == "Missing"

    plex.add_track(there, "Mine", album="There", library="2")

    assert albums(rebuild(browser, band))["Tune"] == "There"


def test_without_plex_the_page_says_so_and_a_song_can_still_be_ignored(browser, play, plex, band):
    plex.add_track(band, "One")
    page = play("One", "Tune")
    plex.outage = "down"
    page = song_page(browser, page, "Tune")
    assert "can't reach" in words(page.one(".problem"))

    browser.submit(page, "Ignore this song")

    assert missing(browser) == []


def test_a_track_that_just_left_cannot_be_chosen(browser, play, plex, band):
    gone = plex.add_track(band, "Tone")
    page = song_page(browser, play("Tune"), "Tune")
    plex.remove_track(gone)

    after = use(browser, page, "Tone")

    assert after.status == 409
    assert "isn't in your library any more" in words(after.one(".problem"))
    assert browser.open(CHOICES).all(".row") == []


def test_unknown_songs_have_no_page(browser, play, band):
    play("Tune")
    assert browser.open(f"/artists/{band.mbid}/songs/0123456789abcdef").status == 404
    assert browser.post(f"/artists/{band.mbid}/songs/nope", answer="ignore").status == 404


def test_the_pages_need_a_session(other_browser, play, band):
    page = play("Tune")
    address = page.one("a[id^=choose-]")["href"]
    for path in (address, BETTER, CHOICES):
        assert "/sign-in" in other_browser.open(path).path
    other_browser.post(address, answer="ignore")
    other_browser.post(f"{BETTER}/{band.mbid}/x", answer="use")
    assert other_browser.open(address).path == "/sign-in"


# Ignoring


def test_an_ignored_song_is_neither_missing_nor_in_the_playlist(browser, play, plex, band):
    plex.add_track(band, "One")
    plex.add_track(band, "Two")
    page = play("One", "Two", "Tune")
    assert to_do(browser) == "1"

    browser.submit(song_page(browser, page, "Tune"), "Ignore this song")
    assert (missing(browser), to_do(browser)) == ([], "")
    page = built_page(browser, band)
    browser.submit(song_page(browser, page, "Two", fixing=True), "Ignore this song")

    page = built_page(browser, band)
    assert marks(page) == {"One": "In your library", "Two": "Ignored", "Tune": "Ignored"}
    assert "1 of 1 songs is in your library" in words(page.one(".tour-playlist"))
    assert plex.playlists[0].songs == ["One"]
    assert "your library" not in activity(check_now(browser))[0]

    # It can be undone where it is shown.
    browser.submit(song_page(browser, page, "Two"), "Stop ignoring")
    assert marks(built_page(browser, band))["Two"] == "In your library"
    assert plex.playlists[0].songs == ["One", "Two"]


# Better matches


def test_a_better_match_waits_for_an_answer(browser, mine, plex, band):
    assert (better(browser), to_do(browser)) == ([], "")
    plex.add_track(band, "Tune", album="New Album")

    check_now(browser)

    assert better(browser) == [
        "Tune Sample Band New: Tune by Sample Band, from New Album"
        " Yours: Mine by Sample Band, from My Album"
    ]
    assert to_do(browser) == "1"
    assert "1 better match" in words(browser.open("/missing").one("#missing"))
    assert plex.playlists[0].songs == ["One", "Mine"]

    assert answer(browser, "Use it").path == BETTER

    assert albums(built_page(browser, band))["Tune"] == "New Album"
    assert plex.playlists[0].songs == ["One", "Tune"]
    assert (better(browser), to_do(browser)) == ([], "")
    assert browser.open(CHOICES).all(".row") == []


def test_after_keep_mine_only_another_track_is_offered(browser, mine, plex, band):
    arrived = plex.add_track(band, "Tune", album="New Album")
    rebuild(browser, band)

    answer(browser, "Keep mine")
    assert better(browser) == []
    rebuild(browser, band)
    assert better(browser) == []
    assert plex.playlists[0].songs == ["One", "Mine"]
    # Plex can give the same track a new ID.
    plex.remove_track(arrived)
    plex.add_track(band, "Tune", album="New Album")
    rebuild(browser, band)
    assert better(browser) == []

    plex.add_track(band, "Tune", album="Older", released="1980-01-01")
    rebuild(browser, band)
    assert "from Older" in better(browser)[0]


def test_what_was_there_when_the_user_chose_is_no_better_match(browser, play, plex, band):
    first = plex.add_track(band, "Tune", album="First", released="1980-01-01")
    plex.add_track(band, "Tune", album="Second", released="1990-01-01")
    plex.add_track(band, "Mine")
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    plex.add_track(original, "Tune", album="Theirs")
    use(browser, song_page(browser, play(TUNE), "Tune", fixing=True), "Mine")
    built_page(browser, band)

    # Each of these changes what Tourtape would match by itself, but nothing arrived.
    browser.submit(browser.open("/settings/playlists"), "Save", version="latest")
    built_page(browser, band)
    assert better(browser) == []
    plex.remove_track(first)
    rebuild(browser, band)
    assert better(browser) == []


def test_the_original_artists_tracks_were_there_too(browser, play, plex, band):
    original = plex.add_artist("The Original", TUNE["cover"]["mbid"])
    plex.add_track(original, "Tune")
    plex.add_track(band, "Mine")
    page = play(TUNE)
    browser.submit(browser.open("/settings/playlists"), "Save", covers="missing")
    use(browser, song_page(browser, built_page(browser, band), "Tune"), "Mine")
    built_page(browser, band)

    browser.submit(browser.open("/settings/playlists"), "Save", covers="original")

    assert albums(built_page(browser, band)) == {"Tune": "Sample Album"}
    assert "You chose Mine" in browser.open(page.path).text
    assert better(browser) == []


def test_a_new_title_for_an_old_track_is_no_arrival(browser, play, plex, band):
    plex.add_track(band, "Mine")
    old = plex.add_track(band, "Something Else")
    use(browser, song_page(browser, play("Tune"), "Tune"), "Mine")
    built_page(browser, band)
    old.title = "Tune"

    rebuild(browser, band)

    assert better(browser) == []


def test_what_another_library_has_already_is_no_arrival(browser, plex_tv, plex, mine, band):
    plex.add_library("2", "Another Library")
    there = plex.add_artist("Sample Band", band.mbid, library="2")
    for title in ("Mine", "Tune"):
        plex.add_track(there, title, album="There", library="2")

    connect_plex(browser, plex_tv, library="2")

    assert "You chose Mine" in rebuild(browser, band).text
    assert better(browser) == []


def test_the_track_in_use_is_not_offered_again(browser, play, plex, band):
    first = plex.add_track(band, "Tune", album="First")
    second = plex.add_track(band, "Tune", album="Second", released="2010-01-01")
    use(browser, song_page(browser, play("Tune"), "Tune", fixing=True), "Tune", album="Second")
    built_page(browser, band)
    plex.remove_track(first)
    plex.remove_track(second)
    plex.add_track(band, "Tune", album="Third")

    assert albums(rebuild(browser, band))["Tune"] == "Third"
    assert better(browser) == []


def test_use_it_keeps_the_choice_if_the_new_track_just_left(browser, mine, plex, band):
    arrived = plex.add_track(band, "Tune", album="New Album")
    rebuild(browser, band)
    plex.remove_track(arrived)

    page = answer(browser, "Use it")

    assert "your choice stays" in words(page.one(".problem"))
    assert albums(built_page(browser, band))["Tune"] == "My Album"
    assert better(browser) == []


def test_a_search_goes_on_when_plex_sends_fewer_at_once(browser, play, plex, band):
    guest = plex.add_artist("Side Project")
    for number in range(7):
        plex.add_track(guest, f"Hidden {number}")
    assert plex.largest_page < 7

    page = browser.submit(song_page(browser, play("Tune"), "Tune"), "Search", search="hidden")

    assert len(offered(page)) == 7


def test_an_offer_is_withdrawn_if_the_track_is_gone(browser, mine, plex, band):
    arrived = plex.add_track(band, "Tune", album="New Album")
    rebuild(browser, band)
    page = browser.open(BETTER)
    plex.remove_track(arrived)
    rebuild(browser, band)

    # The page was still open.
    browser.submit(page, "Use it for Tune")

    assert better(browser) == []
    assert albums(built_page(browser, band))["Tune"] == "My Album"


def test_better_matches_can_be_used_automatically(browser, mine, plex, band):
    set_better(browser, "use")
    plex.add_track(band, "Tune", album="New Album")

    # Activity only tells about checks, so nothing changes silently before one.
    assert albums(rebuild(browser, band))["Tune"] == "My Album"
    assert better(browser) == []

    newest = activity(check_now(browser))[0]

    assert "A better match replaced your choice for Tune: Tune from New Album." in newest
    assert "in your library" not in newest
    assert albums(built_page(browser, band))["Tune"] == "New Album"
    assert browser.open(CHOICES).all(".row") == []


def test_what_already_waits_is_used_after_the_setting_changes(browser, mine, plex, band):
    plex.add_track(band, "Tune", album="New Album")
    rebuild(browser, band)
    assert better(browser)

    set_better(browser, "use")
    built_page(browser, band)
    assert better(browser) == []
    check_now(browser)

    assert albums(built_page(browser, band))["Tune"] == "New Album"


@pytest.mark.parametrize("setting", ["ask", "use"])
def test_ignored_songs_are_left_alone(browser, play, plex, band, setting):
    plex.add_track(band, "One")
    browser.submit(song_page(browser, play("One", "Tune"), "Tune"), "Ignore this song")
    set_better(browser, setting)
    plex.add_track(band, "Tune")

    check_now(browser)

    assert marks(built_page(browser, band))["Tune"] == "Ignored"
    assert better(browser) == []


def test_ignoring_a_missing_song_on_its_page_needs_no_rebuild(browser, play, plex, band):
    plex.add_track(band, "One")
    page = song_page(browser, play("One", "Tune"), "Tune")
    plex.requests.clear()

    browser.submit(page, "Ignore this song")

    assert missing(browser) == []
    assert not is_building(browser.open(f"/artists/{band.mbid}"))
    assert plex.requests == []


def test_the_setting_rebuilds_only_for_artists_with_a_chosen_track(
    browser, other, mine, plex, setlistfm, band
):
    setlistfm.add_show(other, "2026-06-01", ["One"])
    track(browser, other)
    built_page(browser, other)
    plex.gate.clear()  # So a rebuild can't end before it is seen.

    set_better(browser, "use")

    assert is_building(browser.open(f"/artists/{band.mbid}"))
    assert not is_building(browser.open(f"/artists/{other.mbid}"))
    plex.gate.set()
    built_page(browser, band)


# The lists


def test_to_do_has_two_parts(browser, play, band):
    play("Tune")
    page = browser.open("/missing")
    assert [words(a) for a in page.all(".sidebar .part")] == ["Missing", "Better matches"]
    assert words(page.one(".sidebar .part[aria-current]")) == "Missing"
    page = browser.open(BETTER)
    assert words(page.one(".sidebar .part[aria-current]")) == "Better matches"
    assert words(page.one(".part-tabs [aria-current]")) == "Better matches"
    assert "To do" in words(page.one(".sidebar > [aria-current=true]"))
    # They are only shown there.
    page = browser.open("/artists")
    assert page.all(".part, .part-tabs") == []


def test_settings_list_what_was_chosen_and_ignored(browser, mine, plex, band):
    plex.add_track(band, "Extra", album="My Album")
    page = song_page(browser, browser.open(f"/artists/{band.mbid}"), "One", fixing=True)
    browser.submit(page, "Ignore this song")
    built_page(browser, band)

    page = browser.open(CHOICES)
    assert [words(row.h3) for row in page.all("#chosen .row")] == ["Tune"]
    assert "Mine by Sample Band, from My Album" in words(page.one("#chosen .row"))
    assert [words(row.h3) for row in page.all("#ignored .row")] == ["One"]

    page = use(browser, song_page(browser, page, "Tune"), "Extra")
    assert page.path == CHOICES
    assert "Extra" in words(page.one("#chosen .row"))
    page = browser.submit(page, "Stop ignoring : One")
    page = browser.submit(page, "Let Tourtape decide : Tune")

    assert page.path == CHOICES
    assert page.all(".row") == []
    assert marks(built_page(browser, band)) == {"One": "In your library", "Tune": "Missing"}


def test_your_choices_can_change_without_loading_the_page_again(browser, mine):
    page = browser.open(CHOICES)

    form = page.form("Let Tourtape decide : Tune")
    after = browser.submit(page, "Let Tourtape decide : Tune")

    assert form["hx-post"] == form["action"]
    assert form["hx-select"] == form["hx-target"]
    assert len(page.all(form["hx-target"])) == len(after.all(form["hx-target"])) == 1


def test_a_choice_can_be_undone_after_the_artist_is_no_longer_tracked(browser, mine, band):
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")
    page = browser.submit(browser.open(CHOICES), "Let Tourtape decide : Tune")
    assert page.all(".row") == []


def test_adding_an_album_reminds_of_the_choice(browser, play, plex, lidarr, band):
    lidarr.add_album(lidarr.add_artist(band), "Sample Album", ["Tune"])
    plex.add_track(band, "Tone")
    play("Tune")
    connect_lidarr(browser, lidarr)
    page = let_time_pass(browser, "/missing", lambda page: page.all("a[id$=-add]"))

    page = browser.open(page.one("a[id$=-add]")["href"])

    [link] = [a for a in page.all("main a") if words(a) == "Browse library"]
    assert offered(browser.open(link["href"])) == ["Tone"]
