"""Albums for covers, and for songs that Lidarr lists no album for."""

# The fixtures come from test_albums.
# ruff: noqa: F811

from datetime import timedelta
from itertools import pairwise
from types import SimpleNamespace

import pytest

from tests.fakes.base import Response
from tests.fakes.setlistfm import song
from tests.steps import (
    LIDARR_MODE,
    activity,
    built_page,
    check_now,
    connect_lidarr,
    is_building,
    let_time_pass,
    marks,
    rebuild,
    track,
    wait_for_searches,
)
from tests.test_albums import (  # noqa: F401
    ADD_ONE,
    add,
    add_link,
    albums,
    band,
    confirmation,
    missing_page,
    other,
    requests,
    submit_ticked,
    track_all,
)
from tourtape import __version__

LOST = song("Lost", cover="First Singer")
NAMED = song("Lost", cover="First Singer", by_name=True)


@pytest.fixture
def singer():
    """The original artist. Not in the library, like most of them."""
    return SimpleNamespace(name="First Singer", mbid=LOST["cover"]["mbid"])


def said(page, title: str = "Lost") -> str:
    """All that To do says about a song."""
    [row] = [
        row
        for row in page.all(".missing-song")
        if row.select_one(".song").get_text(strip=True) == title
    ]
    return " ".join(row.get_text(" ").split())


# Whose album


def test_the_touring_artists_own_album_comes_first(track_all, lidarr, band, singer):
    lidarr.add_album(lidarr.add_artist(singer), "The Original", ["Lost"], "1960-01-01")
    lidarr.add_album(lidarr.add_artist(band), "Our Covers", ["Lost"], "1999-01-01")

    page = track_all((band, [LOST]))

    assert albums(page) == {"Lost": "On Our Covers Add album Our Covers"}


def test_then_comes_one_by_the_original_artist(browser, track_all, lidarr, band, singer):
    lidarr.add_artist(band)
    lidarr.add_album(lidarr.add_artist(singer), "The Original", ["Lost"])

    page = track_all((band, [LOST]))

    assert albums(page) == {"Lost": "On The Original by First Singer Add album The Original"}
    assert "The Original First Singer ·" in confirmation(browser, "Lost").text
    add(browser, "Lost")
    wait_for_searches(lidarr, [["The Original"]])
    assert "Requested" in albums(missing_page(browser))["Lost"]


def test_own_albums_in_musicbrainz_beat_the_original_in_lidarr(
    track_all, lidarr, musicbrainz, band, singer
):
    lidarr.add_album(lidarr.add_artist(singer), "The Original", ["Lost"])
    musicbrainz.add_album(band, "Our Covers", ["Lost"])

    assert "On Our Covers Add album" in albums(track_all((band, [LOST])))["Lost"]


def test_the_original_artist_does_not_count_if_covers_count_as_missing(
    browser, track_all, lidarr, musicbrainz, band, singer
):
    lidarr.add_album(lidarr.add_artist(singer), "The Original", ["Lost"])
    musicbrainz.add_album(singer, "The Original", ["Lost"])
    track_all((band, [LOST]))

    browser.submit(browser.open("/settings/playlists"), "Save", covers="missing")
    built_page(browser, band)
    page = missing_page(browser)

    assert albums(page) == {"Lost": ""}
    assert "You count covers as missing" in said(page)


@pytest.mark.parametrize("name", ["Traditional", "[traditional]", "Various Artists"])
def test_nobody_is_not_asked_about(track_all, musicbrainz, band, name):
    track_all((band, [song("Lost", cover=name)]))

    assert all(band.mbid.lower() in r.query["query"] for r in musicbrainz.requests)


# Which album


def test_an_album_that_lidarr_does_not_list_is_found(browser, track_all, lidarr, musicbrainz, band):
    lidarr.add_album(lidarr.add_artist(band), "Listed", ["Other"])
    musicbrainz.add_album(band, "Garage", ["Lost"], secondary=("Compilation",))

    page = track_all((band, ["Lost"]))

    assert albums(page) == {"Lost": "On Garage Add album Garage"}
    page = confirmation(browser, "Lost")
    assert "Album, Compilation" in page.text
    assert "· new in Lidarr" not in page.text
    assert lidarr.sent == []


