"""The scheduled checks, Check now, and what Activity says about them."""

import sqlite3
from contextlib import closing
from datetime import UTC, date, datetime, timedelta

import pytest

from tests.fakes.base import Response
from tests.steps import (
    activity,
    albums,
    artists_page,
    built_page,
    check_now,
    connect_plex,
    ended_check,
    enter_key,
    is_checking,
    let_time_pass,
    rebuild,
    state,
    track,
)

BROKEN = Response(500, b"<p>Oops</p>", "text/html")


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def track_all(browser, plex_tv, setlistfm):
    """Connects everything, tracks these artists and waits until their playlists are made."""

    def run(*artists):
        connect_plex(browser, plex_tv)
        enter_key(browser)
        for artist in artists:
            track(browser, artist)
        for artist in artists:
            built_page(browser, artist)

    return run


@pytest.fixture
def tracked(track_all, plex, setlistfm, band):
    """A band on a tour with the songs One and Two, of which Two is missing."""
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    track_all(band)
    return plex.playlists[0]


@pytest.fixture
def four(track_all, plex, setlistfm):
    """Four tracked bands, each on a tour with the song One."""
    bands = [plex.add_artist(f"Band {letter}") for letter in "ABCD"]
    for band in bands:
        plex.add_track(band, "One")
        setlistfm.add_show(band, "2026-06-01", ["One"])
    track_all(*bands)
    return bands


def checks(browser, number):
    """Activity, once this many checks have ended."""
    page = let_time_pass(
        browser, "/activity", lambda p: len(p.all(".check")) >= number and not is_checking(p)
    )
    assert len(page.all(".check")) == number
    return page


def no_new_check(browser, band, number):
    """Has the background work go round twice, which would start a check that is due."""
    rebuild(browser, band)
    rebuild(browser, band)
    return checks(browser, number)


def choose(browser, **fields):
    """Fills in the Schedule tab, where checks are daily at 04:00 until then."""
    return browser.submit(browser.open("/settings/schedule"), "Save", **fields)


def next_check(browser):
    return browser.open("/activity").one("#next-check").get_text(" ", strip=True)


def on(day, time="04:00"):
    return datetime.fromisoformat(f"{day}T{time}").replace(tzinfo=UTC)


# What a check does


def test_check_now_reads_a_new_show_and_changes_the_playlist(
    browser, tracked, plex, setlistfm, band
):
    plex.add_track(band, "Two")
    setlistfm.add_show(band, "2026-06-30", ["Two", "One"])
    setlistfm.add_show(band, "2026-06-29", ["Two", "One"])

    [check] = activity(check_now(browser))

    assert plex.playlists == [tracked]
    assert tracked.songs == ["Two", "One"]
    assert "1 July 2026, 12:00" in check
    assert "Started by you" in check
    assert "Sample Band : 2 more shows, 3 in all. Now in your library: Two." in check
    assert "rebuilt with 2 songs" in check


def test_a_song_that_arrived_joins_without_reading_the_tour_again(
    browser, tracked, plex, setlistfm, band
):
    readings = setlistfm.whole_readings
    plex.add_track(band, "Two")

    [check] = activity(check_now(browser))

    assert tracked.songs == ["One", "Two"]
    assert "Now in your library: Two." in check
    assert setlistfm.whole_readings == readings


def test_after_a_check_a_playlist_does_not_need_the_list_of_artists_again(
    browser, tracked, plex, setlistfm
):
    other = plex.add_artist("Other Band")
    plex.add_track(other, "One")
    setlistfm.add_show(other, "2026-06-01", ["One"])
    check_now(browser)
    plex.fails_listings = True

    track(browser, other)

    assert built_page(browser, other).all(".problem") == []
    assert "Other Band – Sample Tour (2026)" in plex.playlist_names


