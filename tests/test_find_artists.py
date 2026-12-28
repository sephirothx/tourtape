"""Searching and filtering the Artists page."""

import pytest

from tests.steps import (
    artist_names,
    built_page,
    choose_look,
    connect_plex,
    enter_key,
    tour_page,
    track,
)

NAMES = ["Björk Tribute", "Sample Band", "Sample Trio", "The Others"]


@pytest.fixture
def artists(browser, plex_tv, plex):
    """Four library artists, of which Sample Trio is tracked."""
    made = {name: plex.add_artist(name) for name in NAMES}
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, made["Sample Trio"])
    return made


def find(browser, **asked):
    return browser.submit(browser.open("/artists"), "Search", **asked)


@pytest.mark.parametrize(
    ("search", "found"),
    [
        ("", NAMES),
        ("sample", ["Sample Band", "Sample Trio"]),
        ("  BAND ", ["Sample Band"]),
        ("bjork", ["Björk Tribute"]),
        ("BJÖRK", ["Björk Tribute"]),
    ],
)
def test_artists_are_found_by_a_part_of_their_name(browser, artists, search, found):
    page = find(browser, search=search)

    assert artist_names(page) == found
    assert page.one("#search")["value"] == search
    assert "1 tracked of 4 in your library" in page.text


def test_letters_with_strokes_and_joined_letters_are_found_without_them(browser, plex_tv, plex):
    for name in ("Trøndertun Ænima", "Łódź Đorđe", "Weißer Œuvre", "Мой"):
        plex.add_artist(name)
    connect_plex(browser, plex_tv)

    def found(search):
        return artist_names(find(browser, search=search))

    assert found("trondertun aen") == found("Trøndertun") == ["Trøndertun Ænima"]
    assert found("LODZ dord") == ["Łódź Đorđe"]
    assert found("weisser oeuvre") == ["Weißer Œuvre"]
    assert found("мой") == ["Мой"]


def test_artists_are_filtered_by_whether_they_are_tracked(browser, artists):
    assert artist_names(find(browser, show="tracked")) == ["Sample Trio"]
    assert artist_names(find(browser, show="untracked")) == [
        "Björk Tribute",
        "Sample Band",
        "The Others",
    ]
    page = find(browser, search="sample", show="untracked")
    assert artist_names(page) == ["Sample Band"]
    assert page.one("[name=show][checked]")["value"] == "untracked"


def test_the_page_says_so_when_nothing_is_found(browser, artists):
    assert "No artist matches that search" in find(browser, search="zzz").text

    browser.submit(browser.open(f"/artists/{artists['Sample Trio'].mbid}"), "Stop tracking")
    assert "You don't track any artists yet" in find(browser, show="tracked").text


def test_the_open_list_keeps_what_was_asked_for(browser, artists, plex, clock):
    """The list is replaced by itself. The page sends the search along each time."""
    asks_for = find(browser, search="sample").one("#artists")["hx-get"] + "&search=sample"
    assert browser.open(asks_for).status == 204

    plex.add_artist("Sample Newcomer")
    clock.advance(minutes=6)
    browser.open(asks_for)
    page = browser.wait_for(asks_for, lambda page: len(page.all(".card")) == 3)
    assert artist_names(page) == ["Sample Band", "Sample Newcomer", "Sample Trio"]

    assert artist_names(browser.open(asks_for.replace("=sample", "=others"))) == ["The Others"]


def test_the_switch_keeps_what_was_asked_for(browser, artists, tourtape):
    switch = find(browser, search="sample").form("Track Sample Band")

    answer = browser.http.post(
        tourtape.url + switch["hx-post"],
        data={"tracked": "yes", "search": "sample", "show": "untracked"},
        headers={"Origin": tourtape.url, "HX-Request": "true"},
    )

    assert "2 tracked of 4" in answer.text
    assert "Sample Band" not in answer.text  # It is tracked now.
    assert "The Others" not in answer.text


def test_changing_the_view_keeps_what_was_asked_for(browser, artists):
    page = browser.submit(find(browser, search="sample & band", show="untracked"), "Table")

    assert page.one("#search")["value"] == "sample & band"
    assert page.one("[name=show][checked]")["value"] == "untracked"


def test_opened_songs_stay_open_when_the_list_is_replaced(browser, artists, setlistfm):
    setlistfm.add_show(artists["Sample Trio"], "2026-06-01", ["One"])
    tour_page(browser, artists["Sample Trio"])
    page = choose_look(browser, "/artists", "Table")
    assert page.one("[name=open]")["form"] == "find"  # So it is sent along with the search.
    assert not page.one("[name=open]").has_attr("checked")

    page = browser.open(f"/artists/list?search=sample&open={artists['Sample Trio'].mbid}")

    assert page.one("[name=open]").has_attr("checked")


def test_a_search_cannot_change_the_page(browser, artists):
    page = find(browser, search='"><script>alert(1)</script>')

    assert page.one("#search")["value"] == '"><script>alert(1)</script>'
    assert "alert" not in "".join(script.get_text() for script in page.all("script"))


def test_the_way_back_from_an_artist_leads_to_the_same_list(browser, artists, setlistfm):
    page = find(browser, search="sample & trio", show="tracked")
    assert page.path == "/artists"
    page = find(browser, search="sample", show="tracked")
    setlistfm.add_show(artists["Sample Trio"], "2026-06-01", ["One"])
    built_page(browser, artists["Sample Trio"])

    page = browser.open(page.one(".card h2 a")["href"])
    page = browser.submit(page, "Song table")
    page = browser.open(page.one("#tour")["hx-get"].partition("seen=")[0])  # Replaces the page.
    page = browser.submit(page, "Rebuild now")
    page = browser.submit(page, "Stop tracking")

    page = browser.open(page.one("#to-artists")["href"])
    assert page.one("#search")["value"] == "sample"
    assert page.one("[name=show][checked]")["value"] == "tracked"