def test_the_usual_order_of_albums_counts(track_all, musicbrainz, band, other):
    musicbrainz.add_album(band, "On Stage", ["Lost"], "1990-01-01", secondary=("Live",))
    # On an ordinary single, but recorded live.
    musicbrainz.add_album(band, "B-side", ["Lost"], "1991-01-01", type="Single", about="live, 1991")
    musicbrainz.add_album(band, "Bootleg", ["Lost"], "1980-01-01", status="Bootleg")
    musicbrainz.add_album(band, "Hits of 1992", ["Lost"], "1980-01-01", credited=(other,))
    musicbrainz.add_album(band, "Best Of", ["Lost"], "1992-01-01", secondary=("Compilation",))
    musicbrainz.add_album(band, "Later", ["Lost"], "2001-01-01")
    musicbrainz.add_album(band, "Unlike", ["Lost in the Echo"], "1985-01-01")
    musicbrainz.add_album(band, "First", ["Lost"], "1999-01-01")

    assert "On First Add album" in albums(track_all((band, ["Lost"])))["Lost"]


def test_a_live_album_is_better_than_none(track_all, musicbrainz, band):
    musicbrainz.add_album(band, "On Stage", ["Lost"], secondary=("Live",), about="live, 1991")

    assert "On On Stage Add album" in albums(track_all((band, ["Lost"])))["Lost"]


def test_a_song_on_only_some_editions_does_not_count(track_all, musicbrainz, band):
    musicbrainz.add_album(band, "Tour Edition", ["Lost"], "1990-01-01", editions=5, with_songs=2)
    musicbrainz.add_album(band, "Deluxe", ["Lost"], "1991-01-01", editions=2, with_songs=1)
    musicbrainz.add_album(
        band, "Most", ["Lost"], "2001-01-01", type="Single", editions=3, with_songs=2
    )

    assert "On Most Add album" in albums(track_all((band, ["Lost"])))["Lost"]


def test_editions_with_a_similar_title_do_not_count(track_all, musicbrainz, band):
    mbid = musicbrainz.add_album(band, "Deluxe", ["Lost"], editions=5, with_songs=1)
    # The same album: all of its editions have another song that the search finds too.
    musicbrainz.albums.append({**musicbrainz.albums[0], "songs": ["Lost in the Echo"]})
    musicbrainz.albums[-1]["with_songs"] = 5
    assert musicbrainz.albums[-1]["id"] == mbid

    assert albums(track_all((band, ["Lost"]))) == {"Lost": ""}


def test_a_live_album_is_found_behind_other_titles_and_before_demos(track_all, musicbrainz, band):
    musicbrainz.add_album(band, "Studio", ["Lost in the Echo", "Found Again"])
    musicbrainz.add_album(band, "Demos", ["Lost"], "1980-01-01", secondary=("Demo",))
    musicbrainz.add_album(
        band, "On Stage", ["Lost", "Found"], secondary=("Live",), about="live, 1991"
    )

    page = track_all((band, ["Lost", "Found"]))

    assert "On On Stage Add album" in albums(page)["Lost"]
    assert "On On Stage Add album" in albums(page)["Found"]


def test_a_title_with_quotation_marks_is_found(track_all, musicbrainz, band):
    musicbrainz.add_album(band, "Quoted", ['The "Lost" Song'])

    page = track_all((band, ['The "Lost" Song']))

    assert "On Quoted Add album" in albums(page)['The "Lost" Song']


# Adding it


def test_only_the_confirmed_album_is_added_with_its_artist(
    browser, track_all, lidarr, musicbrainz, band, singer
):
    lidarr.add_artist(band)
    mbid = musicbrainz.add_album(singer, "The Original", ["Lost"])
    lidarr.can_find(singer, mbid, "The Original")
    track_all((band, [LOST]))

    page = confirmation(browser, "Lost")
    assert "new in Lidarr" in page.text
    assert lidarr.sent == []
    page = browser.submit(page, ADD_ONE)

    assert page.path == "/missing"
    assert lidarr.sent[0] == "POST /api/v1/album"
    wait_for_searches(lidarr, [["The Original"]])
    assert lidarr.sent[1:] == ["POST /api/v1/command"]
    [sent] = lidarr.added
    assert (sent["foreignAlbumId"], sent["monitored"]) == (mbid, True)
    artist = sent["artist"]
    assert artist["rootFolderPath"] == "/music"
    assert (artist["qualityProfileId"], artist["metadataProfileId"]) == (3, 4)
    assert artist["monitorNewItems"] == "none"
    # Lidarr takes these instead of a rule for all albums. "None" would undo the request.
    assert artist["addOptions"] == {"albumsToMonitor": [mbid], "searchForMissingAlbums": False}
    assert "Requested" in albums(missing_page(browser))["Lost"]
    [entry] = requests(browser.open("/activity"))
    assert "Lidarr accepted the album The Original" in entry