def test_a_scheduled_check_chooses_every_track_again(
    browser, track_all, plex, setlistfm, band, clock
):
    """So a playlist that an earlier version of Tourtape made gets the choices of this one."""
    plex.add_track(band, "One", album="On Stage", subformats=("Live",))
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    track_all(band)
    [playlist] = plex.playlists
    assert playlist.songs == ["One"]
    plex.add_track(band, "One (2011 Remaster)", album="Studio")
    plex.add_track(band, "Two - 2011 Remaster", album="Studio")

    clock.advance(days=1)
    [check] = activity(checks(browser, 1))

    assert "Scheduled check" in check
    assert plex.playlists == [playlist]
    assert playlist.songs == ["One (2011 Remaster)", "Two - 2011 Remaster"]
    assert albums(built_page(browser, band)) == {"One": "Studio", "Two": "Studio"}


def test_a_solo_that_arrived_joins_in_the_same_check(browser, track_all, plex, setlistfm, band):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One", "Drum Solo", "Two"])
    track_all(band)
    plex.add_track(band, "Drum Solo")
    plex.add_track(band, "Two")

    page = check_now(browser)

    assert plex.playlists[0].songs == ["One", "Drum Solo", "Two"]
    [check] = activity(page)
    assert "1 artist checked" in check
    assert "Now in your library: Two." in check
    assert "The songs of the tour changed." in check


def test_when_nothing_changed_only_the_newest_shows_are_read(
    browser, tracked, plex, setlistfm, band
):
    asked = len(setlistfm.requests)
    plex.changes_left = {"POST": 0, "PUT": 0, "DELETE": 0}

    [check] = activity(check_now(browser))

    assert "Nothing changed for Sample Band" in check
    assert len(setlistfm.requests) == asked + 1


@pytest.mark.parametrize("change", ["song", "cover", "encore", "label", "day", "deleted", "older"])
def test_a_correction_among_the_newest_shows_is_noticed(
    browser, track_all, plex, setlistfm, band, change
):
    for title in ("One", "Two", "Three"):
        plex.add_track(band, title)
    for day in range(1, 6):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["One", "Two"])
    track_all(band)
    readings = setlistfm.whole_readings
    show = setlistfm.shows[1]
    [part] = show.sets
    match change:
        case "song":
            part["song"][1]["name"] = "Three"
        case "cover":
            part["song"][1]["cover"] = {"mbid": "", "name": "Other Band"}
        case "encore":
            show.sets = [{"song": part["song"][:1]}, {"encore": 1, "song": part["song"][1:]}]
        case "label":
            show.tour = "Another Tour"
        case "day":
            show.date = date(2026, 5, 20)
        case "deleted":
            setlistfm.shows.remove(show)
        case "older":
            setlistfm.add_show(band, "2026-05-01", ["Three"])

    [check] = activity(check_now(browser))

    assert setlistfm.whole_readings == readings + 1
    assert "Nothing changed" not in check
    assert ("The songs of the tour changed." in check) == (change in ("song", "cover", "encore"))
    assert ("The dates of the tour changed." in check) == (change == "day")


def test_a_new_link_to_setlistfm_is_no_change_to_show(browser, tracked, setlistfm, band, clock):
    setlistfm.shows[0].artist = "Renamed Band"  # It is a part of the address.
    clock.advance(days=7)  # So the whole tour is read again.

    assert "Nothing changed" in activity(check_now(browser))[0]
    assert "setlists/renamed-band" in browser.open(f"/artists/{band.mbid}").response.text


def test_the_check_says_what_it_did_before_a_restart(
    browser, tourtape, tracked, plex, setlistfm, band
):
    plex.add_track(band, "Two")
    setlistfm.add_show(band, "2026-06-20", ["One", "Two"])
    plex.outage = "hanging"
    browser.submit(browser.open("/activity"), "Check now")
    let_time_pass(browser, f"/artists/{band.mbid}", lambda page: "2 shows" in page.text)

    tourtape.stop()
    plex.outage = None
    tourtape.start()

    [check] = activity(ended_check(browser))
    assert "Sample Band : 1 more show, 2 in all. Now in your library: Two." in check
    assert check.count("rebuilt with 2 songs") == 1
    assert "1 artist checked" in check
    assert tracked.songs == ["One", "Two"]


