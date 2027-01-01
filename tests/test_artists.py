import time

import pytest

from tests.steps import artist_names, artists_page, connect_plex, is_reading


def test_every_artist_in_the_library_is_shown(browser, plex_tv, plex):
    names = [f"Band {number:02}" for number in range(1, 12)]
    for name in names:
        plex.add_artist(name)

    page = connect_plex(browser, plex_tv)

    assert artist_names(page) == names
    assert "11 in your library" in page.text


def test_an_artist_that_plex_lists_twice_is_shown_once(browser, plex_tv, plex):
    for name in ("Band A", "Band B", "Band C", "Band D"):
        plex.add_artist(name)
    plex.repeats_rows = True

    page = connect_plex(browser, plex_tv)

    assert artist_names(page) == ["Band A", "Band B", "Band C", "Band D"]


def test_an_artist_without_a_name_does_not_break_the_page(browser, plex_tv, plex):
    plex.add_artist("Sample Band")
    plex.add_artist("")

    assert len(connect_plex(browser, plex_tv).all(".card")) == 2


def test_an_artist_without_a_musicbrainz_id_is_shown_but_cannot_be_tracked(browser, plex_tv, plex):
    plex.add_artist("Known Band")
    plex.add_artist("Unknown Band", mbid=None)

    known, unknown = connect_plex(browser, plex_tv).all(".card")

    assert "Can't be tracked" not in known.get_text()
    assert "Can't be tracked" in unknown.get_text()


def test_an_id_that_the_listing_leaves_out_is_looked_up(browser, plex_tv, plex):
    plex.add_artist("Sample Band", id_in_listing=False)

    [card] = connect_plex(browser, plex_tv).all(".card")

    assert "Can't be tracked" not in card.get_text()


def test_two_entries_with_the_same_musicbrainz_id_are_one_artist(browser, plex_tv, plex):
    mbid = "22222222-2222-4222-8222-222222222222"
    plex.add_artist("Sample Band", mbid)
    plex.add_artist("Sample Band (live)", mbid)
    plex.add_artist("Sample Band", "33333333-3333-4333-8333-333333333333")

    page = connect_plex(browser, plex_tv)

    assert artist_names(page) == ["Sample Band", "Sample Band"]


def test_pictures_come_through_tourtape(browser, plex_tv, plex):
    plex.add_artist("Sample Band")
    plex.add_artist("Unseen Band", picture=False)

    sample, unseen = connect_plex(browser, plex_tv).all(".card")

    picture = browser.open(sample.img["src"])
    assert picture.response.headers["content-type"] == "image/png"
    assert picture.response.content.startswith(b"\x89PNG")
    assert unseen.img is None
    assert "UB" in unseen.get_text()

    plex.outage = "down"  # Tourtape keeps the pictures it has shown.
    assert browser.open(sample.img["src"]).response.content == picture.response.content


def test_the_open_page_follows_the_library(browser, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    asks_for = connect_plex(browser, plex_tv).one("#artists")["hx-get"]
    assert browser.open(asks_for).status == 204  # Nothing new.

    plex.add_artist("Second Band")
    clock.advance(minutes=6)
    browser.open(asks_for)
    page = browser.wait_for(asks_for, lambda p: p.status == 200 and not is_reading(p))

    assert artist_names(page) == ["Sample Band", "Second Band"]


def test_an_artist_removed_from_the_library_disappears(browser, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    plex.sections["1"].artists.clear()
    clock.advance(minutes=6)

    page = artists_page(browser)

    assert artist_names(page) == []
    assert "no artists yet" in page.text


@pytest.mark.parametrize("trouble", ["down", "hanging", "maintenance"])
def test_the_artists_stay_when_plex_is_away_and_the_page_says_so(
    browser, plex_tv, plex, clock, trouble
):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    plex.maintenance = trouble == "maintenance"
    plex.outage = trouble if trouble != "maintenance" else None
    clock.advance(minutes=6)

    page = artists_page(browser)
    assert "can't reach the Plex server Sample Server" in page.one(".problem").get_text()
    assert artist_names(page) == ["Sample Band"]

    plex.maintenance, plex.outage = False, None
    clock.advance(minutes=2)
    assert artists_page(browser).all(".problem") == []


def test_the_page_does_not_wait_for_a_slow_plex(browser, tourtape, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    tourtape.timeout_seconds = 30
    tourtape.restart()
    plex.outage = "hanging"
    clock.advance(minutes=6)

    started = time.monotonic()
    page = browser.open("/artists")

    assert time.monotonic() - started < 3
    assert is_reading(page)
    assert artist_names(page) == ["Sample Band"]


def test_a_refused_sign_in_leads_back_to_the_plex_sign_in(browser, plex_tv, plex, clock):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    plex.token = "a-new-token"
    clock.advance(minutes=6)

    problem = artists_page(browser).one(".problem")
    assert "sign in to Plex again" in problem.get_text()
    assert browser.open(problem.a["href"]).form("Sign in to Plex")

    plex_tv.offer(plex)
    assert connect_plex(browser, plex_tv).all(".problem") == []