def test_an_artist_that_lidarr_has_stays_as_they_are(browser, track_all, lidarr, musicbrainz, band):
    known = lidarr.add_artist(band, monitored=False)
    mbid = musicbrainz.add_album(band, "Garage", ["Lost"], secondary=("Compilation",))
    lidarr.can_find(band, mbid, "Garage")
    track_all((band, ["Lost"]))

    assert "isn't monitored in Lidarr" in confirmation(browser, "Lost").text
    add(browser, "Lost")

    [sent] = lidarr.added
    assert sent["artist"] == known.row()
    assert sent["addOptions"] == {"searchForNewAlbum": False}  # Lidarr could forget it for days.
    assert not known.monitored


def test_two_albums_come_with_the_same_new_artist(browser, track_all, lidarr, musicbrainz, band):
    found = {}
    for title, name in ("One", "First"), ("Two", "Second"):
        found[name] = musicbrainz.add_album(band, name, [title])
        lidarr.can_find(band, found[name], name)
    track_all((band, ["One", "Two"]))

    page = browser.open("/missing/add")
    assert page.text.count("new in Lidarr") == 2
    submit_ticked(browser, page, *found.values())
    said = albums(missing_page(browser))

    assert all("Requested" in words for words in said.values())
    first, second = lidarr.added
    # Lidarr sets the artist's albums to these once it has read all of them.
    assert set(first["artist"]["addOptions"]["albumsToMonitor"]) == set(found.values())
    assert second["artist"]["id"] == lidarr.artists[0].id
    assert lidarr.monitored == ["First", "Second"]


@pytest.fixture
def two_new(browser, track_all, lidarr, musicbrainz, band):
    """Two albums by an artist that Lidarr doesn't have. Returns their MusicBrainz IDs."""
    found = {}
    for title, name in ("One", "First"), ("Two", "Second"):
        found[name] = musicbrainz.add_album(band, name, [title])
        lidarr.can_find(band, found[name], name)
    track_all((band, ["One", "Two"]))
    return found


def add_with_everything(browser, page, *mbids: str):
    [box] = page.all("[name=everything]")
    form = page.one("form.add-albums")
    return browser.post(
        form["action"], album=list(mbids), new_artist=box["value"], everything=box["value"]
    )


def test_everything_by_a_new_artist_is_never_ticked_beforehand(browser, two_new, lidarr):
    page = browser.open("/missing/add")

    [box] = page.all("[name=everything]")  # Once, although two albums are by them.
    assert not box.has_attr("checked")
    submit_ticked(browser, page, *two_new.values())
    missing_page(browser)
    assert lidarr.added[0]["artist"]["monitorNewItems"] == "none"
    assert "monitor" not in lidarr.added[0]["artist"]["addOptions"]


def test_everything_by_a_new_artist(browser, two_new, lidarr):
    add_with_everything(browser, browser.open("/missing/add"), *two_new.values())
    said = albums(missing_page(browser))

    assert all("Requested" in words for words in said.values())
    artist = lidarr.added[0]["artist"]
    assert artist["monitorNewItems"] == "all"
    # Lidarr would ignore "all" if it got a list of albums too.
    assert artist["addOptions"] == {
        "monitor": "all",
        "albumsToMonitor": [],
        "searchForMissingAlbums": True,
    }


def test_everything_still_comes_if_the_first_album_fails(browser, two_new, lidarr):
    first, second = two_new.values()
    page = browser.open("/missing/add")
    lidarr.errors[f"GET /album/lookup?term=lidarr%3A{first}"] = Response(500)

    add_with_everything(browser, page, first, second)
    missing_page(browser)

    [added] = lidarr.added
    assert added["artist"]["addOptions"]["monitor"] == "all"


@pytest.mark.parametrize("second_too", [False, True])
def test_everything_still_comes_if_lidarr_refuses_the_first_album(
    browser, two_new, lidarr, second_too
):
    first, second = two_new.values()
    page = browser.open("/missing/add")
    answer = lidarr.handle
    refused = []

    def handle(request):
        if request.method == "POST" and request.path.endswith("/album") and not refused:
            refused.append(request)
            return Response(503)
        if second_too and refused and "lookup" in request.path and second in request.query["term"]:
            return Response(503)
        return answer(request)

    lidarr.handle = handle
    add_with_everything(browser, page, first, second)
    said = albums(missing_page(browser))

    assert "didn't confirm the request" in said["One"]
    if second_too:
        assert "Nothing was sent" in said["Two"]  # Lidarr wasn't told of it with the first either.
        assert lidarr.added == []
    else:
        [added] = lidarr.added
        assert added["artist"]["addOptions"]["monitor"] == "all"