def test_the_check_says_that_it_changed_a_playlist_just_before_a_restart(
    browser, tourtape, tracked, plex, band
):
    tourtape.timeout_seconds = 20
    tourtape.restart()
    plex.add_track(band, "Two")
    plex.hangs_after_changes = True
    browser.submit(browser.open("/activity"), "Check now")
    let_time_pass(browser, "/activity", lambda _: tracked.songs == ["One", "Two"])

    tourtape.stop()
    plex.hangs_after_changes = False
    tourtape.start()

    [check] = activity(ended_check(browser))
    assert "Now in your library: Two. The tour playlist was rebuilt with 2 songs." in check


def test_the_check_says_what_it_did_if_rebuild_now_is_pressed_meanwhile(
    browser, tracked, plex, band
):
    plex.add_track(band, "Two")
    asked = len(plex.requests)
    plex.gate.clear()
    browser.submit(browser.open("/activity"), "Check now")
    let_time_pass(browser, "/activity", lambda _: len(plex.requests) > asked)

    browser.post(f"/artists/{band.mbid}/rebuild")
    plex.gate.set()

    [check] = activity(ended_check(browser))
    assert "Now in your library: Two. The tour playlist was rebuilt with 2 songs." in check


def test_a_playlist_that_could_not_be_looked_at_was_not_changed(browser, tracked, plex, clock):
    plex.outage = "down"
    assert "Failed" in activity(check_now(browser))[0]

    plex.outage = None
    clock.advance(minutes=1)

    assert "Nothing changed" in activity(check_now(browser))[0]


def test_a_correction_to_an_older_show_is_found_within_a_week_while_the_tour_is_running(
    browser, track_all, plex, setlistfm, band, clock
):
    plex.add_track(band, "One")
    plex.add_track(band, "Two")
    for number in range(40):
        day = date(2026, 6, 30) - timedelta(days=number)
        setlistfm.add_show(band, day.isoformat(), ["One"])
    track_all(band)
    setlistfm.shows[-1].sets[0]["song"].append({"name": "Two"})

    clock.advance(days=5)
    assert "Nothing changed" in activity(check_now(browser))[0]

    clock.advance(days=2)
    assert "The songs of the tour changed." in activity(check_now(browser))[0]
    assert plex.playlists[0].songs == ["One", "Two"]


def test_a_tour_that_has_ended_is_not_read_again_each_week(
    browser, track_all, setlistfm, band, clock
):
    setlistfm.add_show(band, "2026-01-01", ["One"])
    track_all(band)
    readings = setlistfm.whole_readings

    clock.advance(days=8)
    check_now(browser)

    assert setlistfm.whole_readings == readings


def test_announced_shows_neither_hide_a_new_one_nor_count_as_a_change(
    browser, track_all, setlistfm, band
):
    for day in range(1, 31):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["One"])
    track_all(band)
    readings = setlistfm.whole_readings
    for day in range(1, 26):
        setlistfm.add_show(band, f"2026-08-{day:02}")

    assert "Nothing changed" in activity(check_now(browser))[0]
    assert setlistfm.whole_readings == readings

    setlistfm.add_show(band, "2026-07-01", ["One"])
    assert "1 more show, 31 in all." in activity(check_now(browser))[0]


def test_a_new_tour_gets_a_new_playlist_and_is_in_the_activity(
    browser, tracked, plex, setlistfm, band
):
    setlistfm.add_show(band, "2026-06-30", ["One"], tour="Next Tour")

    [check] = activity(check_now(browser))

    assert "New tour: Next Tour, based on 1 show." in check
    assert "created with 1 song." in check
    assert plex.playlist_names[1:] == ["Sample Band – Next Tour (2026)"]


