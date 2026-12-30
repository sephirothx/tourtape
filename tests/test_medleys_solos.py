"""Medleys, solos and jams: what counts as a song of a tour."""

import contextlib
import sqlite3
from unicodedata import normalize

import pytest

from tests.fakes.setlistfm import song
from tests.steps import (
    albums,
    built_page,
    connect_plex,
    enter_key,
    let_time_pass,
    marks,
    played,
    rebuild,
    state,
    track,
)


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


def shares(page) -> dict[str, str]:
    return {
        row.select_one(".song").get_text(strip=True): row.select_one(".share").get_text(strip=True)
        for row in page.all(".sheet li")
    }


# Medleys


def test_a_medley_counts_as_its_songs(build, plex, setlistfm, band):
    for title in ("One", "Three", "Two"):
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", ["Opener", "One / Two / Three"], ["Four / Five"])

    page = build()

    assert played(page, "main") == ["Opener", "One", "Two", "Three"]
    assert played(page, "encore") == ["Four", "Five"]
    assert marks(page) == {
        "Opener": "Missing",
        "One": "In your library",
        "Two": "In your library",
        "Three": "In your library",
        "Four": "Missing",
        "Five": "Missing",
    }
    assert plex.playlists[0].songs == ["One", "Two", "Three"]


def test_a_song_in_a_medley_and_outside_it_counts_once(build, plex, setlistfm, band):
    for title in ("One", "Two", "Three"):
        plex.add_track(band, title)
    setlistfm.add_show(band, "2026-06-01", ["One / Two", "Three", "One"])
    setlistfm.add_show(band, "2026-06-02", ["One", "Two", "Three"])

    page = build()

    assert played(page, "main") == ["One", "Two", "Three"]
    assert set(shares(page).values()) == {"100%"}
    assert plex.playlists[0].songs == ["One", "Two", "Three"]


def test_a_song_of_a_medley_is_the_same_song_as_outside_it_whoever_wrote_it(build, setlistfm, band):
    # setlist.fm names one original artist for a whole medley, or none.
    setlistfm.add_show(
        band, "2026-06-01", [song("Own / Borrowed", cover="Old Band"), "Second / Tribute"]
    )
    setlistfm.add_show(band, "2026-06-02", ["Own", song("Borrowed", cover="Old Band"), "Second"])
    setlistfm.add_show(
        band, "2026-06-03", ["Own", song("Tribute", cover="Other Band"), song("Only / Here")]
    )
    setlistfm.add_show(band, "2026-06-04", [song("Rare / Only", cover="Old Band")])

    page = build()

    rows = [" ".join(row.get_text(" ").split()) for row in page.all(".sheet li")]
    by = {title: [row for row in rows if title in row] for title in ("Own", "Borrowed", "Tribute")}
    assert all(len(found) == 1 for found in by.values())
    assert "cover" not in by["Own"][0]
    assert "Old Band cover" in by["Borrowed"][0]
    assert "Other Band cover" in by["Tribute"][0]
    assert [row for row in rows if "Rare" in row and "Old Band cover" in row]


def test_only_a_slash_between_spaces_divides_songs(build, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["Left/Right", "One /", "Two / / Three", "/ Four", "/"])

    page = build()

    assert played(page, "main") == ["Left/Right", "One", "Two", "Three", "Four"]


def test_the_place_of_a_song_counts_the_songs_of_medleys(build, setlistfm, band):
    # If the medley took a single place, "Late" would come before "Mid".
    setlistfm.add_show(band, "2026-06-01", ["A / B / C / Late", "Mid"])
    setlistfm.add_show(band, "2026-06-02", ["A", "B", "Mid", "C", "Late"])

    assert played(build(), "main") == ["A", "B", "C", "Mid", "Late"]


# Solos and jams


