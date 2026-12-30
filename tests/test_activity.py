"""What Activity says besides the checks and the album requests, and showing one kind alone."""

import threading

import pytest

from tests.fakes.base import Response
from tests.fakes.setlistfm import song
from tests.steps import (
    activity,
    artists_page,
    built_page,
    check_now,
    choose_method,
    connect_lidarr,
    connect_plex,
    ended_check,
    enter_key,
    let_time_pass,
    rebuild,
    sign_in_with_password,
    sign_in_with_plex,
    track,
)

PASSWORD = "a made-up password"
BROKEN = Response(500, b"<p>Oops</p>", "text/html")


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def connected(browser, plex_tv, plex, setlistfm, band):
    """The band is on a tour with the songs One and Two, of which Two is missing."""
    plex.add_track(band, "One", album="Album")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    connect_plex(browser, plex_tv)
    enter_key(browser)


@pytest.fixture
def tracked(browser, connected, band):
    track(browser, band)
    built_page(browser, band)


def words(tag) -> str:
    return " ".join(tag.get_text(" ").split())


def entries(browser, show: str = "all") -> list[str]:
    """What is said about each, newest first."""
    return [words(row.select(".row-text > p")[-1]) for row in rows(browser, show)]


def rows(browser, show: str = "all"):
    return browser.open(f"/activity?show={show}").all(".entry")


def decide(browser, band, title: str, answer: str, **more: str):
    page = browser.open(f"/artists/{band.mbid}?fix=1")
    [link] = [a for a in page.all(".choose-track a") if words(a).endswith(title)]
    browser.post(link["href"], answer=answer, **more)
    built_page(browser, band)


# The work of Tourtape outside of a check


def test_the_first_tour_and_playlist_are_one_entry(browser, tracked):
    assert entries(browser) == [
        "Sample Band : New tour: Sample Tour, based on 1 show."
        " The tour playlist was created with 1 song.",
        "Sample Band : You started to track this artist.",
    ]
    assert activity(browser.open("/activity")) == []


def test_a_rebuild_is_told_only_if_it_changed_something(browser, tracked, plex, band):
    before = entries(browser)
    rebuild(browser, band)
    assert entries(browser) == before

    plex.add_track(band, "Two")
    rebuild(browser, band)

    assert entries(browser) == [
        "Sample Band : Now in your library: Two. The tour playlist was rebuilt with 2 songs.",
        *before,
    ]


def test_what_a_check_did_is_not_told_twice(browser, tracked, plex, band):
    before = entries(browser)
    plex.add_track(band, "Two")

    assert "rebuilt with 2 songs" in activity(check_now(browser))[0]

    assert entries(browser) == before


def failures(browser) -> list[str]:
    return [entry for entry in entries(browser) if entry.startswith("Failed")]


def test_a_failure_that_goes_on_is_counted(browser, tourtape, tracked, plex, band, clock):
    plex.outage = "down"
    browser.post(f"/artists/{band.mbid}/rebuild")
    browser.wait_for("/activity", lambda _: failures(browser))
    [failure] = failures(browser)
    assert "Failed The tour playlists could not be rebuilt." in failure
    assert "in a row" not in failure

    tourtape.restart()  # It goes on counting.
    browser.wait_for("/activity", lambda _: "2 times in a row" in failures(browser)[0])
    clock.advance(minutes=16)
    browser.wait_for("/activity", lambda _: "3 times in a row" in failures(browser)[0])
    [failure] = failures(browser)
    assert "last at 1 July 2026, 12:16" in failure

    plex.outage = None
    rebuild(browser, band)
    plex.outage = "down"
    browser.post(f"/artists/{band.mbid}/rebuild")
    browser.wait_for("/activity", lambda _: len(failures(browser)) == 2)
    assert "in a row" not in failures(browser)[0]


