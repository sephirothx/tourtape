"""The Tours page: every tour that Tourtape holds."""

from tests.steps import connect_plex, enter_key, let_time_pass, tour_page, track


def rows(page) -> list[str]:
    return [" ".join(row.get_text(" ").split()) for row in page.all(".tour-row")]


def test_the_tours_page_lists_the_latest_and_the_earlier_tours(
    browser, plex_tv, plex, setlistfm, clock
):
    band, other = plex.add_artist("Sample Band"), plex.add_artist("Other Band")
    setlistfm.add_show(band, "2025-12-30", ["One", "Two"], tour="Winter Tour")
    setlistfm.add_show(band, "2026-01-02", ["One", "Two"], tour="Winter Tour")
    setlistfm.add_show(other, "2026-02-01", ["One"], tour="Other Tour")
    connect_plex(browser, plex_tv)
    assert "No tours yet" in browser.open("/tours").text
    enter_key(browser)
    path = track(browser, band)
    track(browser, other)
    tour_page(browser, band)
    tour_page(browser, other)

    browser.submit(browser.open(path), "Stop tracking")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two", "Three"], tour="Summer Tour")
    track(browser, band)
    let_time_pass(browser, path, lambda page: "Summer Tour" in page.text)

    page = browser.open("/tours")
    assert rows(page) == [
        "SB Sample Band – Summer Tour (2026) 1 show, 3 songs On tour",
        "OB Other Band – Other Tour (2026) 1 show, 1 song Tour ended",
        "SB Sample Band – Winter Tour (2025) 2 shows, 2 songs Earlier tour",
    ]
    assert page.one(".sidebar [aria-current]").get_text(strip=True) == "Tours"
    assert [link["href"] for link in page.all(".tour-row a")] == [path, f"/artists/{other.mbid}"]
    assert page.all("a[href='https://www.setlist.fm/']")


def test_a_tour_stays_listed_when_its_artist_is_not_tracked_and_left_the_library(
    browser, plex_tv, plex, setlistfm, clock
):
    band = plex.add_artist("Sample Band")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    path = track(browser, band)
    browser.submit(tour_page(browser, band), "Stop tracking")
    plex.sections["1"].artists.clear()
    clock.advance(minutes=6)
    browser.open("/artists")
    browser.wait_for("/artists", lambda page: "no artists yet" in page.text)

    page = browser.open("/tours")

    assert rows(page) == ["SB Sample Band – Sample Tour (2026) 1 show, 1 song On tour"]
    assert page.all(".tour-row a") == []  # There is no page to open any more.
    assert browser.open(path).status == 404