# When it runs


def test_checks_run_once_a_day_at_the_chosen_time(browser, tracked, setlistfm, band, clock):
    choose(browser, time="20:15")
    assert "1 July 2026, 20:15 (UTC)" in browser.open("/activity").text

    clock.set(datetime(2026, 7, 1, 20, 14, tzinfo=UTC))
    no_new_check(browser, band, 0)
    clock.set(datetime(2026, 7, 1, 20, 15, tzinfo=UTC))
    page = checks(browser, 1)
    assert "Scheduled check" in activity(page)[0]
    assert "2 July 2026, 20:15 (UTC)" in page.text

    clock.set(datetime(2026, 7, 2, 20, 14, tzinfo=UTC))
    no_new_check(browser, band, 1)
    clock.set(datetime(2026, 7, 2, 20, 15, tzinfo=UTC))
    checks(browser, 2)


@pytest.mark.parametrize("missed_while", ["stopped", "asleep"])
def test_missed_checks_are_made_up_for_once(browser, tourtape, tracked, band, clock, missed_while):
    choose(browser, time="20:15")
    if missed_while == "stopped":
        tourtape.stop()
    clock.set(datetime(2026, 7, 5, 9, 30, tzinfo=UTC))
    if missed_while == "stopped":
        tourtape.start()

    page = checks(browser, 1)
    assert "5 July 2026, 09:30" in activity(page)[0]
    assert "5 July 2026, 20:15" in page.text

    tourtape.restart()
    no_new_check(browser, band, 1)


def test_the_first_start_does_not_make_up_for_anything(browser, tracked, band):
    no_new_check(browser, band, 0)


def test_a_time_that_has_passed_today_starts_tomorrow(browser, tracked, band, clock):
    choose(browser, time="11:00")
    assert "2 July 2026, 11:00" in no_new_check(browser, band, 0).text


@pytest.mark.parametrize("time", ["", "24:00", "7", "12:60", "noon"])
def test_only_a_time_of_day_is_accepted(browser, tracked, time):
    page = choose(browser, time=time)

    assert page.status == 422
    assert "Type a time" in page.one(".problem").text
    assert "2 July 2026, 04:00" in next_check(browser)


@pytest.mark.parametrize(
    "every",
    ["", "0", "-1", "100", "1.5", "two", "\u00b2", pytest.param("0" * 5000 + "1", id="many zeros")],
)
def test_only_a_sensible_number_is_accepted(browser, tracked, every):
    page = choose(browser, every=every, unit="weeks", time="05:00")

    assert page.status == 422
    assert "from 1 to 99" in page.one(".problem").text
    assert page.one("[name=every]")["value"] == every
    assert page.one("[name=unit] [selected]")["value"] == "weeks"
    assert "2 July 2026, 04:00" in next_check(browser)


@pytest.mark.parametrize("wrong", [{"unit": "years"}, {"weekday": "7"}, {"checks": "maybe"}])
def test_a_form_that_the_page_did_not_offer_changes_nothing(browser, tracked, wrong):
    fields = {"checks": "on", "every": "2", "unit": "weeks", "weekday": "0", "time": "05:00"}

    assert browser.post("/settings/schedule", **fields | wrong).status == 422
    assert "2 July 2026, 04:00" in next_check(browser)


def test_checks_can_run_every_few_days(browser, tourtape, tracked, band, clock):
    choose(browser, every="3", time="20:15")

    clock.set(on("2026-07-01", "20:15"))  # The count starts with the next such time.
    assert "4 July 2026, 20:15" in checks(browser, 1).text

    tourtape.restart()
    clock.set(on("2026-07-04", "20:14"))
    no_new_check(browser, band, 1)
    clock.set(on("2026-07-04", "20:15"))
    assert "7 July 2026, 20:15" in checks(browser, 2).text