def test_a_failure_with_one_playlist_names_the_artist(browser, tracked, plex, band):
    plex.sections["1"].tracks[0].year = "not a year"
    browser.post(f"/artists/{band.mbid}/rebuild")
    browser.wait_for("/activity", lambda _: failures(browser))

    [failure] = failures(browser)
    assert "Failed Sample Band : The tour playlist could not be rebuilt." in failure


def test_a_first_reading_that_failed_is_told(browser, connected, setlistfm, band, clock):
    setlistfm.errors[band.mbid] = BROKEN
    track(browser, band)
    let_time_pass(browser, "/activity", lambda _: failures(browser))
    assert "Failed Sample Band : The tour could not be read." in failures(browser)[0]

    setlistfm.errors.clear()
    clock.advance(minutes=16)
    built_page(browser, band)

    assert len(failures(browser)) == 1
    assert "New tour: Sample Tour" in entries(browser)[0]


@pytest.fixture
def hold(monkeypatch):
    """Has a fake wait before it answers such requests, until `release`. Returns what is set once
    there is one."""
    released = threading.Event()

    def run(fake, matches):
        reached, handle = threading.Event(), fake.handle

        def wait(request):
            if matches(request) and not released.is_set():
                reached.set()
                released.wait(15)
            return handle(request)

        monkeypatch.setattr(fake, "handle", wait)
        return reached

    run.release = released.set
    yield run
    released.set()


def test_a_choice_during_a_rebuild_is_older_than_what_it_led_to(
    browser, connected, plex, band, hold
):
    plex.add_track(band, "Two")
    mine = plex.add_track(band, "Mine", album="My Album")
    track(browser, band)
    page = browser.open(f"{built_page(browser, band).path}?fix=1")
    links = {words(a).split()[-1]: a["href"] for a in page.all(".choose-track a")}
    reached = hold(plex, lambda r: r.method != "GET" and "/playlists/" in r.path)

    browser.post(links["One"], answer="track", track=mine.key)
    assert reached.wait(10)
    browser.post(links["Two"], answer="ignore")
    hold.release()
    built_page(browser, band)

    assert [entry.partition(" : ")[2] for entry in entries(browser)][:4] == [
        "The tour playlist was rebuilt with 1 song.",
        "The tour playlist was rebuilt with 2 songs.",
        "You ignored this song.",
        "You chose the track Mine from My Album.",
    ]


def test_a_rebuild_that_fails_after_the_artists_turn_in_a_check_is_told(
    browser, tracked, plex, setlistfm, band, hold
):
    other = plex.add_artist("Other Band")
    plex.add_track(other, "Uno")
    setlistfm.add_show(other, "2026-06-01", ["Uno"])
    browser.app.clock.advance(minutes=6)
    artists_page(browser)
    browser.wait_for("/artists", lambda page: "Other Band" in page.text)
    track(browser, other)
    built_page(browser, other)
    reached = hold(setlistfm, lambda r: other.mbid in r.path)
    browser.post("/activity/check")
    let_time_pass(browser, "/activity", lambda _: reached.is_set())

    plex.sections["1"].tracks[0].year = "not a year"
    browser.post(f"/artists/{band.mbid}/rebuild")
    hold.release()

    assert "Failed" not in activity(ended_check(browser))[0]
    browser.wait_for("/activity", lambda _: failures(browser))
    assert "Failed Sample Band : The tour playlist could not be rebuilt." in failures(browser)[0]


def test_a_failure_in_a_check_is_told_once(browser, tracked, plex):
    plex.outage = "down"

    assert "Failed" in activity(check_now(browser))[0]

    assert failures(browser) == []


def test_at_the_daily_limit_a_first_reading_is_told_without_an_artist(
    browser, connected, setlistfm, band
):
    setlistfm.requests_left = 0
    track(browser, band)
    let_time_pass(browser, "/activity", lambda _: failures(browser))

    [failure] = failures(browser)
    assert failure.startswith("Failed Some tours could not be read.")
    assert "daily limit" in failure