def test_solos_and_jams_are_left_out(build, plex, setlistfm, band):
    not_songs = [
        "Drum Solo",
        "guitar solo",
        "Bass & Drum Solo",
        "Bass/Drum Solo",
        "Pedal Steel Guitar Solo",
        "Bass, Drums and Guitar Solo",
        "Guitar Solo / Drum Solo",
        "Drum Solo and Jam",
        "Acoustic Guitar Solo",
        "Drums Solo #2",
        "Guitar Solos",
        "Keyboard Solo 1",
        "Sax-Solo",
        "Drumsolo",
        "Vocal Improvisation",
        "Neil\u2019s Drum Solo",
        "Drum Solo (Neil Sample)",
        "Drum Solo by Neil Sample",
        "Neil Sample Drum Solo",
        "Neil Guitar Solo",
        "Neil - Guitar Solo",
        "Guitar Solo - Neil Sample",
        "Guitar Solo \u2013 Neil",
        "Old Whale Drum Solo",
        "Extended Drum Solo",
        "Drum Solo Part 2",
        "Drum Solo, Pt. 2",
        "Drum Solo [Neil Sample]",
        "Drum Solo!",
        "Keytar Solo",
        "The Edge Guitar Solo",
        "Drum Solo Blues",
        "Drum Solo by the River",
        "Drum Solo - A Song About Nothing at All",
        "This Is Not a Drum Solo",
        "Old Whale with Drum Solo",
        "Old Whale (Drum Solo)",
        "Old Whale [Drum] (Solo)",
        "Old Whale (Drum Solo with Neil)",
        "Drum Solo (incl. Bass Solo)",
        "Jam (with Drum Solo)",
        "Old Whale / The Edge Guitar Solo / Drum Solo",
        "Jam",
        "Jam 2",
        "Band Jam",
        "Jam Session",
        "Improvisation",
        "Improv",
    ]
    setlistfm.add_show(
        band, "2026-06-01", ["Opener", *not_songs, "Closer", song("Bass Solo Blues", cover="X")]
    )

    page = build()

    assert marks(page) == {"Opener": "Missing", "Old Whale": "Missing", "Closer": "Missing"}
    assert "0 of 3 songs" in page.text


def test_songs_that_only_contain_such_a_word_are_kept(build, setlistfm, band):
    songs = [
        "Solo",
        "Solo Flight",
        "Han Solo",
        "Space Jam",
        "Funky Jam",
        "Traffic Jam",
        "Jamming",
        "Jams",
        "The Jam",
        "Jam Master Sample",
        "Jam (Everybody Up)",
        "Jam (feat. Sam Sample)",
        "Improvisation on a Theme",
        "Drums",
        "Guitar Man",
        "Neil Guitar Jam",
        "Solo Jam",
        "Jam!",
        "Solo Piano",
        "Drums for a Solo",
        "Conundrum Solo",
        "Guitar Soloist",
    ]
    setlistfm.add_show(
        band, "2026-06-01", [*songs, song("Jam", cover="Pop Star"), "Slow / Jam Tonight"]
    )

    page = build()

    assert played(page, "main") == [*songs, "Jam", "Slow", "Jam Tonight"]