@pytest.fixture
def two_artists(track_all, lidarr, musicbrainz, band, other):
    """Two artists that Lidarr doesn't have, with an album each. Returns these by the artist."""
    found = {}
    for artist, title in (band, "First"), (other, "Second"):
        found[artist.mbid] = musicbrainz.add_album(artist, title, [f"Song of {title}"])
        lidarr.can_find(artist, found[artist.mbid], title)
    track_all((band, ["Song of First"]), (other, ["Song of Second"]))
    return found


def test_everything_counts_only_for_the_artist_it_was_ticked_for(
    browser, two_artists, lidarr, other
):
    page = browser.open("/missing/add")
    browser.post(
        page.one("form.add-albums")["action"],
        album=list(two_artists.values()),
        new_artist=list(two_artists),
        everything=other.mbid,
    )
    missing_page(browser)

    options = {
        row["artist"]["foreignArtistId"]: row["artist"]["addOptions"].get("monitor")
        for row in lidarr.added
    }
    assert options == {mbid: "all" if mbid == other.mbid else None for mbid in two_artists}


def test_everything_needs_an_album_by_that_artist(browser, two_artists, lidarr, band, other):
    page = browser.open("/missing/add")
    page = browser.post(
        page.one("form.add-albums")["action"],
        album=two_artists[band.mbid],
        new_artist=list(two_artists),
        everything=other.mbid,
    )

    assert "tick an album by them too" in page.one(".problem").get_text()
    # What was ticked stays.
    ticked = [box["value"] for box in page.all("[name=everything]") if box.has_attr("checked")]
    assert ticked == [other.mbid]
    assert lidarr.sent == []


def test_everything_is_not_dropped_silently(browser, two_new, lidarr, band):
    """The artist arrived in Lidarr after the pop-up was opened."""
    first, _ = two_new.values()
    page = browser.open("/missing/add")
    lidarr.add_artist(band)

    page = add_with_everything(browser, page, first)

    assert "can't have it get everything" in page.one(".problem").get_text()
    assert lidarr.sent == []


def test_everything_is_not_offered_for_artists_that_lidarr_has(browser, track_all, lidarr, band):
    lidarr.add_album(lidarr.add_artist(band), "Known", ["Lost"])
    track_all((band, ["Lost"]))

    assert browser.open("/missing/add").all("[name=everything]") == []


def test_an_album_that_was_not_sent_is_not_sent_with_another(browser, two_new, lidarr):
    first, second = two_new.values()
    lookup = f"GET /album/lookup?term=lidarr%3A{first}"
    page = browser.open("/missing/add")
    lidarr.errors[lookup] = Response(500)

    submit_ticked(browser, page, first, second)
    said = albums(missing_page(browser))

    assert "Nothing was sent" in said["One"]
    [added] = lidarr.added
    assert added["artist"]["addOptions"]["albumsToMonitor"] == [second]


def test_an_album_that_lidarr_was_told_of_is_not_called_unsent(browser, two_new, lidarr):
    first, second = two_new.values()
    page = browser.open("/missing/add")
    lidarr.errors[f"GET /album/lookup?term=lidarr%3A{second}"] = Response(500)

    submit_ticked(browser, page, first, second)
    said = albums(missing_page(browser))

    assert "Requested" in said["One"]
    assert "told of it along with its artist" in said["Two"]
    assert "Nothing was sent" not in said["Two"]


def test_an_album_that_lidarr_adds_itself_just_before_is_fine(browser, two_new, lidarr):
    first, second = two_new.values()
    answer = lidarr.handle

    def handle(request):
        """Lidarr is done with the new artist right after the lookup of the second album."""
        response = answer(request)
        if "lookup" in request.path and second in request.query["term"]:
            album = lidarr.add_album(lidarr.artists[0], "Second", ["Two"], monitored=True)
            album.mbid = second
            lidarr.errors["POST /album"] = Response(400)
        return response

    page = browser.open("/missing/add")
    lidarr.handle = handle
    submit_ticked(browser, page, first, second)

    assert "Requested" in albums(missing_page(browser))["Two"]


