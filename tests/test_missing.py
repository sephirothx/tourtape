"""The Missing page: every missing song of the tracked artists' latest tours."""

import pytest

from tests.fakes.setlistfm import song
from tests.steps import built_page, connect_plex, enter_key, let_time_pass, rebuild, track


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def other(plex):
    return plex.add_artist("Other Band")


@pytest.fixture
def track_all(browser, plex_tv):
    """Connects everything, tracks the artists and waits until their songs were looked for."""

    def run(*artists):
        connect_plex(browser, plex_tv)
        enter_key(browser)
        for artist in artists:
            track(browser, artist)
        for artist in artists:
            built_page(browser, artist)
        return browser.open("/missing")

    return run


def text(tag) -> str:
    return " ".join(tag.get_text(" ").split())


def entries(page) -> list[tuple[str, ...]]:
    """The song, artist, tour and share of shows of each entry."""
    return [
        tuple(
            text(place.select_one(part))
            for place, part in ((row, ".song"), (card, ".artist"), (card, ".tour"), (row, ".share"))
        )
        for card in page.all(".missing-card")
        for row in card.select(".missing-song")
    ]


def missing_songs(page) -> list[str]:
    return [song for song, *_ in entries(page)]


def count(page) -> str:
    """The number of missing songs in the sidebar, or nothing."""
    return page.one(".sidebar #missing-count").get_text(strip=True)


def test_missing_songs_are_listed_with_the_most_played_first(
    track_all, plex, setlistfm, band, other
):
    plex.add_track(band, "Owned")
    setlistfm.add_show(band, "2026-06-01", ["Owned", "Rare", "Often"], tour="Long Tour")
    setlistfm.add_show(band, "2026-06-02", ["Owned", "Often"], tour="Long Tour")
    setlistfm.add_show(band, "2026-06-03", ["Owned", "Often"], tour="Long Tour")
    setlistfm.add_show(band, "2026-06-04", ["Owned"], tour="Long Tour")
    # Played less often than the band's, but at every show.
    setlistfm.add_show(other, "2026-06-01", ["Always"], tour="Short Tour")

    page = track_all(band, other)

    assert entries(page) == [
        ("Always", "Other Band", "Short Tour", "100%"),
        ("Often", "Sample Band", "Long Tour", "75%"),
        ("Rare", "Sample Band", "Long Tour", "25%"),
    ]
    assert [text(card.header.p) for card in page.all(".missing-card")] == [
        "Short Tour",
        "Long Tour",
    ]
    assert page.all("a[href='https://www.setlist.fm/']")


def test_after_a_tie_comes_the_song_played_at_more_shows_and_then_the_artists_by_name(
    track_all, plex, setlistfm, band, other
):
    accented = plex.add_artist("Élan Trio")
    for day in ("2026-06-01", "2026-06-02"):
        setlistfm.add_show(band, day, ["Zebra", "Apple"])
    setlistfm.add_show(other, "2026-06-01", ["Middle"])
    setlistfm.add_show(accented, "2026-06-01", ["Last"])

    page = track_all(band, other, accented)

    # The artist's songs in concert order.
    assert missing_songs(page) == ["Zebra", "Apple", "Last", "Middle"]


