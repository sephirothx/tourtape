"""The Missing page: every missing song of the tracked artists' latest tours."""

from threading import Event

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

    browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")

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

    browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")

    page = browser.open("/missing")
    assert missing_songs(page) == ["Two"]
    assert count(page) == "1"


def test_only_the_latest_tour_counts(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-05-01", ["Old", "Both"], tour="Winter Tour")
    page = track_all(band)
    assert missing_songs(page) == ["Old", "Both"]

    setlistfm.add_show(band, "2026-06-01", ["New", "Both"], tour="Summer Tour")
    page = browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")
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


def test_all_songs_can_be_ignored_together(browser, track_all, setlistfm, band, other):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    setlistfm.add_show(other, "2026-06-01", ["One"])
    page = track_all(band, other)
    before = entries(page)
    # The other artist has only one song, which has its own button.
    assert [button["id"] for button in page.all("button[id^=ignore-all]")] == [
        "ignore-all",
        f"ignore-all-{band.mbid}",
    ]

    page = browser.submit(page, "Ignore All songs for Sample Band")

    assert [entry[1] for entry in entries(page)] == ["Other Band"]
    assert "2 songs are ignored" in text(page.one(".undo"))
    page = browser.submit(page, "Undo")
    assert entries(page) == before

    page = browser.submit(page, "Ignore All songs of all artists")

    assert entries(page) == []
    assert "3 songs are ignored" in text(page.one(".undo"))
    assert entries(browser.submit(page, "Undo")) == before


def test_the_list_can_change_without_loading_the_page_again(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    page = track_all(band)

    ignore = page.form("Ignore One")
    after = browser.submit(page, "Ignore One")
    undo = after.form("Undo")

    for form in (ignore, undo):
        assert form["hx-post"] == form["action"]
        parts = [form["hx-select"], form["hx-target"], form["hx-select-oob"].partition(":")[0]]
        # Both pages have what is replaced, also when there is no message.
        assert [len(p.all(part)) for p in (page, after) for part in parts] == [1] * 6
    assert page.one("#undo").get_text(strip=True) == ""
    # The list must not replace itself while a song is being ignored, or the next one gets lost.
    assert page.one("#missing")["hx-sync"] == "this:drop"
    assert after.one("#undo a.close")["href"] == "/missing"


def test_pressing_ignore_twice_still_offers_undo(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    page = track_all(band)

    browser.submit(page, "Ignore One")
    page = browser.submit(page, "Ignore One")

    assert "One is ignored" in text(page.one("#undo"))


def test_ignoring_nothing_leads_back_to_the_list(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    track_all(band)

    page = browser.post("/missing/ignore")

    assert (page.status, page.path, missing_songs(page)) == (200, "/missing", ["One"])


def test_ignoring_needs_a_session_from_a_script_too(browser, track_all, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    page = track_all(band)
    form = page.form("Ignore One")
    songs = form.select_one("[name=songs]")["value"]

    browser.http.cookies.clear()
    answer = browser.http.post(
        f"{browser.app.url}/missing/ignore",
        data={"songs": songs},
        headers={"Origin": browser.app.url, "HX-Request": "true"},
    )

    assert "/sign-in" in answer.headers["HX-Redirect"]


def test_ignoring_and_undo_need_no_rebuild(browser, track_all, plex, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    before = entries(track_all(band))
    plex.requests.clear()

    page = ignore_of(browser, band, "One")
    assert page.all(".spinner") == []  # Nothing about this list is still to come.
    page = browser.submit(page, "Undo")

    assert page.all(".spinner") == []
    assert entries(page) == before
    assert count(page) == "2"
    assert plex.requests == []


def test_undo_lists_no_song_that_is_left_out(browser, track_all, setlistfm, band):
    for day, second in enumerate(["Two", "Two", "Two", "Rare"], start=1):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["One", second])
    track_all(band)
    undo = ignore_of(browser, band, "Rare").form("Undo")
    fields = {field["name"]: field["value"] for field in undo.select("input")}
    browser.submit(browser.open("/settings/playlists"), "Save", **{"other-songs": "leave_out"})
    built_page(browser, band)

    browser.post("/missing/ignore", **fields, answer="undo")  # On a page that was still open.

    assert missing_songs(browser.open("/missing")) == ["One", "Two"]


@pytest.mark.parametrize(("new", "left"), [("leave_out", []), ("include", ["Rare"])])
def test_undo_during_a_rebuild_fits_the_new_setting(
    browser, track_all, plex, setlistfm, band, new, left
):
    for day, second in enumerate(["Two", "Two", "Two", "Rare"], start=1):
        setlistfm.add_show(band, f"2026-06-{day:02}", ["One", second])
    track_all(band)
    undo = ignore_of(browser, band, "Rare").form("Undo")
    fields = {field["name"]: field["value"] for field in undo.select("input")}
    if new == "include":
        browser.submit(browser.open("/settings/playlists"), "Save", **{"other-songs": "leave_out"})
        built_page(browser, band)
    handle = plex.handle

    def undo_meanwhile(request):
        if request.query.get("type") == "10":
            plex.handle = handle
            browser.post("/missing/ignore", **fields, answer="undo")
        return handle(request)

    plex.handle = undo_meanwhile
    browser.submit(browser.open("/settings/playlists"), "Save", **{"other-songs": new})
    built_page(browser, band)

    assert plex.handle == handle
    assert missing_songs(browser.open("/missing")) == ["One", "Two", *left]


@pytest.mark.parametrize("answer", ["ignore", "undo"])
def test_an_answer_during_a_rebuild_stays(browser, track_all, plex, setlistfm, band, answer):
    setlistfm.add_show(band, "2026-06-01", ["One", "Two", "Three"])
    [two] = [
        form
        for form in track_all(band).all("#missing form")
        if form.button.get_text(" ", strip=True) == "Ignore Two"
    ]
    fields = {field["name"]: field["value"] for field in two.select("input")}
    handle, answered = plex.handle, []

    def answer_meanwhile(request):
        """The user answers once the rebuild is on its way."""
        if request.query.get("type") == "10" and not answered:
            answered.append(request)
            browser.post("/missing/ignore", **fields, answer=answer)
        return handle(request)

    if answer == "undo":
        browser.post("/missing/ignore", **fields)
    plex.handle = answer_meanwhile
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Rebuild")
    built_page(browser, band)

    assert answered
    left = missing_songs(browser.open("/missing"))
    assert left == (["One", "Two", "Three"] if answer == "undo" else ["One", "Three"])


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

    page = browser.post("/missing/ignore", songs=f"{band.mbid}:{owned}")
    assert page.path == "/missing"
    assert page.all(".undo") == []
    assert "You ignore" not in page.text
    assert browser.post("/missing/ignore", songs="nobody:x,,:").path == "/missing"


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
    assert not_checked(page) == ["Sample Band"]
    assert page.all(".spinner") == []  # It is stuck, and the page says why.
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
    assert not_checked(page) == ["Sample Band"]
    assert page.all(".spinner") == []  # It is stuck, and the page says why.

    browser.submit(browser.open(f"/artists/{other.mbid}"), "Tracking")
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
    assert not_checked(page) == ["Sample Band"]
    assert page.all(".spinner") == []  # It is stuck, and the page says why.


def test_many_waiting_artists_are_only_counted(browser, plex_tv, plex):
    artists = [plex.add_artist(f"Band {number}") for number in range(4)]
    connect_plex(browser, plex_tv)
    for artist in artists[:3]:
        track(browser, artist)
    assert not_checked(browser.open("/missing")) == ["Band 0", "Band 1", "Band 2"]

    track(browser, artists[3])

    assert not_checked(browser.open("/missing")) == ["4 artists"]


def not_checked(page) -> list[str]:
    return [
        text(card.h2.select_one(".artist"))
        for card in page.all(".missing-card")
        if text(card.select_one(".tour")) == "Not checked yet"
    ]


@pytest.fixture
def slow_plex(plex):
    """Plex answers about tracks only once the gate is open."""
    gate, handle = Event(), plex.handle

    def wait(request):
        if request.query.get("type") == "10":
            gate.wait(20)
        return handle(request)

    plex.handle = wait
    yield gate
    gate.set()


def test_the_card_shows_that_an_artist_is_being_checked(
    browser, plex_tv, slow_plex, setlistfm, band, other
):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)

    page = browser.open("/missing")
    assert not_checked(page) == ["Sample Band"]
    assert len(page.all(".spinner")) == 1

    slow_plex.set()
    built_page(browser, band)
    page = browser.open("/missing")
    assert (missing_songs(page), not_checked(page), page.all(".spinner")) == (["One"], [], [])

    slow_plex.clear()
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Rebuild")
    page = browser.open("/missing")
    assert missing_songs(page) == ["One"]
    assert len(page.all(f"#artist-{band.mbid} .spinner")) == 1


def test_a_song_leaves_the_list_once_its_track_is_chosen(
    browser, track_all, plex, slow_plex, setlistfm, band
):
    slow_plex.set()
    plex.add_track(band, "Uno")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    page = track_all(band)
    [link] = [a for a in page.all("a[id$=-choose]") if "One" in text(a)]
    page = browser.open(link["href"])
    choose = next(form for form in page.all("form") if form.select_one("[name=track]"))
    fields = {field["name"]: field["value"] for field in choose.select("[name][value]")}
    slow_plex.clear()  # The rebuild has to wait.

    browser.post(choose["action"], **fields)

    page = browser.open("/missing")
    assert missing_songs(page) == ["Two"]
    assert count(page) == "1"
    slow_plex.set()
    built_page(browser, band)
    assert missing_songs(browser.open("/missing")) == ["Two"]


def during_a_rebuild(browser, plex, band, act):
    """Does something while the artist's playlist is rebuilt, before the library is read."""
    handle, done = plex.handle, []

    def act_once(request):
        if request.query.get("type") == "10" and not done:
            done.append(request)
            act()
        return handle(request)

    plex.handle = act_once
    browser.submit(browser.open(f"/artists/{band.mbid}"), "Rebuild")
    built_page(browser, band)
    assert done


def test_a_track_chosen_during_a_rebuild_is_not_said_to_be_gone(
    browser, track_all, plex, setlistfm, band
):
    plex.add_track(band, "Uno")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    page = track_all(band)
    [link] = [a for a in page.all("a[id$=-choose]") if "One" in text(a)]
    page = browser.open(link["href"])
    choose = next(form for form in page.all("form") if form.select_one("[name=track]"))
    fields = {field["name"]: field["value"] for field in choose.select("[name][value]")}

    during_a_rebuild(browser, plex, band, lambda: browser.post(choose["action"], **fields))

    assert missing_songs(browser.open("/missing")) == ["Two"]
    assert plex.playlists[0].songs == ["Uno"]
    assert "No longer in your library" not in browser.open("/activity").text


def test_a_song_that_arrives_while_it_is_ignored_stays_out_of_the_playlist(
    browser, track_all, plex, setlistfm, band
):
    plex.add_track(band, "Owned")
    setlistfm.add_show(band, "2026-06-01", ["Owned", "One"])
    track_all(band)
    plex.add_track(band, "One")

    during_a_rebuild(browser, plex, band, lambda: ignore_of(browser, band, "One"))

    assert plex.playlists[0].songs == ["Owned"]


def test_an_artist_whose_songs_are_all_ignored_was_checked(
    browser, track_all, slow_plex, setlistfm, band
):
    slow_plex.set()
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])
    browser.submit(track_all(band), "Ignore All songs for Sample Band")
    slow_plex.clear()

    browser.submit(browser.open(f"/artists/{band.mbid}"), "Rebuild")

    assert not_checked(browser.open("/missing")) == []