def test_an_album_that_arrived_in_lidarr_meanwhile_is_not_added_twice(
    browser, track_all, lidarr, musicbrainz, band
):
    mbid = musicbrainz.add_album(band, "Garage", ["Lost"])
    track_all((band, ["Lost"]))
    page = confirmation(browser, "Lost")
    lidarr.add_album(lidarr.add_artist(band), "Garage", []).mbid = mbid

    browser.submit(page, ADD_ONE)

    assert lidarr.added == []
    wait_for_searches(lidarr, [["Garage"]])


def test_an_album_whose_edition_in_lidarr_lacks_the_song_is_known_to_be_there(
    track_all, lidarr, musicbrainz, band
):
    mbid = musicbrainz.add_album(band, "Garage", ["Lost"])
    lidarr.add_album(lidarr.add_artist(band), "Garage", ["Other"], monitored=True).mbid = mbid

    page = track_all((band, ["Lost"]))

    assert albums(page) == {"Lost": "Lidarr is already set to get Garage In Lidarr"}


@pytest.mark.parametrize("problem", ["unknown", "another artist", "no folder", "refused"])
def test_an_album_that_can_not_be_added(
    browser, track_all, lidarr, musicbrainz, band, other, problem
):
    mbid = musicbrainz.add_album(band, "Garage", ["Lost"])
    if problem != "unknown":
        lidarr.can_find(other if problem == "another artist" else band, mbid, "Garage")
    if problem == "no folder":
        lidarr.folders[0]["defaultQualityProfileId"] = 0
    if problem == "refused":
        lidarr.errors["POST /album"] = Response(400)
    track_all((band, ["Lost"]))

    page = add(browser, "Lost")

    if problem == "refused":
        assert "didn't confirm the request" in albums(missing_page(browser))["Lost"]
        assert "Add album" in albums(missing_page(browser))["Lost"]
        return
    assert "Nothing was sent" in page.text
    assert ("root folder" if problem == "no folder" else "can't find") in page.text
    assert lidarr.sent == []


@pytest.mark.parametrize(
    ("options", "is_sent"),
    [
        ({"monitor": "all"}, True),
        ({"monitor": "all", "albumsToMonitor": ["another"]}, False),
        ({"monitor": "missing"}, False),
    ],
)
def test_an_album_need_not_wait_if_lidarr_gets_everything(
    browser, track_all, lidarr, band, options, is_sent
):
    artist = lidarr.add_artist(band)
    lidarr.add_album(artist, "Garage", ["Lost"])
    track_all((band, ["Lost"]))
    artist.is_new, artist.add_options = True, options

    add(browser, "Lost")

    assert bool(lidarr.sent) == is_sent


@pytest.mark.parametrize("listed", [True, False])
def test_an_album_waits_until_lidarr_has_added_its_artist(
    browser, track_all, lidarr, musicbrainz, band, listed
):
    # Lidarr would drop it when it is done with the artist.
    artist = lidarr.add_artist(band)
    if listed:
        lidarr.add_album(artist, "Garage", ["Lost"])
    else:
        lidarr.can_find(band, musicbrainz.add_album(band, "Garage", ["Lost"]), "Garage")
    track_all((band, ["Lost"]))
    artist.is_new = True

    page = add(browser, "Lost")

    assert "Lidarr is still adding this artist" in page.text
    assert "Nothing was sent" in page.text
    assert lidarr.sent == []

    artist.is_new = False
    add(browser, "Lost")
    assert lidarr.monitored == ["Garage"]


def test_an_artist_removed_from_lidarr_meanwhile_is_not_added_unannounced(
    browser, track_all, lidarr, musicbrainz, band
):
    lidarr.add_artist(band)
    mbid = musicbrainz.add_album(band, "Garage", ["Lost"])
    lidarr.can_find(band, mbid, "Garage")
    track_all((band, ["Lost"]))
    page = confirmation(browser, "Lost")
    lidarr.artists.clear()

    answer = browser.submit(page, ADD_ONE)

    assert "doesn't have Sample Band any more, so nothing was sent" in answer.text
    missing_page(browser)
    # The page from before still doesn't say that the artist is new.
    assert "nothing was sent" in browser.submit(page, ADD_ONE).text
    assert lidarr.sent == []

    assert "· new in Lidarr" in confirmation(browser, "Lost").text
    add(browser, "Lost")
    assert len(lidarr.added) == 1


def test_an_album_that_lidarr_can_not_find_makes_way_for_the_original(
    browser, track_all, lidarr, musicbrainz, band, singer
):
    lidarr.add_album(lidarr.add_artist(singer), "The Original", ["Lost"])
    musicbrainz.add_album(band, "Our Covers", ["Lost"])
    track_all((band, [LOST]))

    assert "can't find this album" in add(browser, "Lost").text

    assert "On The Original by First Singer" in albums(missing_page(browser))["Lost"]