def test_a_missing_cover_names_the_original_artist(track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Own Song", song("Borrowed", cover="First Singer")])

    own, cover = track_all(band).all(".missing-song")

    assert "cover" not in text(own)
    assert "First Singer cover" in text(cover)


def test_the_same_song_of_two_artists_is_two_entries(track_all, setlistfm, band, other):
    for artist in (band, other):
        setlistfm.add_show(artist, "2026-06-01", [song("Borrowed", cover="First Singer")])

    page = track_all(band, other)

    assert [entry[:2] for entry in entries(page)] == [
        ("Borrowed", "Other Band"),
        ("Borrowed", "Sample Band"),
    ]
    assert len({row["id"] for row in page.all(".missing-song")}) == 2
    assert count(page) == "2"


def test_every_page_shows_how_many_songs_are_missing(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two", "Three"])
    track_all(band)

    for path in ("/artists", f"/artists/{band.mbid}", "/tours", "/missing", "/no-such-page"):
        assert count(browser.open(path)) == "3", path


def test_the_count_can_be_asked_for_by_itself(browser, new_browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    asks = track_all(band).one("#missing-count")
    assert asks["hx-get"].startswith("/missing/count")
    assert browser.open(asks["hx-get"]).status == 204  # Nothing new.

    browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")

    part = browser.open(asks["hx-get"])
    assert part.one("#missing-count").get_text(strip=True) == ""
    # Someone who isn't signed in learns nothing.
    stranger = new_browser()
    assert "missing" not in stranger.open("/sign-in").response.text.lower()
    assert "missing-count" not in stranger.open("/no-such-page").response.text
    assert stranger.open("/missing/count").path == "/sign-in"
    assert stranger.open("/missing").path == "/sign-in"


# Leaving the list


def test_a_song_that_is_matched_later_leaves_the_list(browser, track_all, plex, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    page = track_all(band)
    stays = page.all(".missing-song")[1]["id"]
    asks = page.one("#missing")["hx-get"]
    assert browser.open(asks).status == 204  # Nothing new.

    plex.add_track(band, "One")
    rebuild(browser, band)

    assert missing_songs(browser.open(asks)) == ["Two"]  # An open page gets the new list.
    page = browser.open("/missing")
    assert missing_songs(page) == ["Two"]
    assert page.one(".missing-song")["id"] == stays
    assert count(page) == "1"


def test_the_songs_of_an_artist_leave_with_them(browser, track_all, setlistfm, band, other):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    setlistfm.add_show(other, "2026-06-01", ["Two"])
    track_all(band, other)

    browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")

    page = browser.open("/missing")
    assert missing_songs(page) == ["Two"]
    assert count(page) == "1"


def test_only_the_latest_tour_counts(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-05-01", ["Old", "Both"], tour="Winter Tour")
    page = track_all(band)
    assert missing_songs(page) == ["Old", "Both"]

    setlistfm.add_show(band, "2026-06-01", ["New", "Both"], tour="Summer Tour")
    page = browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")
    browser.submit(page, "Track Sample Band")
    let_time_pass(browser, page.path, lambda page: "Summer Tour" in page.text)
    built_page(browser, band)

    assert [(entry[0], entry[2]) for entry in entries(browser.open("/missing"))] == [
        ("New", "Summer Tour"),
        ("Both", "Summer Tour"),
    ]


# Ignoring


def test_every_missing_song_can_be_ignored_and_chosen_from_the_library(
    browser, track_all, setlistfm, band
):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])

    page = track_all(band)

    for row in page.all(".missing-song"):
        title = text(row.select_one(".song"))
        assert f"Ignore {title}" in [text(button) for button in row.select("button")]
        [link] = row.select("a[id$=-choose]")
        assert browser.open(link["href"]).one("h1").get_text() == title


def test_ignoring_a_song_can_be_undone_at_once(browser, track_all, setlistfm, band, other):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    setlistfm.add_show(other, "2026-06-01", ["One"])
    track_all(band, other)

    page = ignore_of(browser, band, "One")

    assert page.path == "/missing"
    assert [entry[:2] for entry in entries(page)] == [("One", "Other Band"), ("Two", "Sample Band")]
    assert count(page) == "2"
    assert "One is ignored" in text(page.one(".undo"))
    assert "You ignore 1 song. Show it" in text(page.one("#missing"))
    built_page(browser, band)

    page = browser.submit(page, "Undo")

    assert page.path == "/missing"
    assert page.all(".undo") == []
    built_page(browser, band)
    page = browser.open("/missing")
    assert ("One", "Sample Band") in [entry[:2] for entry in entries(page)]
    assert "You ignore" not in page.text
    said = [text(entry) for entry in browser.open("/activity").all(".entry")]
    assert any("You ignored this song." in entry for entry in said)
    assert any("You let Tourtape decide again." in entry for entry in said)


def ignore_of(browser, artist, title: str):
    """Ignores this artist's song, as another artist can have one with the same title."""
    page = browser.open("/missing")
    [form] = [
        form
        for form in page.one(f"#artist-{artist.mbid}").select(".missing-song form")
        if text(form.button) == f"Ignore {title}"
    ]
    fields = {field["name"]: field["value"] for field in form.select("input")}
    return browser.post(form["action"], **fields)


def test_only_missing_songs_can_be_ignored_here(browser, track_all, plex, setlistfm, band):
    plex.add_track(band, "Owned")
    setlistfm.add_show(band, "2026-06-01", ["Owned", "One"])
    page = track_all(band)
    links = [a["href"] for a in browser.open(f"/artists/{band.mbid}?fix=1").all("main a[href]")]
    [owned] = {a.split("/songs/")[1][:16] for a in links if "/songs/" in a} - {
        page.one("a[id$=-choose]")["href"].split("/songs/")[1][:16]
    }

    page = browser.post("/missing/ignore", artist=band.mbid, songs=owned)
    assert page.path == "/missing"
    assert page.all(".undo") == []
    assert "You ignore" not in page.text
    assert browser.post("/missing/ignore", artist="nobody", songs="x").path == "/missing"


def test_ignoring_needs_a_session(new_browser, browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    form = track_all(band).one(".missing-song form")
    fields = {field["name"]: field["value"] for field in form.select("input")}

    new_browser().post("/missing/ignore", **fields)

    assert missing_songs(browser.open("/missing")) == ["One"]


# Nothing to list


def test_the_page_says_so_when_nothing_is_missing(track_all, plex, setlistfm, band):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])

    page = track_all(band)

    assert "Nothing is missing" in page.text
    assert entries(page) == []
    assert count(page) == ""


def test_without_tracked_artists_the_page_leads_to_them(browser, plex_tv, band):
    connect_plex(browser, plex_tv)

    page = browser.open("/missing")

    assert "Nothing is missing" not in page.text
    assert "You don't track any artists yet" in page.text


def test_without_any_tour_nothing_was_looked_for(track_all, band):
    page = track_all(band)  # setlist.fm has no shows.

    assert "Nothing is missing" not in page.text
    assert "No tour" in page.one("#missing").get_text()


# Not looked for yet


def test_nothing_is_said_to_be_complete_before_the_shows_were_read(
    browser, plex_tv, plex, setlistfm, band
):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    connect_plex(browser, plex_tv)
    track(browser, band)  # There is no key yet.

    page = browser.wait_for("/missing", lambda page: page.all(".problem"))

    assert "Nothing is missing" not in page.text
    assert "still has to check Sample Band" in page.text
    assert page.all(".problem a[href='/settings/connections#setting-setlistfm-key']")


def test_songs_that_were_not_looked_for_are_not_missing(
    browser, track_all, plex, setlistfm, band, other
):
    plex.add_track(band, "One").year = "not a year"  # Reading the band's tracks fails.
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    setlistfm.add_show(other, "2026-06-01", ["Three"])

    page = track_all(band, other)

    assert missing_songs(page) == ["Three"]
    assert count(page) == "1"
    assert "still has to check Sample Band" in page.text

    browser.submit(browser.open(f"/artists/{other.mbid}"), "Stop tracking")
    page = browser.open("/missing")
    assert entries(page) == []
    assert "Nothing is missing" not in page.text
    assert "doesn't understand" in page.one(".problem").get_text()


def test_another_library_starts_without_missing_songs(
    browser, plex_tv, track_all, plex, setlistfm, band
):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    assert count(track_all(band)) == "1"
    plex.add_library("3", "More music")
    same_band = plex.add_artist("Sample Band", band.mbid, library="3")
    plex.add_track(same_band, "One", library="3").year = "not a year"  # Reading it fails.

    connect_plex(browser, plex_tv, library="3")
    built_page(browser, band)

    page = browser.open("/missing")
    assert (entries(page), count(page)) == ([], "")
    assert "still has to check Sample Band" in page.text


def test_many_waiting_artists_are_only_counted(browser, plex_tv, plex):
    artists = [plex.add_artist(f"Band {number}") for number in range(4)]
    connect_plex(browser, plex_tv)
    for artist in artists:
        track(browser, artist)

    page = browser.open("/missing")

    assert "still has to check 4 artists" in page.text
