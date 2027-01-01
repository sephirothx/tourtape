"""The tour playlist in Plex, and what the tour page says about it."""

from urllib.parse import parse_qs, unquote, urlsplit

import pytest

from tests.fakes.setlistfm import song
from tests.steps import (
    built_page,
    check_now,
    choose_look,
    connect_plex,
    enter_key,
    is_building,
    marks,
    rebuild,
    track,
)

NAME = "Sample Band – Sample Tour (2026)"


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def build(browser, plex_tv, setlistfm, band):
    """Connects everything, tracks the band and waits until its playlist was dealt with."""

    def run():
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


@pytest.fixture
def built(build, plex, setlistfm, band):
    """The playlist of a tour with the songs One, Two and Three, of which Three is missing."""
    plex.add_track(band, "One")
    plex.add_track(band, "Two")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two", "Three"])
    build()
    [playlist] = plex.playlists
    assert playlist.songs == ["One", "Two"]
    return playlist


def link(page, label):
    [found] = links(page, label)
    return found["href"]


def links(page, label):
    return [a for a in page.all("a") if a.get_text(strip=True) == label]


# What is in it


def test_tracking_an_artist_creates_the_tour_playlist(build, plex, setlistfm, band):
    for title in ("Goodbye", "Rarity", "Middle", "Closer", "Opener", "Never Played"):
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-05-30", ["Opener", "Middle", "Closer"], ["Goodbye"])
    setlistfm.add_show(band, "2026-06-01", ["Opener", "Rarity", "Middle", "Closer"], ["Goodbye"])
    setlistfm.add_show(band, "2026-06-03", ["Opener", "Middle", "Closer"], ["Goodbye"])

    build()

    [playlist] = plex.playlists
    assert playlist.title == NAME
    assert playlist.songs == ["Opener", "Middle", "Closer", "Goodbye", "Rarity"]


def test_encore_songs_come_after_the_main_set_even_if_usually_played_earlier(
    build, plex, setlistfm, band
):
    for title in ("Opener", "Long", "Hit", "Closer"):
        plex.add_track(band, title)
    # On average the hit has an earlier place in a show than the closer.
    setlistfm.add_show(band, "2026-06-01", ["Hit", "Opener", "Long", "Closer"])
    setlistfm.add_show(band, "2026-06-02", ["Opener", "Long", "Closer"], ["Hit"])
    setlistfm.add_show(band, "2026-06-03", ["Opener", "Long", "Closer"], ["Hit"])

    build()

    assert plex.playlists[0].songs == ["Opener", "Long", "Closer", "Hit"]


def test_the_year_is_that_of_the_first_show(build, plex, setlistfm, band):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2025-11-01", ["One"])
    setlistfm.add_show(band, "2026-02-01", ["One"])

    build()

    assert plex.playlist_names == ["Sample Band – Sample Tour (2025)"]


@pytest.mark.parametrize("filter_works", [True, False])
def test_only_the_artists_own_tracks_match(build, plex, setlistfm, band, filter_works):
    plex.ignores_artist_filter = not filter_works
    other = plex.add_artist("Other Band")
    plex.add_track(other, "One")
    plex.add_track(band, "Two Two")
    plex.add_track(band, "Three")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two", "Three"])

    page = build()

    assert [(t.title, t.artist) for _, t in plex.playlists[0].items] == [("Three", band)]
    assert marks(page) == {"One": "Missing", "Two": "Missing", "Three": "In your library"}


def test_a_song_on_several_albums_is_added_once_from_the_earliest(build, plex, setlistfm, band):
    plex.add_track(band, "One", album="Undated", year=None)
    plex.add_track(band, "One", album="Best of", year=2010)
    plex.add_track(band, "One", album="Debut", year=1990)
    setlistfm.add_show(band, "2026-06-01", ["One"])

    build()

    assert [track.album for _, track in plex.playlists[0].items] == ["Debut"]