# Asking MusicBrainz


def test_musicbrainz_is_asked_only_about_what_lidarr_does_not_list(
    track_all, lidarr, musicbrainz, band
):
    lidarr.add_album(lidarr.add_artist(band), "Listed", ["One"])

    track_all((band, ["One", "Two"]))

    assert musicbrainz.searched == ["Two"]


def test_it_is_never_asked_while_lidarr_is_off(browser, track_all, lidarr, musicbrainz, band):
    track_all((band, ["Lost"]), connected=False)
    assert musicbrainz.requests == []

    connect_lidarr(browser, lidarr)
    missing_page(browser)
    browser.submit(browser.open(LIDARR_MODE), "Save", mode="off")
    asked = len(musicbrainz.requests)
    check_now(browser)
    page = missing_page(browser)

    assert len(musicbrainz.requests) == asked
    assert page.all(".no-album") == []


def test_its_answer_is_kept_for_a_week(browser, track_all, musicbrainz, band, clock):
    track_all((band, ["Lost"]))
    asked = len(musicbrainz.requests)
    check_now(browser)
    missing_page(browser)
    assert len(musicbrainz.requests) == asked

    musicbrainz.add_album(band, "New", ["Lost"])
    clock.advance(days=8)
    page = let_time_pass(browser, "/missing", lambda page: "On New" in page.text)

    assert "Add album" in albums(page)["Lost"]


def test_there_is_at_least_a_second_between_requests(browser, track_all, musicbrainz, band, clock):
    moments = []
    answer = musicbrainz.handle

    def note(request):
        moments.append(clock.moment)
        return answer(request)

    musicbrainz.handle = note
    musicbrainz.add_album(band, "Garage", ["One", "Two"])

    track_all((band, ["One", "Two", "Three"]))

    assert len(moments) >= 6
    gaps = [later - earlier for earlier, later in pairwise(moments)]
    assert min(gaps) >= timedelta(seconds=1)


def test_a_musicbrainz_that_is_mostly_busy_still_answers(track_all, musicbrainz, band):
    musicbrainz.add_album(band, "Garage", ["Lost"])
    answer, answered = musicbrainz.handle, []

    def handle(request):
        """Four of five requests are turned away."""
        if len(musicbrainz.requests) % 5:
            return Response(503)
        answered.append(request.raw_query)
        return answer(request)

    musicbrainz.handle = handle

    page = track_all((band, ["Lost"]))

    assert "On Garage" in albums(page)["Lost"]
    assert page.all("#search-trouble") == []
    assert len(answered) == len(set(answered))  # What it answered isn't asked for again.


def test_slow_progress_is_no_trouble(browser, track_all, musicbrainz, setlistfm, band, clock):
    """It answers one of 35 requests, and a song takes three answers here."""
    musicbrainz.add_album(band, "Garage", ["Lost"], about="live, 2011-07-04")
    answer = musicbrainz.handle
    musicbrainz.handle = lambda request: (
        Response(503) if len(musicbrainz.requests) % 35 else answer(request)
    )
    track_all((band, []))
    setlistfm.add_show(band, "2026-06-02", ["Lost"])
    check_now(browser)

    def is_found(page) -> bool:
        assert page.all("#search-trouble") == []
        clock.advance(seconds=3)
        return "On Garage" in albums(page).get("Lost", "")

    browser.wait_for("/missing", is_found)
    assert len(musicbrainz.requests) > 60


def test_the_user_is_told_if_it_stays_busy(browser, track_all, musicbrainz, setlistfm, band, clock):
    musicbrainz.add_album(band, "Garage", ["Lost"])
    musicbrainz.busy = 1000

    def told(page) -> bool:
        clock.advance(seconds=3)
        return bool(page.all("#search-trouble"))

    track_all((band, []))
    setlistfm.add_show(band, "2026-06-02", ["Lost"])
    check_now(browser)
    page = browser.wait_for("/missing", told)
    assert "too busy" in page.one("#search-trouble").get_text()
    asked = len(musicbrainz.requests)
    missing_page(browser)
    assert len(musicbrainz.requests) <= asked + 2  # It gets more time then.

    musicbrainz.busy = 0
    clock.advance(minutes=2)
    assert "On Garage" in albums(missing_page(browser))["Lost"]


