"""What the user can choose about how pages look: the theme, and the view of artists and tours."""

import re
from hashlib import sha256

import pytest

from tests.steps import (
    artist_names,
    built_page,
    choose_look,
    connect_plex,
    enter_key,
    sign_in_with_plex,
    state,
    track,
)

CHOOSE = ": choose a track for"


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def tour(browser, plex_tv, setlistfm, band):
    """The path of the page of a tour that was read."""
    for day in (1, 2):
        setlistfm.add_show(band, f"2026-06-0{day}", ["Opener", "Closer"], ["Goodbye"])
    setlistfm.add_show(band, "2026-06-03", ["Opener", "Rarity"], ["Goodbye"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    return built_page(browser, band).path


def theme(page) -> tuple[str, str]:
    return page.html.html["data-theme"], page.one("meta[name=color-scheme]")["content"]


# Styles and scripts


def test_new_styles_and_scripts_have_new_addresses(browser, tour):
    """A browser keeps files for a while without asking, also when an update changed them."""
    for path in (tour, "/artists", "/missing", "/settings/connections", "/setup/artists"):
        page = browser.open(path)
        files = [tag["href"] for tag in page.all("link[rel=stylesheet]")]
        files += [tag["src"] for tag in page.all("script[src]")]
        assert len(files) > 2
        for file in files:
            content = browser.open(file).response.content
            name, _, version = file.partition("?")
            named = re.search(r"-\d+\.\d+", name)  # Its name has the version already.
            assert named or version == sha256(content).hexdigest()[:16], file


# The theme


def test_pages_follow_the_device_until_a_theme_is_chosen(browser, plex_tv, plex):
    assert theme(browser.open("/")) == ("device", "light dark")  # The first step of setup.

    assert theme(connect_plex(browser, plex_tv)) == ("device", "light dark")


@pytest.mark.parametrize(("button", "expected"), [("Dark", "dark"), ("Light", "light")])
def test_a_chosen_theme_counts_on_every_page_and_device(
    browser, other_browser, tourtape, plex_tv, tour, button, expected
):
    page = choose_look(browser, "/settings/connections", button)
    assert page.one("#setting-theme [aria-pressed=true]").get_text(strip=True) == button

    tourtape.restart()

    pages = ["/artists", tour, "/tours", "/settings/playlists", "/settings/security"]
    pages += ["/setup/setlistfm", "/setup/media-server", "/artists/unknown"]
    for path in pages:
        assert theme(browser.open(path)) == (expected, expected), path
    signed_out = other_browser.open("/")
    assert signed_out.title == "Sign in to Tourtape"
    assert theme(signed_out) == (expected, expected)


def test_the_theme_can_follow_the_device_again(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    choose_look(browser, "/settings/connections", "Dark")

    page = choose_look(browser, "/settings/connections", "Same as the device")

    assert theme(page) == ("device", "light dark")


# The views


def test_artists_are_cards_until_the_table_is_chosen(
    browser, other_browser, tourtape, plex_tv, plex, tour
):
    plex.add_artist("Unknown Band", mbid=None)
    assert artist_names(browser.open("/artists")) == ["Sample Band"]

    page = choose_look(browser, "/artists", "Table")

    assert page.path == "/artists"
    assert page.all(".card") == []
    [row] = page.all(".artist-row")
    assert row.a["href"] == tour
    assert row.select_one("[role=switch]")["aria-checked"] == "true"
    for fact in ("Sample Band", "On tour", "Sample Tour", "1 June 2026 to 3 June 2026"):
        assert fact in row.get_text(" ", strip=True)
    assert [cell.get_text(strip=True) for cell in row.select(".shows")] == ["3"]

    tourtape.restart()
    sign_in_with_plex(other_browser, plex_tv)
    assert other_browser.open("/artists").all(".artist-row")

    assert artist_names(choose_look(browser, "/artists", "Cards")) == ["Sample Band"]


def test_the_table_shows_the_songs_of_a_tour(browser, tour, band):
    page = choose_look(browser, "/artists", "Table")

    opened = page.one(".opened")
    assert [song.get_text(strip=True) for song in opened.select(".song")] == [
        "Opener",
        "Closer",
        "Goodbye",
        "Rarity",
    ]
    assert "Other songs" in opened.get_text()
    assert opened.select("a[href^='https://www.setlist.fm/']")


def test_a_tour_is_a_setlist_sheet_until_the_song_table_is_chosen(
    browser, other_browser, tourtape, plex_tv, tour
):
    page = browser.open(tour)
    assert page.all(".sheet") and not page.all(".song-table")

    page = choose_look(browser, tour, "Song table")

    assert page.path == tour
    assert state(page) == "On tour"
    assert page.all(".sheet") == []
    rows = [
        [cell.get_text(" ", strip=True) for cell in row.select("td")]
        for row in page.all(".song-table tbody tr")
    ]
    assert rows == [
        ["1", f"Opener Missing {CHOOSE} Opener", "", "100%"],
        ["2", f"Closer Missing {CHOOSE} Closer", "", "67%"],
        ["3", f"Goodbye Encore Missing {CHOOSE} Goodbye", "", "100%"],
        ["4", f"Rarity Missing {CHOOSE} Rarity", "", "33%"],
    ]

    tourtape.restart()
    sign_in_with_plex(other_browser, plex_tv)
    assert other_browser.open(tour).all(".song-table")

    assert choose_look(browser, tour, "Setlist sheet").all(".sheet")


def test_an_open_tour_page_follows_a_view_chosen_elsewhere(browser, tour):
    asks_for = browser.open(tour).one("#tour")["hx-get"]
    assert browser.open(asks_for).status == 204

    choose_look(browser, tour, "Song table")

    assert browser.open(asks_for).all(".song-table")


@pytest.mark.parametrize("back", ["https://example.com/", "//example.com/", "/\\example.com/"])
def test_choosing_a_view_never_leads_to_another_site(browser, plex_tv, plex, back):
    connect_plex(browser, plex_tv)

    page = browser.post("/settings/look", artists="table", back=back)

    assert page.url.startswith(browser.app.url)


def test_a_view_that_does_not_exist_changes_nothing(browser, plex_tv, band):
    connect_plex(browser, plex_tv)

    browser.post("/settings/look", artists="nonsense", theme="nonsense")

    page = browser.open("/artists")
    assert artist_names(page) == ["Sample Band"]
    assert theme(page) == ("device", "light dark")
