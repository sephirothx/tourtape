from datetime import date, timedelta

import pytest

from tests.fakes.base import Response
from tests.fakes.setlistfm import song
from tests.steps import (
    choose_look,
    connect_plex,
    enter_key,
    let_time_pass,
    played,
    state,
    tour_page,
    track,
)


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def read_tour(browser, plex_tv, setlistfm, band):
    """Connects everything, tracks the band and returns its tour page."""

    def read():
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return tour_page(browser, band)

    return read


def shares(page) -> dict[str, str]:
    return {
        row.select_one(".song").get_text(strip=True): row.select_one(".share").get_text(strip=True)
        for row in page.all(".sheet li")
    }


def test_a_tracked_artist_gets_a_page_with_their_latest_tour(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-05-30", ["Opener", "Middle", "Closer"], ["Goodbye"])
    setlistfm.add_show(band, "2026-06-01", ["Opener", "Rarity", "Middle", "Closer"], ["Goodbye"])
    setlistfm.add_show(band, "2026-06-03", ["Opener", "Middle", "Closer"], ["Goodbye"])

    page = read_tour()

    assert page.title == "Sample Band"
    assert "Sample Tour" in page.text
    assert page.one(".tour-dates").get_text() == "30 May to 3 Jun 2026"
    assert "Based on 3 shows" in page.text
    assert played(page, "main") == ["Opener", "Middle", "Closer"]
    assert played(page, "encore") == ["Goodbye"]
    assert played(page, "other") == ["Rarity"]
    assert shares(page)["Opener"] == "100%"
    assert shares(page)["Rarity"] == "33%"
    assert page.all("a[href='https://www.setlist.fm/setlists/sample-band-00000017.html']")


@pytest.mark.parametrize(
    ("days", "expected"),
    [
        (["2026-06-01"], "1 Jun 2026"),
        (["2026-06-01", "2026-06-12"], "1 Jun to 12 Jun 2026"),
        (["2025-12-30", "2026-01-04"], "30 Dec 2025 to 4 Jan 2026"),
    ],
)
def test_the_header_has_the_artist_the_tour_and_the_dates_with_the_state(
    read_tour, setlistfm, band, days, expected
):
    for day in days:
        setlistfm.add_show(band, day, ["First Song"])

    header = read_tour().one(".tour-header")

    assert header.h1.get_text() == "Sample Band"
    assert header.select_one(".tour-name").get_text() == "Sample Tour"
    when = header.select_one(".tour-when")
    assert when.select_one(".tour-dates").get_text() == expected
    assert when.select_one(".chip")
    assert "Based on" not in header.get_text()


# Which shows count


def test_a_tour_of_many_pages_is_read_as_a_whole(read_tour, setlistfm, band):
    start = date(2026, 4, 1)
    for number in range(45):
        songs = ["Always"] + (["Early"] if number < 9 else [])
        setlistfm.add_show(band, (start + timedelta(days=number)).isoformat(), songs)

    page = read_tour()

    assert "Based on 45 shows" in page.text
    assert page.one(".tour-dates").get_text() == "1 Apr to 15 May 2026"
    assert shares(page) == {"Always": "100%", "Early": "20%"}


def test_a_tour_that_the_search_does_not_find_is_still_read_as_a_whole(read_tour, setlistfm, band):
    setlistfm.search_misses = {"Sample Tour"}
    for number in range(45):
        day = date(2026, 6, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["First Song"])
    setlistfm.add_show(band, "2026-01-01", ["Old Song"], tour="Older Tour")

    page = read_tour()

    assert "Based on 45 shows" in page.text
    assert shares(page) == {"First Song": "100%"}


@pytest.mark.parametrize("search", ["misses", "lags"])
def test_looking_for_a_tour_in_the_whole_list_has_an_end(read_tour, setlistfm, band, search):
    for number in range(30):
        day = date(2026, 6, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["First Song"])
    setlistfm.add_show(band, "2026-05-01")
    for number in range(600):
        day = date(2026, 4, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["Old Song"], tour=None)
    setlistfm.search_misses = {"Sample Tour"} if search == "misses" else set()
    setlistfm.search_lags = search == "lags"

    page = read_tour()

    # What the search misses is in the list, as far as it was read.
    assert f"Based on {30 if search == 'misses' else 20} shows" in page.text
    assert len(setlistfm.requests) <= (10 if search == "misses" else 3)


def test_the_artists_own_list_counts_if_the_search_is_behind(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-30", ["First Song"])
    setlistfm.search_is_old = True

    page = read_tour()

    assert state(page) == "On tour"
    assert shares(page) == {"First Song": "100%"}


def test_shows_with_a_similar_label_or_none_are_left_out(read_tour, setlistfm, band, plex):
    setlistfm.add_show(band, "2026-06-05", ["Festival Song"], tour=None)
    setlistfm.add_show(band, "2026-06-01", ["Right Song"], tour="Sample Tour")
    setlistfm.add_show(band, "2026-05-01", ["Wrong Song"], tour="Sample Tour 2026")
    setlistfm.add_show(band, "2026-04-01", ["Wrong Case"], tour="sample tour")
    setlistfm.add_show(band, "2025-06-01", ["Old Song"], tour="Older Sample")

    page = read_tour()

    assert shares(page) == {"Right Song": "100%"}


def test_shows_of_another_artist_are_left_out(read_tour, setlistfm, band, plex):
    side_project = plex.add_artist("Side Project")
    setlistfm.add_show(side_project, "2026-06-02", ["Wrong Song"], listed_for=band)
    setlistfm.add_show(band, "2026-06-01", ["Right Song"])

    page = read_tour()

    assert shares(page) == {"Right Song": "100%"}


def test_the_setlists_themselves_are_not_kept(read_tour, tourtape, setlistfm, band):
    show = setlistfm.add_show(band, "2026-06-01", ["First Song"])
    read_tour()

    kept = tourtape.stored()

    assert b"First Song" in kept
    assert b"Sample Hall" not in kept
    assert show.id.encode() not in kept


def test_future_shows_and_shows_without_songs_are_ignored(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-09-01", ["Planned"], tour="Next Tour")
    setlistfm.add_show(band, "2026-07-02", [], tour="Sample Tour")
    setlistfm.add_show(band, "2026-06-30", [], tour="Newer Tour")
    setlistfm.add_show(band, "2026-06-29", [song("Intro", tape=True)], tour="Newer Tour")
    setlistfm.add_show(band, "2026-06-28", [], tour="Sample Tour")
    setlistfm.add_show(band, "2026-06-01", ["First Song"], tour="Sample Tour")

    page = read_tour()

    assert "Based on 1 show " in page.text
    assert "Sample Tour 1 Jun 2026" in page.text
    assert played(page, "main") == ["First Song"]


@pytest.mark.parametrize(("others", "found"), [(99, True), (100, False)])
def test_a_tour_label_is_looked_for_in_the_100_newest_shows(
    read_tour, setlistfm, band, others, found
):
    setlistfm.add_show(band, "2027-01-01", tour=None)  # A future show takes no place.
    for number in range(others):
        day = date(2026, 6, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["Some Song"], tour=None)
    setlistfm.add_show(band, "2020-01-01", ["First Song"])

    page = read_tour()

    assert state(page) == ("Tour ended" if found else "No tour found")


# The typical set


def test_the_typical_set_is_as_long_as_a_usual_show(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["A", "B"])
    setlistfm.add_show(band, "2026-06-02", ["A", "B", "C"])
    setlistfm.add_show(band, "2026-06-03", ["A", "B", "C", "D", "E", "F"])

    page = read_tour()

    assert played(page, "main") == ["A", "B", "C"]
    assert sorted(played(page, "other")) == ["D", "E", "F"]


def test_between_two_lengths_the_longer_one_counts(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["A", "B"])
    setlistfm.add_show(band, "2026-06-02", ["A", "B", "C"])

    page = read_tour()

    assert played(page, "main") == ["A", "B", "C"]


def test_a_tie_goes_to_the_song_played_more_recently(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Always", "Earliest"])
    setlistfm.add_show(band, "2026-06-02", ["Always", "Middle"])
    setlistfm.add_show(band, "2026-06-03", ["Always", "Latest"])

    page = read_tour()

    assert played(page, "main") == ["Always", "Latest"]
    assert played(page, "other") == ["Middle", "Earliest"]


def test_other_songs_come_most_played_first(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Always", "Twice"])
    setlistfm.add_show(band, "2026-06-02", ["Always", "Twice"])
    setlistfm.add_show(band, "2026-06-03", ["Always"])
    setlistfm.add_show(band, "2026-06-04", ["Always"])
    setlistfm.add_show(band, "2026-06-05", ["Always", "Once"])
    setlistfm.add_show(band, "2026-06-06", ["Always"])
    setlistfm.add_show(band, "2026-06-07", ["Always"])

    page = read_tour()

    assert played(page, "other") == ["Twice", "Once"]


def test_the_order_is_the_usual_place_relative_to_the_length_of_the_show(
    read_tour, setlistfm, band
):
    # "Closer" was third, but at the end of a short show. "C" was third in the long ones.
    setlistfm.add_show(band, "2026-06-01", ["A", "B", "C", "D", "E", "F"])
    setlistfm.add_show(band, "2026-06-02", ["A", "B", "C", "D", "E", "G"])
    setlistfm.add_show(band, "2026-06-03", ["A", "B", "Closer"])

    page = read_tour()

    assert played(page, "main") == ["A", "B", "C", "D", "E", "Closer"]


def test_a_song_mostly_played_in_encores_is_an_encore(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Mostly", "A", "Half"], ["Last"])
    setlistfm.add_show(band, "2026-06-02", ["A", "Half"], ["Mostly", "Last"])
    setlistfm.add_show(band, "2026-06-03", ["A"], ["Mostly", "Half", "Last"])
    setlistfm.add_show(band, "2026-06-04", ["A"], ["Mostly", "Half", "Last"])

    page = read_tour()

    assert played(page, "main") == ["A", "Half"]
    assert played(page, "encore") == ["Mostly", "Last"]


def test_other_songs_mostly_played_in_encores_say_so(browser, read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["A"], ["Last"])
    setlistfm.add_show(band, "2026-06-02", ["A"], ["Last"])
    setlistfm.add_show(band, "2026-06-03", ["A", "Rare"])
    setlistfm.add_show(band, "2026-06-04", ["A"], ["Rare Encore"])

    page = read_tour()

    assert played(page, "other") == ["Rare Encore", "Rare"]
    for view, in_encore in (
        ("Setlist sheet", ["Rare Encore"]),  # Last is under a heading that says it.
        ("Song table", ["Last", "Rare Encore"]),
    ):
        page = choose_look(browser, page.path, view)
        rows = page.all(".sheet li, .song-table tbody tr")
        assert [
            row.select_one(".song").get_text(strip=True)
            for row in rows
            if "Encore" in [text.strip() for text in row.find_all(string=True)]
        ] == in_encore


def test_recorded_music_and_unnamed_songs_are_left_out(read_tour, setlistfm, band):
    setlistfm.add_show(
        band,
        "2026-06-01",
        [song("Recorded Intro", tape=True), "First Song", song("")],
        ["Last Song", song("Recorded Outro", tape=True, cover="Old Band")],
    )

    page = read_tour()

    assert shares(page) == {"First Song": "100%", "Last Song": "100%"}


def test_a_song_played_twice_in_a_show_counts_once(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Theme", "A", "B", "Theme"])
    setlistfm.add_show(band, "2026-06-02", ["Theme", "A", "B", "Theme"])
    setlistfm.add_show(band, "2026-06-03", ["Theme", "A", "B", "Rarity"])

    page = read_tour()

    assert played(page, "main") == ["Theme", "A", "B"]
    assert shares(page) == {"Theme": "100%", "A": "100%", "B": "100%", "Rarity": "33%"}


def test_a_cover_names_the_original_artist(read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Own Song", song("Borrowed", cover="Old Band")])

    page = read_tour()

    own, borrowed = page.all(".sheet li")
    assert "cover" not in own.get_text()
    assert "Old Band cover" in borrowed.get_text()


def test_text_from_setlistfm_cannot_change_the_page(read_tour, setlistfm, band):
    setlistfm.add_show(
        band, "2026-06-01", ["<script>alert(1)</script>"], tour="<img src=x> & Friends"
    )

    page = read_tour()

    assert played(page, "main") == ["<script>alert(1)</script>"]
    assert page.all(".sheet script, .sheet img") == []


# The state


@pytest.mark.parametrize(
    ("last_show", "expected"), [("2026-05-02", "On tour"), ("2026-05-01", "Tour ended")]
)
def test_a_tour_has_ended_when_the_last_show_is_more_than_60_days_ago(
    read_tour, setlistfm, band, last_show, expected
):
    setlistfm.add_show(band, last_show, ["First Song"])  # Today is 1 July.

    page = read_tour()

    assert state(page) == expected
    assert played(page, "main") == ["First Song"]


@pytest.mark.parametrize("shows", [0, 3])
def test_an_artist_without_a_named_tour_gets_a_clear_message(
    browser, read_tour, setlistfm, band, shows
):
    for number in range(shows):
        setlistfm.add_show(band, f"2026-06-0{number + 1}", ["First Song"], tour=None)

    page = read_tour()

    assert state(page) == "No tour found"
    assert "Nothing is broken" in page.text
    assert page.all(".sheet, .problem") == []
    assert "No tour found" in browser.open("/artists").one(".card").get_text()


# Tracking


def test_the_artists_page_shows_who_is_tracked(browser, plex_tv, plex, setlistfm, band):
    plex.add_artist("Other Band")
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    page = connect_plex(browser, plex_tv)
    enter_key(browser)
    assert "0 tracked of 2" in page.text

    track(browser, band)
    page = browser.open("/artists")
    other, sample = page.all(".card")
    assert "1 tracked of 2" in page.text
    assert "Waiting for the first check" in sample.get_text()
    assert sample.select_one("[role=switch]")["aria-checked"] == "true"
    assert other.select_one("[role=switch]")["aria-checked"] == "false"

    tour_page(browser, band)
    sample = browser.open("/artists").all(".card")[1]
    assert "On tour" in sample.get_text()
    assert "Sample Tour" in sample.get_text()
    assert sample.select_one("h2 a")["href"] == f"/artists/{band.mbid}"


def test_the_switch_updates_the_artists_page_in_place(browser, tourtape, plex_tv, band):
    switch = connect_plex(browser, plex_tv).form("Track Sample Band")

    answer = browser.http.post(
        tourtape.url + switch["hx-post"],
        data={"tracked": "yes"},
        headers={"Origin": tourtape.url, "HX-Request": "true", "HX-Target": "artists"},
    )

    assert answer.status_code == 200
    assert answer.text.startswith('<div id="artists"')
    assert "1 tracked of 1" in answer.text


def test_untracking_keeps_what_is_known(browser, read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    page = browser.submit(read_tour(), "Tracking")

    assert state(page) == "Not tracked"
    assert played(page, "main") == ["First Song"]
    assert "0 tracked of 1" in browser.open("/artists").text

    setlistfm.add_show(band, "2026-06-02", ["First Song"])
    browser.submit(page, "Track Sample Band")
    let_time_pass(browser, page.path, lambda page: "Based on 2 shows" in page.text)


def test_a_newer_tour_takes_the_place_of_the_known_one(browser, read_tour, setlistfm, band):
    setlistfm.add_show(band, "2026-05-01", ["Old Song"], tour="Spring Tour")
    page = browser.submit(read_tour(), "Tracking")
    setlistfm.add_show(band, "2026-06-01", ["New Song"], tour="Summer Tour")

    browser.submit(page, "Track Sample Band")

    page = let_time_pass(browser, page.path, lambda page: "Summer Tour" in page.text)
    assert "Spring Tour" not in page.text
    assert shares(page) == {"New Song": "100%"}


def test_a_known_tour_stays_the_latest_after_many_shows_without_a_label(
    browser, read_tour, setlistfm, band
):
    setlistfm.add_show(band, "2020-01-01", ["First Song"])
    page = browser.submit(read_tour(), "Tracking")
    for number in range(120):
        day = date(2026, 6, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["Some Song"], tour=None)
    setlistfm.add_show(band, "2020-01-02", ["First Song"])

    browser.submit(page, "Track Sample Band")

    page = let_time_pass(browser, page.path, lambda page: "Based on 2 shows" in page.text)
    assert state(page) == "Tour ended"


def test_an_artist_untracked_during_the_reading_stays_untracked(
    browser, plex_tv, plex, setlistfm, band
):
    other = plex.add_artist("Other Band")
    for artist in (band, other):
        setlistfm.add_show(artist, "2026-06-01", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    asked = len(setlistfm.requests)
    setlistfm.gate.clear()
    path = track(browser, band)
    page = let_time_pass(browser, path, lambda _: len(setlistfm.requests) > asked)

    browser.submit(page, "Tracking")
    track(browser, other)
    setlistfm.gate.set()
    tour_page(browser, other)  # Read after the first one, which is therefore finished.

    page = browser.open(path)
    assert state(page) == "Not tracked"
    assert page.all(".sheet") == []


def test_tracking_returns_at_once_and_the_open_page_follows(
    browser, tourtape, plex_tv, setlistfm, band
):
    tourtape.timeout_seconds = 30
    tourtape.restart()
    connect_plex(browser, plex_tv)
    enter_key(browser)
    setlistfm.outage = "hanging"

    browser.http.timeout = 3
    path = track(browser, band)
    page = browser.open(path)
    assert state(page) == "Waiting for the first check"
    assert browser.open(page.one("#tour")["hx-get"]).status == 204  # Nothing new.


def test_a_restart_in_the_middle_of_reading_loses_nothing(
    browser, tourtape, plex_tv, setlistfm, band
):
    for day in range(1, 31):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    path = track(browser, band)
    let_time_pass(browser, path, lambda _: len(setlistfm.requests) >= 3)

    tourtape.restart()

    page = tour_page(browser, band)
    assert "Based on 30 shows" in page.text


def test_only_library_artists_can_be_tracked(browser, tourtape, plex_tv, band):
    connect_plex(browser, plex_tv)
    unknown = "/artists/99999999-9999-4999-8999-999999999999"

    answer = browser.http.post(
        f"{tourtape.url}{unknown}/tracking",
        data={"tracked": "yes"},
        headers={"Origin": tourtape.url},
    )

    assert answer.status_code == 404
    assert browser.open(unknown).status == 404


def test_the_tour_survives_another_reading_of_the_library(
    browser, read_tour, setlistfm, band, clock
):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    path = read_tour().path
    clock.advance(minutes=6)
    browser.open("/artists")
    browser.wait_for("/artists", lambda page: "every 1s" not in page.one("#artists")["hx-trigger"])

    assert played(browser.open(path), "main") == ["First Song"]


# Trouble


def test_without_a_key_the_pages_ask_for_one(browser, plex_tv, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    assert "needs a setlist.fm key" in connect_plex(browser, plex_tv).one(".notice").get_text()
    path = track(browser, band)
    page = browser.wait_for(path, lambda page: page.all(".problem"))
    assert page.one(".problem a")["href"] == "/settings/connections#setting-setlistfm-key"

    enter_key(browser)

    assert played(tour_page(browser, band), "main") == ["First Song"]
    assert browser.open("/artists").all(".problem, .notice") == []


def test_a_refused_key_is_reported_and_a_new_one_goes_on(browser, plex_tv, setlistfm, band, clock):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    setlistfm.keys = {"replacement-key"}
    path = track(browser, band)

    page = let_time_pass(browser, path, lambda page: page.all(".problem"))
    assert "refused this key" in page.one(".problem").get_text()
    assert "refused this key" in browser.open("/artists").one(".problem").get_text()

    clock.advance(seconds=5)
    enter_key(browser, "replacement-key")
    assert played(tour_page(browser, band), "main") == ["First Song"]


@pytest.mark.parametrize("trouble", ["down", "hanging", "error", "nonsense", "odd"])
def test_a_known_tour_stays_as_it_is_while_setlistfm_is_away(
    browser, read_tour, setlistfm, band, clock, trouble
):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    page = browser.submit(read_tour(), "Tracking")
    setlistfm.add_show(band, "2026-06-02", ["Second Song"])
    match trouble:
        case "down" | "hanging":
            setlistfm.outage = trouble
        case "error":
            setlistfm.error = Response(503, b"<p>Oops</p>", "text/html")
        case "nonsense":
            setlistfm.error = Response(200, b"<p>Oops</p>", "text/html")
        case "odd":
            setlistfm.error = Response.json({"type": "setlists", "setlist": [{}], "total": 1})

    browser.submit(page, "Track Sample Band")
    page = let_time_pass(browser, page.path, lambda page: page.all(".problem"))
    assert "setlist.fm" in page.one(".problem").get_text()
    assert "Sample Tour" in page.text
    assert played(page, "main") == ["First Song"]

    # It asks again later, not again and again.
    asked = len(setlistfm.requests)
    clock.advance(minutes=10)
    assert browser.open(page.path).all(".problem")
    assert len(setlistfm.requests) == asked

    setlistfm.outage = setlistfm.error = None
    clock.advance(minutes=10)
    let_time_pass(browser, page.path, lambda page: "Based on 2 shows" in page.text)


def test_one_artist_with_an_odd_answer_does_not_hold_up_the_others(
    browser, plex_tv, plex, setlistfm, band
):
    other = plex.add_artist("Other Band")
    setlistfm.add_show(band, "2026-06-01", [{"title": "Not what was promised"}, 3])
    setlistfm.add_show(other, "2026-06-01", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    track(browser, other)

    assert played(tour_page(browser, other), "main") == ["First Song"]
    page = browser.open(f"/artists/{band.mbid}")
    assert "doesn't understand" in page.one(".problem").get_text()


def test_being_too_fast_once_only_takes_a_moment_longer(browser, plex_tv, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["First Song"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    setlistfm.refuses_next = 1
    track(browser, band)

    assert played(tour_page(browser, band), "main") == ["First Song"]


@pytest.mark.parametrize("counted_by", ["setlistfm", "tourtape"])
def test_at_the_daily_limit_reading_goes_on_after_midnight_utc(
    browser, tourtape, plex_tv, setlistfm, band, clock, counted_by
):
    for day in range(1, 31):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["First Song"])
    if counted_by == "tourtape":
        tourtape.setlistfm_requests_a_day = 2
        tourtape.restart()
    connect_plex(browser, plex_tv)
    enter_key(browser)
    if counted_by == "setlistfm":
        setlistfm.requests_left = 1
    path = track(browser, band)

    page = let_time_pass(browser, path, lambda page: page.all(".problem"))
    assert "daily limit" in page.one(".problem").get_text()
    assert page.all(".sheet") == []  # Half a tour is never shown.
    asked = len(setlistfm.requests)
    clock.advance(hours=11)
    browser.open(path)
    assert len(setlistfm.requests) == asked

    setlistfm.requests_left = None
    if counted_by == "tourtape":
        tourtape.setlistfm_requests_a_day = 1440
        tourtape.restart()
    clock.advance(hours=2)
    assert "Based on 30 shows" in tour_page(browser, band).text