def test_a_song_that_never_gets_an_answer_does_not_hold_up_the_others(
    browser, track_all, musicbrainz, setlistfm, band, clock
):
    musicbrainz.add_album(band, "Garage", ["Good"])
    answer = musicbrainz.handle
    musicbrainz.handle = lambda request: (
        Response(503) if "Bad" in request.query["query"] else answer(request)
    )
    track_all((band, []))
    setlistfm.add_show(band, "2026-06-02", ["Bad", "Good"])
    check_now(browser)

    def is_found(page) -> bool:
        clock.advance(seconds=5)
        return "On Garage" in albums(page).get("Good", "")

    browser.wait_for("/missing", is_found)


def test_an_answer_that_makes_no_sense_is_not_used_again(
    browser, track_all, musicbrainz, band, clock
):
    musicbrainz.add_album(band, "Garage", ["Lost"])
    answer = musicbrainz.handle
    musicbrainz.handle = lambda request: Response.json({"recordings": [{}]})
    track_all((band, ["Lost"]))

    musicbrainz.handle = answer
    clock.advance(minutes=16)

    assert "On Garage" in albums(missing_page(browser))["Lost"]


def test_everything_else_goes_on_while_it_is_busy(
    browser, track_all, lidarr, musicbrainz, plex, setlistfm, band, other
):
    track_all((band, []))
    musicbrainz.busy = 1000
    setlistfm.add_show(other, "2026-06-01", ["Lost"])
    track(browser, other)
    let_time_pass(browser, "/missing", lambda _: musicbrainz.requests)

    plex.add_track(other, "Lost")

    assert "In your library" in marks(rebuild(browser, other)).values()


def test_a_rebuild_does_not_wait_for_the_next_request(
    browser, track_all, musicbrainz, setlistfm, band, other
):
    track_all((band, []), (other, ["Own"]))
    musicbrainz.requests.clear()
    setlistfm.add_show(band, "2026-06-02", [f"Lost {number}" for number in range(9)])
    check_now(browser)
    let_time_pass(browser, "/missing", lambda _: musicbrainz.requests)

    # The clock stands still from here on, so MusicBrainz can't be asked again.
    page = browser.submit(browser.open(f"/artists/{other.mbid}"), "Rebuild")

    browser.wait_for(page.path, lambda page: not is_building(page))
    assert "Tourtape is asking Lidarr and MusicBrainz" in browser.open("/missing").text


def test_it_is_told_where_to_complain(track_all, musicbrainz, band):
    track_all((band, ["Lost"]))

    agents = {request.headers["user-agent"] for request in musicbrainz.requests}
    assert agents == {f"Tourtape/{__version__} ( https://github.com/sephirothx/tourtape )"}


def test_no_other_song_is_asked_about_while_it_refuses_everything(
    browser, track_all, musicbrainz, band, clock
):
    musicbrainz.add_album(band, "Garage", ["One", "Two", "Three"])
    answer = musicbrainz.handle
    musicbrainz.handle = lambda request: Response(403)

    page = track_all((band, ["One", "Two", "Three"]))

    assert "error 403" in page.one("#search-trouble").get_text()
    assert len(musicbrainz.requests) == 1

    musicbrainz.handle = answer
    clock.advance(minutes=20)
    page = missing_page(browser)
    assert all("Garage" in offer for offer in albums(page).values())


def test_trouble_with_musicbrainz_does_not_stop_lidarr(
    browser, track_all, lidarr, musicbrainz, band, other, clock
):
    musicbrainz.outage = "down"
    lidarr.add_album(lidarr.add_artist(band), "Listed", ["One"])

    page = track_all((other, ["Lost"]), (band, ["One"]))

    assert "On Listed Add album" in albums(page)["One"]
    assert "can't reach MusicBrainz" in page.one("#search-trouble").get_text()
    assert page.all(".no-album") == []  # It isn't known yet.
    assert "Failed" not in activity(check_now(browser))[0]

    musicbrainz.outage = None
    musicbrainz.add_album(other, "Found", ["Lost"])
    clock.advance(minutes=20)
    page = let_time_pass(browser, "/missing", lambda page: "On Found" in page.text)
    assert missing_page(browser).all("#search-trouble") == []