@pytest.mark.parametrize(
    ("weekday", "time", "first", "then"),
    [
        ("0", "04:00", "6 July 2026", "20 July 2026"),
        ("2", "20:15", "1 July 2026", "15 July 2026"),  # Today is a Wednesday.
        ("2", "11:00", "8 July 2026", "22 July 2026"),  # Has passed today.
    ],
)
def test_checks_can_run_every_few_weeks(browser, tracked, band, clock, weekday, time, first, then):
    choose(browser, every="2", unit="weeks", weekday=weekday, time=time)
    assert f"{first}, {time}" in next_check(browser)

    due = on(datetime.strptime(first, "%d %B %Y").date(), time)
    clock.set(due - timedelta(minutes=1))
    no_new_check(browser, band, 0)
    clock.set(due)
    assert f"{then}, {time}" in checks(browser, 1).text


def test_neither_a_missed_check_nor_check_now_moves_the_others(browser, tracked, band, clock):
    choose(browser, every="2", unit="weeks", weekday="0")
    clock.set(on("2026-07-09", "09:30"))  # Three days late.
    assert "20 July 2026, 04:00" in checks(browser, 1).text

    clock.set(on("2026-07-15"))
    assert "20 July 2026, 04:00" in check_now(browser).text
    clock.set(on("2026-07-20", "03:59"))
    no_new_check(browser, band, 2)
    clock.set(on("2026-07-20"))
    assert "3 August 2026, 04:00" in checks(browser, 3).text


def test_only_a_change_starts_the_count_again(browser, tracked, clock):
    choose(browser, every="2", unit="weeks", weekday="0")
    clock.set(on("2026-07-07"))
    assert "20 July 2026, 04:00" in checks(browser, 1).text

    choose(browser)
    assert "20 July 2026, 04:00" in next_check(browser)
    choose(browser, time="05:00")
    assert "13 July 2026, 05:00" in next_check(browser)


def test_the_time_stays_the_same_when_the_clock_changes_between_checks(
    browser, tourtape, track_all, setlistfm, band, clock
):
    tourtape.time_zone = "Europe/Zurich"
    tourtape.stop()
    clock.set(on("2026-03-20", "12:00"))
    tourtape.start()
    setlistfm.add_show(band, "2026-03-01", ["One"])
    track_all(band)
    choose(browser, every="2", unit="weeks", weekday="0", time="00:30")

    clock.set(on("2026-03-22", "23:30"))  # Monday there. Summer time starts on the 29th.
    assert "6 April 2026, 00:30" in checks(browser, 1).text
    clock.set(on("2026-04-05", "22:29"))
    no_new_check(browser, band, 1)
    clock.set(on("2026-04-05", "22:30"))
    assert "20 April 2026, 00:30" in checks(browser, 2).text


def test_checks_can_be_turned_off(browser, tourtape, tracked, band, clock):
    choose(browser, every="2", time="20:15")
    page = choose(browser, checks="off", every="", time="")
    assert "Saved" in page.text
    assert "Next scheduled check" not in page.text
    tourtape.restart()

    clock.set(on("2026-07-20"))
    assert "Scheduled checks are off" in no_new_check(browser, band, 0).text
    assert "Started by you" in activity(check_now(browser))[0]

    # The rest is kept, and nothing is made up for.
    clock.set(on("2026-07-30", "12:00"))
    page = choose(browser, checks="on")
    assert page.one("[name=every]")["value"] == "2"
    assert "30 July 2026, 20:15" in page.text
    no_new_check(browser, band, 1)


def test_a_time_saved_by_an_earlier_version_still_counts(browser, tourtape, tracked, clock):
    """It only knew daily checks, and saved nothing but their time."""
    choose(browser, time="20:15")
    tourtape.stop()
    with closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as conn, conn:
        conn.execute("DELETE FROM settings WHERE key = 'check_rhythm'")
        saved = conn.execute("SELECT value FROM settings WHERE key = 'check_time'").fetchone()
    assert saved == ('"20:15"',)
    tourtape.start()

    assert "1 July 2026, 20:15" in next_check(browser)
    clock.set(on("2026-07-01", "20:15"))
    assert "2 July 2026, 20:15" in checks(browser, 1).text