def test_an_outage_ends_when_nothing_is_left_to_try(browser, tracked, plex, band, clock):
    browser.submit(browser.open("/settings/schedule"), "Save", checks="off")  # Or one is due.
    plex.outage = "down"
    browser.post(f"/artists/{band.mbid}/rebuild")
    browser.wait_for("/activity", lambda _: failures(browser))
    browser.post(f"/artists/{band.mbid}/tracking", tracked="no")
    clock.advance(days=20)
    browser.post(f"/artists/{band.mbid}/tracking", tracked="yes")
    let_time_pass(browser, "/activity", lambda _: len(failures(browser)) == 2)

    assert "in a row" not in failures(browser)[0]


# What the user did


def test_tracking_is_told_once_each_time(browser, tracked, band):
    page = f"/artists/{band.mbid}/tracking"
    browser.post(page, tracked="yes")
    browser.post(page, tracked="no")
    browser.post(page, tracked="no")

    assert entries(browser, "changes") == [
        "Sample Band : You stopped tracking this artist.",
        "Sample Band : You started to track this artist.",
    ]


def test_choices_about_songs_are_told_once(browser, tracked, plex, band):
    chosen = plex.add_track(band, "Mine", album="My Album")
    for answer, more in (("track", {"track": chosen.key}), ("ignore", {}), ("reset", {})):
        decide(browser, band, "One", answer, **more)
        decide(browser, band, "One", answer, **more)

    assert entries(browser, "changes")[:-1] == [
        "Sample Band , One : You let Tourtape decide again.",
        "Sample Band , One : You ignored this song.",
        "Sample Band , One : You chose the track Mine from My Album.",
    ]


def test_a_song_leads_to_its_page_as_long_as_it_has_one(browser, tracked, setlistfm, band):
    decide(browser, band, "Two", "ignore")
    link = rows(browser, "changes")[0].select("a")[-1]
    page = browser.open(link["href"])
    assert "Two" in page.title
    assert "/activity" in [a["href"] for a in page.all("main a")]

    decide(browser, band, "Two", "reset")
    setlistfm.add_show(band, "2026-06-20", ["One"], tour="Next Tour")
    check_now(browser)

    row = rows(browser, "changes")[0]
    assert "Two" in words(row)
    assert [words(a) for a in row.select("a")] == ["Sample Band"]


@pytest.mark.parametrize(
    ("answer", "said"),
    [
        ("use", "You accepted the better match Two from Album."),
        ("keep", "You kept your track instead of Two from Album."),
    ],
)
def test_the_answer_to_a_better_match_is_told(browser, tracked, plex, band, answer, said):
    chosen = plex.add_track(band, "Mine")
    decide(browser, band, "Two", "track", track=chosen.key)
    better = plex.add_track(band, "Two", album="Album")
    rebuild(browser, band)
    form = browser.open("/better-matches").all(".better-match form")[0]

    browser.post(form["action"], answer=answer, track=better.key)

    assert entries(browser, "changes")[0] == f"Sample Band , Two : {said}"


def test_the_choice_of_an_original_artist_is_told(browser, plex_tv, plex, setlistfm, band):
    for album in ("First", "Second"):
        plex.add_track(plex.add_artist("The Original"), "Tune", album=album)
    setlistfm.add_show(band, "2026-06-01", [song("Tune", cover="The Original", by_name=True)])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    page = built_page(browser, band)
    for offered in (
        page.all(".original-artist button")[:1] + page.all(".original-artist button")[-1:]
    ):
        browser.submit(page, offered.get_text(" ", strip=True))

    assert entries(browser, "changes")[:2] == [
        "Sample Band : You said that none of the artists offered is the original artist"
        " The Original.",
        "Sample Band : You chose The Original from your library as the original artist"
        " The Original.",
    ]


# The page