def test_an_answer_that_makes_no_sense_stops_only_that_song(track_all, musicbrainz, band):
    answer = musicbrainz.handle

    def handle(request):
        if '"Odd"' in request.query["query"]:
            return Response.json({"recordings": [{"title": 5, "releases": 7}]})
        if '"Refused"' in request.query["query"]:
            return Response.json({}, 400)
        return answer(request)

    musicbrainz.handle = handle
    musicbrainz.add_album(band, "Garage", ["Lost"])

    page = track_all((band, ["Odd", "Refused", "Lost"]))

    assert "On Garage" in albums(page)["Lost"]
    assert page.all("#search-trouble") == []
    assert "doesn't understand the answer of MusicBrainz. It is asked again" in said(page, "Odd")
    assert "error 400" in said(page, "Refused")


def test_nothing_more_is_asked_once_lidarr_is_turned_off(
    browser, track_all, lidarr, musicbrainz, band
):
    turned = []
    answer = musicbrainz.handle

    def handle(request):
        if not turned:
            turned.append(browser.submit(browser.open(LIDARR_MODE), "Save", mode="off"))
        return answer(request)

    musicbrainz.handle = handle
    track_all((band, ["One", "Two"]), connected=False)
    connect_lidarr(browser, lidarr)
    browser.wait_for("/missing", lambda _: turned)
    check_now(browser)
    missing_page(browser)

    assert len(musicbrainz.requests) == 1


def test_an_answer_that_has_expired_is_asked_for_again_by_itself(
    browser, track_all, musicbrainz, band, clock
):
    track_all((band, ["Lost"]))
    # Otherwise a check would look again anyway.
    browser.submit(browser.open("/settings/schedule"), "Save", checks="off")
    musicbrainz.add_album(band, "New", ["Lost"])

    clock.advance(days=6, hours=23, minutes=30)
    assert "No album by" in said(missing_page(browser))
    asked = len(musicbrainz.requests)
    clock.advance(minutes=31)

    browser.wait_for("/missing", lambda _: len(musicbrainz.requests) > asked)


# What To do says


def test_to_do_says_why_there_is_no_album(track_all, band):
    page = track_all((band, ["Lost", song("Tune", cover="First Singer")]))

    assert "No album by Sample Band with this song was found." in said(page)
    assert "setlist.fm doesn't say whose" in said(page)
    assert "No album by Sample Band or First Singer with this song" in said(page, "Tune")
    assert "First Singer cover" in said(page, "Tune")


def test_to_do_asks_who_an_unclear_original_artist_is(browser, track_all, lidarr, plex, band):
    first, second = plex.add_artist("First Singer"), plex.add_artist("First Singer")
    plex.add_track(first, "Lost", album="Early")
    plex.add_track(second, "Other", album="Later")
    lidarr.add_album(lidarr.add_artist(second), "The Original", ["Lost"])
    page = track_all((band, [NAMED]))
    assert "setlist.fm doesn't say exactly who First Singer is" in said(page)
    [row] = page.all(".missing-song")
    buttons = [" ".join(b.get_text(" ").split()) for b in row.select(".original-artist button")]
    assert buttons == [
        "First Singer 1 album: Early",
        "First Singer 1 album: Later",
        "None of these",
    ]

    page = browser.submit(page, buttons[1])

    assert page.path == "/missing"
    # Back to its row, as the question is folded away.
    assert browser.pages[-2].response.headers["location"] == f"/missing#{row['id']}"
    built_page(browser, band)
    page = missing_page(browser)
    assert "You chose who First Singer is" in said(page)
    assert "On The Original by First Singer" in albums(page)["Lost"]

    page = browser.submit(page, buttons[0])
    built_page(browser, band)
    assert missing_page(browser).all(".missing-song") == []


# What the page says about a song


def test_a_song_whose_lookup_failed_is_not_said_to_have_no_album(track_all, musicbrainz, band):
    answer = musicbrainz.handle

    def handle(request):
        if '"Odd' in request.query["query"]:
            return Response.json({"unexpected": True})
        return answer(request)

    musicbrainz.handle = handle

    page = track_all((band, ["Odd One", "Odd Two", "Unknown"]))

    assert "It is asked again later" in said(page, "Odd One")
    assert "No album found" not in said(page, "Odd One")
    assert "No album found" in said(page, "Unknown")


def test_the_button_of_an_old_page_leads_back_to_the_list(browser, track_all, lidarr, band):
    lidarr.add_album(lidarr.add_artist(band), "Sample Album", ["One", "Two"])
    page = track_all((band, ["One", "Two"]))
    link = add_link(page.all(".missing-song")[0])["href"]

    browser.submit(page, "Ignore One")

    assert browser.open(link).path == "/missing"
    assert list(albums(browser.open("/missing"))) == ["Two"]