def test_tracks_of_both_entries_of_an_artist_count(build, plex, setlistfm, band):
    second = plex.add_artist("Sample Band (2)", band.mbid)
    plex.add_track(band, "One")
    plex.add_track(second, "Two")
    setlistfm.add_show(band, "2026-06-01", ["One", "Two"])

    build()

    assert plex.playlists[0].songs == ["One", "Two"]


def test_a_playlist_of_many_songs_is_complete(build, plex, setlistfm, band):
    plex.largest_page = 100
    titles = [f"Song {number:03}" for number in range(230)]
    for title in reversed(titles):
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", titles)

    build()

    [playlist] = plex.playlists
    assert playlist.songs == titles


# The tour page


def test_the_tour_page_marks_each_song(browser, built, band):
    page = built_page(browser, band)

    assert marks(page) == {
        "One": "In your library",
        "Two": "In your library",
        "Three": "Missing",
    }
    assert "2 of 3 songs are in your library" in page.text


def test_a_song_that_the_tour_lost_does_not_count_while_plex_is_away(
    browser, built, plex, setlistfm, band
):
    setlistfm.shows.clear()
    setlistfm.add_show(band, "2026-06-01", ["One", "Three"])
    plex.outage = "down"

    check_now(browser)

    page = browser.open(f"/artists/{band.mbid}")
    assert page.all(".problem")
    assert "1 of 2 songs are in your library" in page.text


def test_the_tables_mark_each_song_too(browser, built, band):
    expected = marks(built_page(browser, band))

    assert marks(choose_look(browser, f"/artists/{band.mbid}", "Song table")) == expected
    assert marks(choose_look(browser, "/artists", "Table")) == expected


def test_the_tours_page_shows_the_name_that_the_playlist_got(browser, built, setlistfm, band):
    setlistfm.add_show(band, "2025-12-30", ["One", "Two"])  # An earlier year, found later.

    check_now(browser)

    assert browser.open("/tours").one(".tour-row h2").get_text(strip=True) == NAME