@pytest.mark.parametrize(
    ("now", "first", "then"),
    [
        # In winter it is an hour ahead of UTC, in summer two.
        ("2026-01-10T12:00", "2026-01-11T01:30", "12 January 2026, 02:30"),
        ("2026-07-10T12:00", "2026-07-11T00:30", "12 July 2026, 02:30"),
        # The clock goes from 02:00 to 03:00, so there is no 02:30.
        ("2026-03-28T12:00", "2026-03-29T01:30", "30 March 2026, 02:30"),
        # 02:30 comes twice.
        ("2026-10-24T12:00", "2026-10-25T00:30", "26 October 2026, 02:30"),
    ],
)
def test_the_time_is_that_of_the_servers_time_zone(
    browser, tourtape, track_all, setlistfm, band, clock, now, first, then
):
    tourtape.time_zone = "Europe/Zurich"
    tourtape.stop()
    clock.set(datetime.fromisoformat(now).replace(tzinfo=UTC))
    tourtape.start()
    setlistfm.add_show(band, "2026-01-01", ["One"])
    track_all(band)
    choose(browser, time="02:30")

    due = datetime.fromisoformat(first).replace(tzinfo=UTC)
    clock.set(due - timedelta(minutes=1))
    no_new_check(browser, band, 0)
    clock.set(due)
    assert f"{then} (Europe/Zurich)" in checks(browser, 1).text
    clock.set(due + timedelta(hours=2))
    no_new_check(browser, band, 1)


def test_an_unknown_time_zone_means_utc(browser, tourtape, tracked):
    tourtape.time_zone = "Nowhere/At_All"
    tourtape.restart()

    assert "(UTC)" in browser.open("/activity").text
    assert "TZ isn't a known time zone" in browser.open("/logs").text


def test_two_checks_never_run_at_the_same_time(browser, tracked, setlistfm, band, clock):
    choose(browser, time="12:30")
    setlistfm.gate.clear()
    page = browser.submit(browser.open("/activity"), "Check now")
    assert is_checking(page)
    assert "Check now" not in page.text

    browser.post("/activity/check")
    clock.set(datetime(2026, 7, 1, 12, 45, tzinfo=UTC))
    assert len(browser.open("/activity").all(".check")) == 1

    setlistfm.gate.set()
    checks(browser, 1)
    no_new_check(browser, band, 1)


def test_without_tracked_artists_there_is_nothing_to_check(browser, tourtape, plex_tv, plex, clock):
    connect_plex(browser, plex_tv)
    page = browser.open("/activity")
    assert "Check now" not in page.text

    page = browser.post("/activity/check")

    assert not is_checking(page)
    assert page.all(".check") == []


def test_a_restart_goes_on_with_the_check(browser, tourtape, four, setlistfm):
    asked = len(setlistfm.requests)
    browser.submit(browser.open("/activity"), "Check now")
    let_time_pass(browser, "/activity", lambda _: len(setlistfm.requests) >= asked + 2)

    tourtape.restart()

    [check] = activity(ended_check(browser))
    assert "4 artists checked" in check
    assert len(setlistfm.requests) <= asked + 5  # At most the interrupted one twice.


def test_only_the_newest_checks_are_kept(browser, tracked, clock):
    for minute in range(1, 33):
        clock.set(datetime(2026, 7, 1, 12, minute, tzinfo=UTC))  # Waiting moves the clock too.
        check_now(browser)

    page = browser.open("/activity")
    assert len(page.all(".check")) == 30
    assert "1 July 2026, 12:32" in activity(page)[0]


# Trouble