def test_a_jam_and_a_cover_with_that_title_are_told_apart(build, plex, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Jam", song("Two / Jam", cover="Old Band")])
    assert set(marks(build())) == {"One", "Two"}


def test_a_cover_called_jam_is_marked_even_if_there_were_jams(build, plex, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Jam"])
    setlistfm.add_show(band, "2026-06-02", ["One", song("Jam", cover="Pop Star")])

    assert marks(build()) == {"One": "Missing", "Jam": "Missing"}


def test_an_odd_long_title_does_not_hold_up_the_reading(build, setlistfm, band):
    odd = ["steel guitar " * 40 + "x", "a's " * 200 + "x", "drum solo and " * 60 + "x"]
    odd += ["jam and drum solo " * 40 + "x"]
    setlistfm.add_show(band, "2026-06-01", odd)

    # Those with a drum solo aren't songs.
    assert played(build(), "main") == [title.strip() for title in odd[:2]]


def test_the_typical_set_is_as_long_as_a_show_without_its_solos(build, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["A", "Drum Solo", "Jam", "B"], ["Guitar Solo"])
    setlistfm.add_show(band, "2026-06-02", ["A / Drum Solo / B", "Jam", "Rare"])
    setlistfm.add_show(band, "2026-06-03", ["Bass Solo", "A", "Rarer"])

    page = build()

    assert played(page, "main") == ["A", "B"]
    assert played(page, "other") == ["Rarer", "Rare"]


def test_shows_with_nothing_but_solos_are_ignored(build, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One"])
    setlistfm.add_show(band, "2026-06-02", ["Drum Solo / Jam"])
    setlistfm.add_show(band, "2026-06-03", ["Guitar Solo"], tour="Next Tour")

    page = build()

    assert "Sample Tour , 1 June 2026" in page.text
    assert "Based on 1 show " in page.text


def test_a_show_with_only_jams_is_ignored_even_if_marked_as_a_cover(build, setlistfm, band):
    setlistfm.add_show(band, "2026-06-01", ["One", "Jam"])
    setlistfm.add_show(band, "2026-06-02", [song("Jam / Drum Solo", cover="Old Band")])

    page = build()

    assert "Based on 1 show " in page.text
    assert marks(page) == {"One": "Missing"}


def test_a_solo_that_the_library_has_is_a_song(browser, build, plex, setlistfm, band):
    other = plex.add_artist("Other Band")
    plex.add_track(band, "One")
    plex.add_track(band, "Drum Solo")
    plex.add_track(band, "bass solo")
    plex.add_track(band, "Jam (Live)")
    plex.add_track(other, "Guitar Solo")
    solos = ["Drum Solo", "Bass Solo", "Jam", "Guitar Solo"]
    setlistfm.add_show(band, "2026-06-01", ["One", *solos])

    page = until_played(browser, build(), ["One", "Drum Solo"])

    built_page(browser, band)
    assert marks(page) == {"One": "In your library", "Drum Solo": "In your library"}
    assert plex.playlists[0].songs == ["One", "Drum Solo"]


def test_a_title_with_a_solo_is_matched_only_exactly(browser, build, plex, setlistfm, band):
    title = "The Edge Guitar Solo"
    plex.add_track(band, "One")
    plex.add_track(band, title.upper(), album="Studio")
    setlistfm.add_show(band, "2026-06-01", ["One", title])
    assert marks(build()) == {"One": "In your library"}
    assert "Edge" not in browser.open("/missing").text

    plex.add_track(band, title, album="On Stage", subformats=("Live",))
    until_played(browser, rebuild(browser, band), ["One", title])

    assert albums(built_page(browser, band)) == {"One": "Sample Album", title: "On Stage"}


def test_a_solo_is_no_version_of_the_song_around_it(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One")
    plex.add_track(band, "Old Whale (Drum Solo)")
    setlistfm.add_show(band, "2026-06-01", ["One", "Old Whale"])

    assert marks(build()) == {"One": "In your library", "Old Whale": "Missing"}


@pytest.mark.parametrize(
    "extra",
    [
        "(incl. Drum Solo)",
        "[Including Drum Solo]",
        "(inc. Drum Solo)",
        "(with Drum Solo)",
        "(w/ Drum Solo)",
        "(Live, incl. Drum Solo)",
        "(feat. Sam on Guitar Solo)",
    ],
)
def test_a_track_that_includes_a_solo_is_the_song(build, plex, setlistfm, band, extra):
    plex.add_track(band, f"Old Whale {extra}")
    setlistfm.add_show(band, "2026-06-01", ["Old Whale"])

    assert marks(build()) == {"Old Whale": "In your library"}


def test_a_song_played_with_a_solo_in_it_is_a_song(build, plex, setlistfm, band):
    plex.add_track(band, "Old Whale")
    setlistfm.add_show(band, "2026-06-01", ["Old Whale (incl. Drum Solo)"])

    assert marks(build()) == {"Old Whale (incl. Drum Solo)": "In your library"}


@pytest.mark.parametrize("other", ["(My Subtitle)", "(Extended)", "(with Drum Solo)"])
@pytest.mark.parametrize("played_as", ["Old Whale", "Old Whale (feat. Sam on Bass Solo)"])
def test_an_included_solo_does_not_make_it_another_song(
    build, plex, setlistfm, band, other, played_as
):
    plex.add_track(band, f"Old Whale {other}")
    plex.add_track(band, "Old Whale (incl. Drum Solo)")
    setlistfm.add_show(band, "2026-06-01", [played_as])

    assert marks(build()) == {played_as: "In your library"}


@pytest.mark.parametrize("extra", ["(Live, incl. Drum Solo)", "(incl. Drum Solo, Live)"])
def test_a_live_track_that_includes_a_solo_is_still_live(build, plex, setlistfm, band, extra):
    plex.add_track(band, f"Old Whale {extra}", album="First", released="1990-01-01")
    plex.add_track(band, "Old Whale (feat. Sam)", album="Second", released="2001-05-01")
    setlistfm.add_show(band, "2026-06-01", ["Old Whale"])

    assert albums(build()) == {"Old Whale": "Second"}


def test_a_part_with_a_solo_in_it_is_still_that_part(build, plex, setlistfm, band):
    plex.add_track(band, "Old Whale (incl. Drum Solo, Part 2)")
    setlistfm.add_show(band, "2026-06-01", ["Old Whale", "Old Whale (Part 2)"])

    assert marks(build()) == {"Old Whale": "Missing", "Old Whale (Part 2)": "In your library"}


def test_an_exact_title_can_be_written_in_two_ways(browser, build, plex, setlistfm, band):
    """An accent is a part of its letter in one, and a character of its own in the other."""
    title = "José Guitar Solo"
    plex.add_track(band, "One")
    plex.add_track(band, normalize("NFD", title))
    setlistfm.add_show(band, "2026-06-01", ["One", normalize("NFC", title)])

    until_played(browser, build(), ["One", title])
    built_page(browser, band)

    assert len(plex.playlists[0].songs) == 2


def test_a_solo_follows_the_library(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["Drum Solo / One"])
    page = build()
    assert played(page, "main") == ["One"]

    solo = plex.add_track(band, "Drum Solo")
    until_played(browser, rebuild(browser, band), ["Drum Solo", "One"])
    built_page(browser, band)
    [playlist] = plex.playlists
    assert playlist.songs == ["Drum Solo", "One"]

    plex.remove_track(solo)
    until_played(browser, rebuild(browser, band), ["One"])
    built_page(browser, band)
    assert playlist.songs == ["One"]


def test_a_solo_that_left_the_library_is_not_missing(browser, build, plex, setlistfm, band):
    plex.add_track(band, "One")
    solo = plex.add_track(band, "Drum Solo")
    setlistfm.add_show(band, "2026-06-01", ["One", "Drum Solo"])
    until_played(browser, build(), ["One", "Drum Solo"])
    built_page(browser, band)

    plex.remove_track(solo)
    setlistfm.outage = "down"  # So its shows can't be read again yet.
    page = rebuild(browser, band)

    assert "Missing" not in marks(page).values()
    assert "1 of 1 songs is in your library" in page.text


def test_solos_medleys_and_covers_in_one_show(browser, build, plex, setlistfm, band):
    medley = song("Tune / Own Song / Bass Solo", cover="The Original")
    original = plex.add_artist("The Original", medley["cover"]["mbid"])
    # Their solo and their song with the title of an own one don't count, but the cover does.
    for title in ("Tune (Remastered)", "Own Song", "Guitar Solo"):
        plex.add_track(original, title, album="Original Album")
    plex.add_track(band, "Drum Solo", album="Studio")
    for title in ("Bass Solo (Live)", "Bass Solo - Live", "BASS SOLO"):  # Not the exact title.
        plex.add_track(band, title, album="Studio")
    setlistfm.add_show(band, "2026-06-01", ["Own Song"])
    setlistfm.add_show(band, "2026-06-02", ["Drum Solo", medley, "Guitar Solo"])
    setlistfm.add_show(band, "2026-06-03", ["Drum Solo", medley, "Guitar Solo"])

    until_played(browser, build(), ["Drum Solo", "Tune", "Own Song"])
    page = built_page(browser, band)

    assert albums(page) == {"Drum Solo": "Studio", "Tune": "Original Album", "Own Song": None}
    assert plex.playlists[0].songs == ["Drum Solo", "Tune (Remastered)"]


def test_reading_shows_while_plex_is_away_decides_nothing_for_good(
    browser, build, plex, setlistfm, band, clock
):
    plex.add_track(band, "Drum Solo")
    setlistfm.add_show(band, "2026-06-01", ["One", "Drum Solo"])
    until_played(browser, build(), ["One", "Drum Solo"])
    built_page(browser, band)

    # A solo that is known to be in the library stays, and a new one waits for Plex.
    plex.add_track(band, "Bass Solo")
    plex.maintenance = True
    setlistfm.add_show(band, "2026-06-02", ["One", "Drum Solo", "Bass Solo"])
    setlistfm.add_show(band, "2026-06-03", ["One", "Drum Solo", "Bass Solo"])
    page = browser.submit(browser.open(f"/artists/{band.mbid}"), "Stop tracking")
    browser.submit(page, "Track Sample Band")
    page = let_time_pass(browser, page.path, lambda page: "Based on 3 shows" in page.text)
    assert played(page, "main") == ["One", "Drum Solo"]
    browser.wait_for(page.path, lambda page: page.all(".problem"))

    plex.maintenance = False
    clock.advance(minutes=16)
    until_played(browser, page, ["One", "Drum Solo", "Bass Solo"])


def test_a_rebuild_does_not_ask_setlistfm_about_solos_that_stay_as_they_are(
    browser, build, plex, setlistfm, band, clock
):
    plex.add_track(band, "Drum Solo")
    setlistfm.add_show(band, "2026-06-01", ["One", "Drum Solo", "Jam"])
    until_played(browser, build(), ["One", "Drum Solo"])
    built_page(browser, band)
    asked = len(setlistfm.requests)

    page = rebuild(browser, band)
    for _ in range(4):  # Longer than the pause between two requests.
        clock.advance(seconds=0.5)
        page = browser.open(page.path)

    assert state(page) == "On tour"
    assert len(setlistfm.requests) == asked


def test_a_tour_from_before_these_rules_is_worked_out_again(
    browser, tourtape, build, setlistfm, band
):
    setlistfm.add_show(band, "2026-06-01", ["One / Two", "Drum Solo"])
    page = build()
    tourtape.stop()
    # The data folder of the version before, which knew nothing about medleys and solos.
    database = sqlite3.connect(tourtape.data_dir / "tourtape.db")
    database.executescript("""
        DROP TABLE solos;
        DELETE FROM migrations WHERE name = '006-solos';
        DELETE FROM tour_songs WHERE title = 'Two';
        UPDATE tour_songs SET title = 'One / Two';
    """)
    database.close()

    tourtape.start()

    until_played(browser, browser.open(page.path), ["One", "Two"])


def test_a_tour_from_before_solos_were_told_by_a_part_of_the_title_changes_by_itself(
    browser, tourtape, build, plex, setlistfm, band
):
    tune = song("Tune", cover="The Original", by_name=True)
    setlistfm.add_show(band, "2026-06-01", ["One", "The Edge Guitar Solo", "Held Bass Solo", tune])
    for title in ("One", "Held Bass Solo"):
        plex.add_track(band, title)
    plex.add_track(plex.add_artist("The Original"), "Tune")
    page = until_played(browser, build(), ["One", "Held Bass Solo", "Tune"])
    built_page(browser, band)
    [playlist] = plex.playlists
    held = next(track for _, track in playlist.items if track.title == "Held Bass Solo")
    # The data folder of the version before, for which both were songs. It didn't look for names.
    tourtape.stop()
    with contextlib.closing(sqlite3.connect(tourtape.data_dir / "tourtape.db")) as database:
        database.executescript(f"""
            DROP TABLE original_artists;
            DELETE FROM migrations WHERE name = '032-original-artists';
            DELETE FROM solos;
            INSERT INTO tour_songs SELECT id, 99, 'The Edge Guitar Solo', NULL, NULL, 1, 0.4, 0, 1
                FROM tours;
            INSERT INTO matches (tour_id, title, original_artist, original_artist_mbid)
                SELECT id, 'The Edge Guitar Solo', '', '' FROM tours;
            UPDATE matches SET track_id = NULL, by_original_artist = 0 WHERE title = 'Tune';
            UPDATE matches SET track_id = '{held.key}' WHERE title = 'Held Bass Solo';
        """)
    playlist.items = [item for item in playlist.items if item[1].title != "Tune"]
    asked = len(plex.requests)

    tourtape.start()

    until_played(browser, page, ["One", "Held Bass Solo", "Tune"])
    assert set(marks(built_page(browser, band)).values()) == {"In your library"}
    assert playlist.songs == ["One", "Held Bass Solo", "Tune"]
    assert "Edge" not in browser.open("/missing").text
    # What was in the playlist stayed there meanwhile.
    assert not [r for r in plex.requests[asked:] if r.method == "DELETE"]


def until_played(browser, page, songs):
    return let_time_pass(browser, page.path, lambda page: played(page, "main") == songs)