def test_no_playlist_is_created_when_nothing_matches(browser, build, plex, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One"])

    page = build()

    assert plex.playlists == []
    assert marks(page) == {"One": "Missing"}
    assert "no tour playlist yet" in page.text
    assert not [a for a in page.all("a") if "in Plex" in a.get_text()]

    plex.add_track(band, "One")
    page = rebuild(browser, band)
    assert plex.playlists[0].songs == ["One"]
    assert marks(page) == {"One": "In your library"}


def test_the_links_open_this_playlist(browser, built, band):
    page = built_page(browser, band)

    # The style sheet shows one of the two.
    [phone, computer] = links(page, "Play in Plexamp")
    assert ("for-phone" in phone["class"], "for-computer" in computer["class"]) == (True, True)
    server = "server://sample-machine-1/com.plexapp.plugins.library"
    asked = {"uri": [f"{server}/playlists/{built.key}"]}
    app = urlsplit(phone["href"])
    assert (app.scheme, app.netloc) == ("https", "listen.plex.tv")
    assert app.path == "/player/playback/playMedia"
    assert parse_qs(app.query) == asked
    app = urlsplit(computer["href"])
    assert (app.scheme, app.netloc) == ("http", "127.0.0.1:32500")
    assert app.path == "/player/playback/playMedia"
    # A script asks Plexamp from the page, which the browser has to allow.
    assert page.one('script[src^="/static/plexamp.js?"]')
    policy = page.response.headers["Content-Security-Policy"].split("; ")
    assert f"connect-src 'self' {app.scheme}://{app.netloc}" in policy
    more = {"machineIdentifier": ["sample-machine-1"], "playlistID": [built.key], "shuffle": ["0"]}
    assert parse_qs(app.query) == asked | more

    web = unquote(urlsplit(link(page, "Open in Plex")).fragment)
    assert web == f"!/server/sample-machine-1/playlist?key=/playlists/{built.key}"
    assert "made-up" not in page.response.text  # No token.


def test_what_plexamp_needs_is_said_only_where_the_page_cannot_tell(browser, built, band):
    page = built_page(browser, band)

    [note] = [p for p in page.all("p") if "needs the Plexamp app" in p.get_text()]
    assert "for-phone" in note["class"]
    assert "Remote Control" not in page.text  # The script says that if Plexamp doesn't answer.
    # The page replaces #tour now and then, which must not take the message away.
    assert page.one("#plexamp-says[role=status]").find_parent(id="tour") is None


def test_the_buttons_say_what_they_do(browser, built, band):
    page = built_page(browser, band)

    tools = page.one(".tools")
    assert [b.get_text(" ", strip=True) for b in tools.select("a, button")] == [
        "Open in Plex",
        "Fix matches",
        "Rebuild",
        "Tracking",
    ]
    tracking = page.one("#track")
    assert (tracking["role"], tracking["aria-checked"]) == ("switch", "true")

    fixing = browser.open(page.one("#fix-matches")["href"])
    assert fixing.one("#fix-matches").get_text(strip=True) == "Done"


def test_a_missing_song_has_one_button_unless_the_artist_is_not_tracked(browser, built, band):
    for view in ("Song table", "Setlist sheet"):
        page = choose_look(browser, f"/artists/{band.mbid}", view)
        [button] = page.all("a[id^=choose-]")
        assert " ".join(button.get_text(" ").split()) == "Missing : choose a track for Three"
        assert "Choose from my library" not in page.text

    page = browser.submit(page, "Tracking")

    assert marks(page)["Three"] == "Missing"
    assert page.all("a[id^=choose-]") == []


# Rebuilding


def test_rebuild_now_replaces_the_contents(browser, built, plex, band):
    [(_, one), two] = built.items
    built.items = [two, (9001, plex.add_track(band, "Added by hand")), (9002, one)]
    plex.add_track(band, "Three")

    page = rebuild(browser, band)

    assert plex.playlists == [built]
    assert built.songs == ["One", "Two", "Three"]
    assert not built.was_empty
    assert marks(page)["Three"] == "In your library"


@pytest.mark.parametrize("start", [rebuild, lambda browser, _: check_now(browser)])
def test_an_artist_added_a_moment_ago_counts(browser, build, plex, setlistfm, band, start):
    plex.add_track(band, "One")
    cover = song("Tune", cover="The Original")
    setlistfm.add_show(band, "2026-06-01", ["One", cover])
    build()
    original = plex.add_artist("The Original", cover["cover"]["mbid"])
    plex.add_track(original, "Tune")

    start(browser, band)

    assert plex.playlists[0].songs == ["One", "Tune"]


def test_an_artist_added_a_moment_ago_counts_once_the_library_can_be_read(
    browser, build, plex, setlistfm, band, clock
):
    plex.add_track(band, "One")
    cover = song("Tune", cover="The Original")
    setlistfm.add_show(band, "2026-06-01", ["One", cover])
    build()
    original = plex.add_artist("The Original", cover["cover"]["mbid"])
    plex.add_track(original, "Tune")
    plex.fails_listings = True

    assert rebuild(browser, band).all(".problem")
    assert plex.playlists[0].songs == ["One"]

    plex.fails_listings = False
    assert rebuild(browser, band).all(".problem") == []
    assert plex.playlists[0].songs == ["One", "Tune"]


def test_a_rebuild_puts_the_songs_back_in_order(browser, build, plex, setlistfm, band):
    titles = [f"Song {number}" for number in range(8)]
    for title in titles:
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", titles)
    build()
    [playlist] = plex.playlists
    playlist.items = [playlist.items[place] for place in (3, 7, 0, 1, 6, 2, 5, 4)]

    rebuild(browser, band)

    assert playlist.songs == titles


def test_a_rebuild_leaves_a_playlist_that_is_right_alone(browser, built, plex, band):
    items = list(built.items)
    plex.changes_left = {"POST": 0, "PUT": 0, "DELETE": 0}

    page = rebuild(browser, band)

    assert built.items == items
    assert page.all(".problem") == []


def test_a_rebuild_looks_for_the_server_once(browser, built, plex_tv, band):
    plex_tv.requests.clear()

    rebuild(browser, band)

    assert [request.path for request in plex_tv.requests] == ["/api/v2/resources"]


def test_a_rebuild_does_not_ask_setlistfm(browser, built, plex, setlistfm, band):
    setlistfm.outage = "down"
    plex.add_track(band, "Three")

    rebuild(browser, band)

    assert built.songs == ["One", "Two", "Three"]


def test_an_existing_playlist_is_never_emptied(browser, built, plex, band):
    items = list(built.items)
    for number, (_, held) in enumerate(items):
        held.title = f"Renamed {number}"

    page = rebuild(browser, band)

    assert built.items == items
    assert set(marks(page).values()) == {"Missing"}
    assert "stays as it was" in page.text


def test_a_song_that_left_the_library_is_missing_again(browser, built, plex, band):
    plex.remove_track(built.items[0][1])

    page = rebuild(browser, band)

    assert built.songs == ["Two"]
    assert marks(page)["One"] == "Missing"


def test_a_song_stays_while_another_one_is_removed_from_a_long_list(browser, built, plex, band):
    for title in ("Never Played", "Three"):  # Three comes first in the second part.
        plex.add_track(band, title)
    handle = plex.handle

    def remove_after_the_first_part(request):
        answer = handle(request)
        if request.query.get("type") == "10":
            plex.handle = handle
            plex.remove_track(built.items[0][1])
        return answer

    plex.handle = remove_after_the_first_part
    rebuild(browser, band)

    assert built.songs == ["Two", "Three"]


def test_rebuild_now_returns_at_once_and_two_never_overlap(browser, built, plex, band):
    plex.add_track(band, "Three")
    path = f"/artists/{band.mbid}"
    page = browser.open(path)
    plex.gate.clear()

    page = browser.submit(page, "Rebuild")
    assert is_building(page)
    assert page.one("#rebuild").has_attr("disabled")
    browser.post(f"{path}/rebuild")

    plex.gate.set()
    page = built_page(browser, band)
    assert not page.all(".problem")
    assert not page.one("#rebuild").has_attr("disabled")
    assert built.songs == ["One", "Two", "Three"]


def test_only_a_tracked_artist_can_be_rebuilt(browser, built, plex, band):
    plex.add_track(band, "Three")
    page = browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")
    assert "Rebuild" not in page.text

    assert browser.post(f"{page.path}/rebuild").status == 200

    assert not is_building(browser.open(page.path))
    assert built.songs == ["One", "Two"]


# Whose playlists


def test_a_playlist_with_the_same_name_is_left_alone(browser, build, plex, setlistfm, band):
    one = plex.add_track(band, "One")
    theirs = plex.add_playlist(NAME, [plex.add_track(band, "Two"), one])
    before = list(theirs.items)
    setlistfm.add_show(band, "2026-06-01", ["One"])

    build()
    plex.add_track(band, "Uno")
    rebuild(browser, band)

    assert theirs.items == before
    assert [playlist.songs for playlist in plex.playlists] == [["Two", "One"], ["One"]]
    assert plex.playlist_names == [NAME, NAME]


def test_a_playlist_that_got_the_same_id_is_left_alone(browser, built, plex, band):
    plex.playlists.clear()
    theirs = plex.add_playlist("Mine", [plex.sections["1"].tracks[1]], key=built.key)

    rebuild(browser, band)

    assert theirs.songs == ["Two"]
    assert plex.playlist_names == ["Mine", NAME]


def test_a_playlist_deleted_in_plex_comes_back_at_the_next_rebuild(browser, built, plex, band):
    plex.playlists.clear()

    rebuild(browser, band)

    [playlist] = plex.playlists
    assert (playlist.title, playlist.songs) == (NAME, ["One", "Two"])


def test_a_playlist_that_the_user_renamed_keeps_its_new_name(browser, built, plex, band):
    built.title = "My favourite tour"
    plex.add_track(band, "Three")

    rebuild(browser, band)

    assert plex.playlist_names == ["My favourite tour"]
    assert built.songs == ["One", "Two", "Three"]


def test_a_new_tour_gets_a_new_playlist_and_the_old_one_stays(
    browser, built, plex, setlistfm, band
):
    plex.add_track(band, "Three")
    setlistfm.add_show(band, "2026-06-30", ["Three", "One"], tour="Next Tour")

    check_now(browser)

    old, new = plex.playlists
    assert (old.title, old.songs) == (NAME, ["One", "Two"])
    assert (new.title, new.songs) == ("Sample Band – Next Tour (2026)", ["Three", "One"])


def test_another_show_changes_the_playlist(browser, built, plex, setlistfm, band):
    plex.add_track(band, "Three")
    setlistfm.add_show(band, "2026-06-02", ["Three", "Two", "One"])
    setlistfm.add_show(band, "2026-06-03", ["Three", "Two", "One"])

    check_now(browser)

    assert plex.playlists == [built]
    assert built.songs == ["Three", "Two", "One"]


def test_untracking_leaves_the_playlist_in_place(browser, tourtape, built, plex, band):
    page = browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")
    plex.add_track(band, "Three")
    tourtape.restart()

    page = browser.open(page.path)
    assert not is_building(page)
    assert link(page, "Open in Plex")
    assert built.songs == ["One", "Two"]


def test_another_server_gets_its_own_playlist(browser, plex_tv, add_plex_server, built, plex, band):
    second = add_plex_server("Second Server", "sample-machine-2")
    same_band = second.add_artist("Sample Band", band.mbid)
    second.add_track(same_band, "Three")
    theirs = second.add_playlist("Mine", [second.add_track(same_band, "Two")], key=built.key)
    plex_tv.servers.clear()
    plex_tv.offer(second)

    connect_plex(browser, plex_tv)
    page = built_page(browser, band)

    assert second.playlist_names == ["Mine", NAME]
    assert theirs.songs == ["Two"]
    assert second.playlists[1].songs == ["Two", "Three"]
    assert marks(page)["One"] == "Missing"

    plex_tv.servers.clear()
    plex_tv.offer(plex)
    connect_plex(browser, plex_tv)
    built_page(browser, band)
    assert plex.playlists == [built]
    assert built.songs == ["One", "Two"]


def test_another_account_gets_its_own_playlist(browser, plex_tv, built, plex, band):
    plex_tv.accounts["a-guests-token"] = {"id": 1000002, "title": "Sample Guest"}
    plex.add_track(band, "Three")

    connect_plex(browser, plex_tv, token="a-guests-token")
    built_page(browser, band)

    assert [(p.owner, p.songs) for p in plex.playlists] == [
        (1000001, ["One", "Two"]),
        (1000002, ["One", "Two", "Three"]),
    ]


def test_another_library_changes_the_same_playlist(browser, plex_tv, built, plex, band):
    plex.add_library("3", "More music")
    same_band = plex.add_artist("Sample Band", band.mbid, library="3")
    plex.add_track(same_band, "Three", library="3")

    connect_plex(browser, plex_tv, library="3")
    built_page(browser, band)

    assert plex.playlists == [built]
    assert built.songs == ["Three"]
    assert not built.was_empty


def test_a_library_chosen_during_a_rebuild_makes_no_song_come_or_go(
    browser, plex_tv, built, plex, band
):
    plex.add_library("3", "More music")
    same_band = plex.add_artist("Sample Band", band.mbid, library="3")
    plex.add_track(same_band, "Three", library="3")
    handle = plex.handle

    def choose_meanwhile(request):
        answer = handle(request)
        # The last thing that a rebuild reads before it saves what it found.
        if request.path.startswith("/library/metadata/"):
            plex.handle = handle
            connect_plex(browser, plex_tv, library="3")
        return answer

    plex.handle = choose_meanwhile
    browser.post(f"/artists/{band.mbid}/rebuild")
    browser.wait_for(f"/artists/{band.mbid}", lambda _: built.songs == ["Three"])
    built_page(browser, band)

    said = browser.open("/activity").text
    assert "Now in your library" not in said
    assert "No longer in your library" not in said


def test_what_another_library_held_is_not_shown_for_the_new_one(
    browser, plex_tv, built, plex, band
):
    plex.add_library("3", "More music")
    same_band = plex.add_artist("Sample Band", band.mbid, library="3")
    plex.add_track(same_band, "Three", library="3").year = "not a year"  # Reading it fails.

    connect_plex(browser, plex_tv, library="3")
    page = built_page(browser, band)

    assert page.all(".problem")
    assert set(marks(page).values()) == {""}


# Trouble


@pytest.mark.parametrize("trouble", ["down", "hanging", "maintenance"])
def test_the_playlist_stays_while_plex_is_away(browser, built, plex, band, clock, trouble):
    plex.add_track(band, "Three")
    plex.maintenance = trouble == "maintenance"
    plex.outage = trouble if trouble != "maintenance" else None

    page = rebuild(browser, band)

    assert "can't reach the Plex server" in page.one(".problem").get_text()
    assert marks(page)["One"] == "In your library"
    assert built.songs == ["One", "Two"]

    plex.maintenance, plex.outage = False, None
    clock.advance(minutes=16)
    page = browser.wait_for(page.path, lambda page: not page.all(".problem"))
    assert not page.all(".problem")
    built_page(browser, band)
    assert built.songs == ["One", "Two", "Three"]


@pytest.mark.parametrize(
    "changes_left",
    # The songs take two requests to add. After those come two moves.
    [{"PUT": 0}, {"PUT": 1}, {"PUT": 2}, {"PUT": 3}, {"DELETE": 0}, {"DELETE": 1}],
)
def test_a_rebuild_that_fails_halfway_is_put_right_by_the_next_one(
    browser, built, plex, setlistfm, band, changes_left
):
    plex.largest_page = 200
    titles = [f"Song {number:03}" for number in range(110)]
    for title in titles:
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-02", titles, tour="Sample Tour")
    setlistfm.add_show(band, "2026-06-03", titles, tour="Sample Tour")
    by_hand = [plex.add_track(band, "Extra 1"), plex.add_track(band, "Extra 2")]
    built.items += [(9001, by_hand[0]), (9002, by_hand[1])]
    plex.changes_left = dict(changes_left)

    check_now(browser)
    page = browser.open(f"/artists/{band.mbid}")
    assert "error 500" in page.one(".problem").get_text()
    assert {"One", "Two"} <= set(built.songs)

    plex.changes_left = {}
    page = rebuild(browser, band)
    assert page.all(".problem") == []
    assert built.songs == [*titles, "One", "Two"]
    assert not built.was_empty


@pytest.mark.parametrize("restarts", [False, True])
def test_a_playlist_whose_creation_was_never_confirmed_is_not_made_twice(
    browser, tourtape, build, plex, setlistfm, band, restarts
):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    plex.loses_answers_to = {"POST"}
    page = build()
    assert page.all(".problem")

    plex.loses_answers_to = set()
    if restarts:
        tourtape.restart()
    else:
        browser.submit(page, "Rebuild")
    page = built_page(browser, band)

    assert page.all(".problem") == []
    assert [(p.title, p.songs) for p in plex.playlists] == [(NAME, ["One"])]


def test_a_playlist_gets_its_name_later_if_naming_it_failed(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    plex.changes_left = {"PUT": 0}
    assert build().all(".problem")

    plex.changes_left = {}
    rebuild(browser, band)

    assert plex.playlist_names == [NAME]


@pytest.mark.parametrize("restarts", [False, True])
@pytest.mark.parametrize("meanwhile", ["new tour", "untracked"])
@pytest.mark.parametrize("failed", ["creating", "naming", "filling"])
def test_a_playlist_left_unfinished_is_finished_even_if_it_is_not_the_latest_any_more(
    browser, tourtape, build, plex, setlistfm, band, clock, failed, meanwhile, restarts
):
    plex.largest_page = 200
    titles = [f"Song {number:03}" for number in range(110)]  # They take two requests to add.
    for title in titles:
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", titles)
    if failed == "creating":
        plex.loses_answers_to = {"POST"}
    else:
        plex.changes_left = {"PUT": 0 if failed == "naming" else 1}
    assert build().all(".problem")

    if meanwhile == "new tour":
        plex.outage = "down"  # The new tour is read, but no playlist can be changed.
        setlistfm.add_show(band, "2026-06-30", titles[:1], tour="Next Tour")
        check_now(browser)
        plex.outage = None
    else:
        browser.submit(browser.open(f"/artists/{band.mbid}"), "Tracking")
    plex.loses_answers_to, plex.changes_left = set(), {}
    if restarts:
        tourtape.restart()
    clock.advance(minutes=16)

    browser.wait_for("/artists", lambda _: plex.playlists[0].songs == titles)
    assert plex.playlists[0].title == NAME
    if meanwhile == "new tour":
        built_page(browser, band)
        assert plex.playlists[1].songs == titles[:1]
    assert len(plex.playlists) == (2 if meanwhile == "new tour" else 1)


def test_a_playlist_that_plex_is_still_creating_is_not_made_twice(
    browser, build, plex, setlistfm, band, clock
):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    plex.loses_answers_to = {"POST"}
    assert build().all(".problem")
    [slow] = plex.playlists
    plex.loses_answers_to = set()

    plex.playlists.clear()
    page = rebuild(browser, band)
    assert "may still be making it" in page.one(".problem").get_text()
    assert plex.playlists == []

    plex.playlists.append(slow)
    clock.advance(minutes=16)
    browser.wait_for(page.path, lambda page: not page.all(".problem"))
    built_page(browser, band)
    assert plex.playlists == [slow]
    assert slow.title == NAME


def test_a_playlist_that_plex_never_created_is_created_later(
    browser, build, plex, setlistfm, band, clock
):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    plex.changes_left = {"POST": 0}
    page = build()
    assert page.all(".problem")

    plex.changes_left = {}
    clock.advance(minutes=16)
    browser.wait_for(page.path, lambda _: plex.playlist_names == [NAME])


def test_a_rebuild_right_after_the_library_could_not_be_read_works(
    browser, plex_tv, plex, setlistfm, band
):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    built_page(browser, band)
    plex.add_library("3", "More music")
    same_band = plex.add_artist("Sample Band", band.mbid, library="3")
    plex.add_track(same_band, "One", library="3")
    plex.fails_listings = True
    connect_plex(browser, plex_tv, library="3")
    assert browser.open("/artists").all(".problem")
    plex.fails_listings = False

    page = rebuild(browser, band)

    assert page.all(".problem") == []
    assert plex.playlists[0].items[0][1].artist is same_band


def test_a_refused_sign_in_leads_to_the_plex_sign_in(browser, plex_tv, built, plex, band):
    plex.add_track(band, "Three")
    plex.token = "a-new-token"

    problem = rebuild(browser, band).one(".problem")
    assert problem.a["href"] == "/setup/media-server"
    assert problem.a["id"]  # It keeps the focus when this part is replaced.

    plex_tv.offer(plex)
    connect_plex(browser, plex_tv)
    assert built_page(browser, band).all(".problem") == []
    assert built.songs == ["One", "Two", "Three"]


def test_one_artists_trouble_does_not_hold_up_the_others(browser, build, plex, setlistfm, band):
    other = plex.add_artist("Other Band")
    plex.add_track(band, "One").year = "not a year"
    plex.add_track(other, "Two")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    setlistfm.add_show(other, "2026-06-01", ["Two"])
    assert "doesn't understand" in build().one(".problem").get_text()

    track(browser, other)
    built_page(browser, other)

    assert plex.playlist_names == ["Other Band – Sample Tour (2026)"]