def test_one_kind_can_be_shown_alone(browser, tracked):
    check_now(browser)
    page = browser.open("/activity")
    assert (len(page.all(".check")), len(page.all(".entry"))) == (1, 2)

    for button, checks, others in (
        ("Checks", 1, 0),
        ("Playlists", 0, 1),
        ("Your changes", 0, 1),
        ("Albums", 0, 0),
        ("All", 1, 2),
    ):
        page = browser.submit(page, button)
        assert (len(page.all(".check")), len(page.all(".entry"))) == (checks, others)
        assert [words(b) for b in page.all("#activity [aria-pressed=true]")] == [button]
        part = page.one("#activity")["hx-get"]
        assert browser.open(part).status == 204  # It asks for the same kind again.
    assert browser.open("/activity?show=nonsense").all("[aria-pressed=true]")[0].text == "All"
    assert "Nothing of this kind yet" in browser.open("/activity?show=albums").text


def test_the_newest_entries_of_each_kind_are_kept(browser, tracked, band):
    check_now(browser)
    for _ in range(101):
        browser.post(f"/artists/{band.mbid}/tracking", tracked="no")
        browser.post(f"/artists/{band.mbid}/tracking", tracked="yes")

    assert len(entries(browser, "changes")) == 200
    # The others are still there.
    assert "The tour playlist was created" in entries(browser, "playlists")[-1]
    assert len(browser.open("/activity").all(".check")) == 1


# Logs


def test_logs_say_which_setting_was_changed_but_not_to_what(browser, tracked, lidarr, clock):
    def said() -> list[str]:
        entries = [words(e) for e in browser.open("/logs").all(".log pre")]
        return [e for e in entries if e.startswith("The setting")]

    before = said()
    playlists = browser.open("/settings/playlists")
    browser.submit(playlists, "Save", covers="missing", **{"playlist-name": "Secret {Tour}"})
    browser.submit(browser.open("/settings/playlists"), "Save")  # Changes nothing.
    browser.submit(browser.open("/settings/schedule"), "Save", time="05:15")
    browser.submit(browser.open("/settings/schedule"), "Save", checks="off")
    browser.submit(browser.open("/settings/about"), "Save", look="on")
    connect_lidarr(browser, lidarr)
    clock.advance(seconds=1)  # Tourtape waits between requests to setlist.fm.
    enter_key(browser)  # The same one.
    choose_method(browser, "password", PASSWORD)

    new = said()[: -len(before)]
    assert [entry.split(",")[0].removeprefix("The setting ") for entry in reversed(new)] == [
        "Covers",
        "Playlist name",
        "Time of the scheduled checks",
        "Scheduled checks",
        "Look for new versions",
        "Lidarr address",
        "Lidarr API key",
        "Sign in with",
    ]
    for value in ("Secret", "05:15", lidarr.address, PASSWORD):
        assert value not in browser.open("/logs").text


def test_logs_say_that_a_sign_in_failed(browser, other_browser, tracked):
    choose_method(browser, "password", PASSWORD)
    sign_in_with_password(other_browser, "a wrong guess")
    other_browser.post("/sign-in", code="0000-0000")  # There is no code, so this is only noise.

    page = browser.open("/logs")
    failed = [words(e) for e in page.all(".log pre") if "sign-in" in words(e)]
    assert failed == ["A sign-in from 127.0.0.1 failed: That password is wrong."]
    assert "a wrong guess" not in page.text


def test_logs_say_once_that_another_plex_account_was_refused(
    browser, other_browser, tracked, plex_tv
):
    plex_tv.accounts["a-guests-token"] = {"id": 1000002, "title": "Sample Guest"}
    for _ in range(20):
        page = sign_in_with_plex(other_browser, plex_tv, "a-guests-token")
        assert page.status == 403
        assert other_browser.open(page.path).status == 403

    assert browser.open("/logs").text.count("A sign-in from") == 20
    # The limit for unfinished ones counts these too, so nobody can fill the log.
    page = other_browser.submit(other_browser.open("/sign-in"), "Sign in with Plex")
    assert page.status == 429