@pytest.mark.parametrize("counted_by", ["setlistfm", "tourtape"])
def test_at_the_daily_limit_the_others_go_first_next_time(
    browser, tourtape, four, setlistfm, clock, counted_by
):
    if counted_by == "tourtape":
        clock.advance(seconds=1)  # A restart forgets how recent the last request was.
        tourtape.setlistfm_requests_a_day = len(setlistfm.requests) + 2
        tourtape.restart()
    else:
        setlistfm.requests_left = 2

    [check] = activity(check_now(browser))
    assert "daily limit" in check
    assert "2 artists were not checked and will go first next time." in check
    assert "Nothing changed for Band A , Band B" in check
    assert "Failed" not in check

    setlistfm.requests_left = None
    tourtape.setlistfm_requests_a_day = 2
    clock.set(datetime(2026, 7, 2, 1, tzinfo=UTC))
    tourtape.restart()
    newest, _ = activity(check_now(browser))
    assert "Nothing changed for Band C , Band D" in newest


def test_one_artists_failure_does_not_stop_the_others(browser, four, plex, setlistfm):
    first = four[0]
    setlistfm.errors[first.mbid] = BROKEN
    for band in four:
        setlistfm.add_show(band, "2026-06-20", ["One"])

    [check] = activity(check_now(browser))

    assert "Failed Band A : Tourtape can't reach setlist.fm. It answered with error 500." in check
    assert "Band B , Band C , Band D : 1 more show, 2 in all." in check
    assert "4 artists checked" in check


def test_one_artists_failure_does_not_hold_up_a_first_reading(
    browser, plex_tv, plex, setlistfm, band
):
    other = plex.add_artist("Other Band")
    setlistfm.add_show(other, "2026-06-01", ["One"])
    setlistfm.errors[band.mbid] = BROKEN
    connect_plex(browser, plex_tv)
    enter_key(browser)
    path = track(browser, band)
    let_time_pass(browser, path, lambda page: page.all(".problem"))

    track(browser, other)

    assert state(built_page(browser, other)) == "On tour"


def test_artists_that_always_fail_do_not_keep_the_others_from_being_checked(
    browser, four, plex, setlistfm, clock
):
    broken = [plex.add_artist(f"Broken {number}") for number in range(3)]
    clock.advance(minutes=6)
    artists_page(browser)
    browser.wait_for("/artists", lambda page: "Broken 2" in page.text)
    for band in broken:
        setlistfm.errors[band.mbid] = BROKEN
        track(browser, band)
    let_time_pass(browser, f"/artists/{broken[2].mbid}", lambda page: page.all(".problem"))
    choose(browser, time="20:00")

    for day in (1, 2, 3):
        clock.set(datetime(2026, 7, day, 20, tzinfo=UTC))
        newest = activity(checks(browser, day))[0]
        assert "Nothing changed for Band A , Band B , Band C , Band D" in newest
        assert "Failed Broken" in newest


@pytest.mark.parametrize("part", ["headers", "body"])
def test_an_answer_that_trickles_in_does_not_hold_up_everything(
    browser, tourtape, tracked, setlistfm, part
):
    tourtape.timeout_seconds = 0.3
    tourtape.restart()
    setlistfm.drips = part

    [check] = activity(check_now(browser))

    assert "Failed Sample Band : Tourtape can't reach setlist.fm." in check


def test_a_failure_with_one_playlist_does_not_stop_the_others(browser, four, plex):
    plex.sections["1"].tracks[0].year = "not a year"
    for band in four:
        plex.add_track(band, "Two")

    [check] = activity(check_now(browser))

    assert "Failed Band A : The tour playlist could not be rebuilt." in check
    assert "Nothing changed for Band B , Band C , Band D" in check


@pytest.mark.parametrize("trouble", ["down", "hanging", "error", "nonsense", "nothing", "empty"])
def test_an_outage_of_setlistfm_leaves_everything_as_it_was(
    browser, four, plex, setlistfm, trouble
):
    playlists = [(p.title, p.songs) for p in plex.playlists]
    match trouble:
        case "down" | "hanging":
            setlistfm.outage = trouble
        case "error":
            setlistfm.error = BROKEN
        case "nonsense":
            setlistfm.error = Response(200, b"<p>Oops</p>", "text/html")
        case "nothing":
            setlistfm.error = Response.json({"code": 404}, 404)
        case "empty":
            setlistfm.error = Response.json(
                {"type": "setlists", "itemsPerPage": 20, "page": 1, "total": 0, "setlist": []}
            )
    plex.playlists[0].items.reverse()

    [check] = activity(check_now(browser))

    assert "setlist.fm" in check
    assert "Failed Band A" in check
    if trouble in ("down", "hanging", "error"):
        assert "1 artist was not checked and will go first next time." in check
    assert [(p.title, p.songs) for p in plex.playlists] == playlists
    assert [chip.get_text() for chip in browser.open("/tours").all(".chip")] == ["On tour"] * 4


@pytest.mark.parametrize("trouble", ["down", "hanging", "maintenance", "sign_in"])
def test_an_outage_of_plex_leaves_every_playlist_as_it_was(
    browser, four, plex, setlistfm, clock, trouble
):
    for band in four:
        plex.add_track(band, "Two")
        setlistfm.add_show(band, "2026-06-20", ["One", "Two"])
    match trouble:
        case "maintenance":
            plex.maintenance = True
        case "sign_in":
            plex.token = "a-new-token"
        case _:
            plex.outage = trouble

    [check] = activity(check_now(browser))

    assert "Failed Band A , Band B , Band C , Band D : 1 more show, 2 in all." in check
    assert "The tour playlist could not be rebuilt." in check
    assert [playlist.songs for playlist in plex.playlists] == [["One"]] * 4

    plex.outage, plex.maintenance, plex.token = None, False, "made-up-server-token"
    clock.advance(minutes=16)
    for band in four:
        browser.wait_for(f"/artists/{band.mbid}", lambda page: not page.all(".problem"))
        built_page(browser, band)
    assert [playlist.songs for playlist in plex.playlists] == [["One", "Two"]] * 4


@pytest.mark.parametrize("keys", ["refused", "replaced"])
def test_a_refused_key_ends_the_check(browser, four, setlistfm, clock, keys):
    setlistfm.keys = {"replacement-key"}

    [check] = activity(check_now(browser))

    assert "refused this key. 4 artists were not checked" in check
    if keys == "replaced":
        clock.advance(seconds=5)
        enter_key(browser, "replacement-key")
        assert "4 artists checked" in activity(check_now(browser))[0]


def test_an_artist_untracked_during_the_check_is_left_out(browser, four, setlistfm):
    setlistfm.gate.clear()
    browser.submit(browser.open("/activity"), "Check now")
    for band in (four[0], four[3]):
        browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")
    setlistfm.gate.set()

    [check] = activity(ended_check(browser))

    assert "Band B , Band C" in check
    assert "Band D" not in check


def test_activity_and_logs_need_a_session(other_browser, tracked):
    for path in ("/activity", "/activity/part", "/settings/schedule", "/logs"):
        assert other_browser.open(path).path == "/sign-in"


def test_activity_leads_to_where_a_key_is_added(browser, tourtape, plex_tv, plex, setlistfm, clock):
    artist = plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)
    assert browser.open("/activity").all("#change-key") == []  # Nothing is tracked.
    track(browser, artist)

    page = check_now(browser)
    assert "Add your key" in page.text
    assert browser.open(page.one("#change-key")["href"]).all("[name=key]")

    enter_key(browser)
    assert let_time_pass(browser, "/activity", lambda page: not page.all("#change-key"))
    setlistfm.keys.clear()
    clock.advance(days=1)
    assert "Change your key" in check_now(browser).text
