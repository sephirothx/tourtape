"""Which track of the library is chosen for a song, as seen in the playlist and on the page.

In the tables of titles, each track is on an album of its own, named after it. So the album on
the page tells which track was chosen, and all the titles of a table fit into one tour.
"""

import pytest

from tests.fakes.setlistfm import song
from tests.steps import albums, built_page, choose_look, connect_plex, enter_key, marks, track


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def play(browser, plex_tv, plex, setlistfm, band):
    """Plays the songs at one show, and returns the tour page once the playlist was built."""

    def run(*songs):
        setlistfm.add_show(band, "2026-06-01", songs)
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


@pytest.fixture
def play_titles(play, plex, band):
    """Plays the first title of each pair. The library holds the others, each on its own album."""

    def run(pairs):
        for _, held in pairs:
            for title in [held] if isinstance(held, str) else held:
                plex.add_track(band, title, album=f"On {title}")
        return albums(play(*(title for title, _ in pairs)))

    return run


# Titles


def test_titles_match_despite_differences_in_spelling(play_titles):
    pairs = [
        # Capitals and accents
        ("the long road", "The Long Road"),
        ("Cafe Noir", "Café Noir"),
        ("Été", "ETE"),
        ("Strom", "Strøm"),
        ("Lodz", "Łódź"),
        ("Daemon", "Dæmon"),
        ("Strasse", "Straße"),
        # Punctuation
        ("Dont Look", "Don’t Look"),  # noqa: RUF001
        ("Wait What", "Wait... What?"),
        ("TNT", "T.N.T."),
        ("Rock 'n' Rye", "Rock’n’Rye"),  # noqa: RUF001
        ("Don't Stop-Start", "Dont Stop Start"),
        # Kinds of hyphen
        ("Self-Made", "Self‐Made"),  # noqa: RUF001
        ("Well–Known", "Well-Known"),
        ("Good-bye", "Goodbye"),
        # "&" and "and"
        ("Salt & Pepper", "Salt and Pepper"),
        ("Bread And Butter", "Bread&Butter (Live)"),
        ("Moon (and Stars)", "Moon (& Stars)"),
        # Bracketed parts
        ("Satisfied", "(I Can't Be) Satisfied"),
        ("Night (And Day)", "Night"),
        ("Paper Boats", "Paper Boats [Remastered 2009]"),
        ("Glass", "Glass (Deluxe) [Live at Sample Hall]"),
        ("Harbour (By the Sea)", "Harbour (By The Sea) (2011 Remaster)"),
        # Guests
        ("Duet", "Duet (feat. Sample Guest)"),
        ("Trio", "Trio feat. Two Guests"),
        ("Quartet", "Quartet [ft. Three Guests] (Live)"),
        # Parts
        ("Suite, Pt. 1", "Suite (Part 1)"),
        ("Epic Part II", "Epic, Pt.II"),
        ("Saga (Part Two)", "Saga Pt Two"),
        ("Voyage, Pt. 3", "Voyage, Part 3 (Live)"),
        ("Journey, Pt. 2", "Journey (Live at Sample Hall, 1989, Part 2)"),
        ("Odyssey (Part 4)", "Odyssey feat. Sample Guest, Pt. 4"),
        ("Trilogy Part II", "Trilogy, Pt. 2"),
        ("Legend, Part 3", "Legend (Part Three)"),
        ("Opus Pt. IX: The End", "Opus, Part 9 - The End"),
        ("Fable, Pts. 1 & 2", "Fable (Parts I and II)"),
        ("Myth - Part 2", "Myth Pt. II (2011 Remaster)"),
        ("The Part I'll Play", "The Part Ill Play"),
        # Versions after a dash
        ("Lantern", "Lantern - 2011 Remaster"),
        ("Meadow", "Meadow – Remastered 2009"),
        ("Orchard", "Orchard - Live"),
        ("Desert", "Desert - Live 1989 - 2011 Remaster"),
        ("Island", "Island - Single Version"),
        ("Glacier", "Glacier feat. Sample Guest - Radio Edit"),
        ("Tundra, Part 2", "Tundra, Pt. II - 2011 Remaster (Bonus Track)"),
    ]

    assert play_titles(pairs) == {title: f"On {held}" for title, held in pairs}


def test_titles_that_are_not_in_latin_script_match(play_titles):
    pairs = [
        ("Группа звёзд", "ГРУППА ЗВЕЗД"),
        ("Ночь", "Ночь!"),
        ("Θάλασσα", "ΘΑΛΑΣΣΑ"),
        ("東京の夜", "東京の夜（ライブ）"),  # noqa: RUF001
        ("星・空", "星空"),
        ("がんばれ", "か\N{COMBINING KATAKANA-HIRAGANA VOICED SOUND MARK}んばれ"),
        ("서울의 밤", "서울의 밤 (Live)"),
        ("ความรัก", "ความรัก [Remastered]"),
        ("שלום", "(שלום)"),
        ("مدينة", "مدينة (Live)"),
    ]

    assert play_titles(pairs) == {title: f"On {held}" for title, held in pairs}


def test_titles_of_signs_only_match(play_titles):
    pairs = [("★", "★ (Remastered)"), ("???", "???"), ("(Untitled)", "Untitled")]

    assert play_titles(pairs) == {title: f"On {held}" for title, held in pairs}


def test_a_song_with_only_a_similar_title_is_missing(play_titles):
    pairs = [
        ("Word", "Words"),
        ("Tower (Part 1)", "Tower (Part 2)"),
        ("Tower, Pt. 3", "Tower"),
        ("Castle", "Castle feat. Sample Guest, Pt. 2"),
        ("Bridge", "Bridge (Live, Part 2)"),
        ("Gate", "Gate (Part A)"),
        ("Wall", "Wall (Part Eleven)"),
        ("Roof", "Roof (2nd Part)"),
        ("Stairs", "Stairs (First Movement)"),
        ("Window (Part 1)", "Window (Part 1, 2 & 3)"),
        ("Shine", "Shine (Part 1)"),
        ("River II", "River"),
        ("Mountain", "Mountain (II)"),
        ("Ending", "Ending (Reprise)"),
        ("Color (Blue)", "Color (Red)"),
        ("Happy", "(Un)Happy"),
        ("Spire, Part II", "Spire, Pt. 3"),
        ("Temple, Part 3", "Temple, Part I-II"),
        ("Cellar, Part 12", "Cellar, Part 1&2"),
        ("Attic", "Attic (1 and 2)"),
        ("Garage II", "Garage Part 2"),
        ("Porch", "Porch - Reprise"),
        ("Fence", "Fence - Part 2"),
        ("Field", "Field - Live, Part 2"),
        ("Barn", "Barn - The Long Way Home"),
        ("Creek", "Creek - Live and Let Go"),
        ("Pond", "Pond - Live in the Moment"),
        ("Valley", "Valley - Live at Last"),
        ("Canyon", "Canyon - Acoustic"),
        ("Prairie", "Prairie - Spanish Version"),
        ("Route 6'6", "Route 66"),
        ("Marsh", "Marsh - Long Live"),
        ("Ridge", "Ridge - My Version of You"),
        ("Cliff", "Cliff -Live"),
        ("Dune", "Dune - 1999"),
        ("Reef", "Reef - Live - Part 2"),
        ("Lake", "Lake - Live, The Long Way"),
        ("Six", "Six Ft. Under"),
        ("No Mean", "No Mean Feat of Arms"),
        ("1+1", "11"),
        ("Road 7.7", "Road 77"),
        ("!!!", "..."),
        ("(Untitled)", "(Unnamed)"),
        ("[Demo]", "(Live)"),
        ("Loud", "!!! (Loud)"),
        ("Rehearsal", "??? (Rehearsal)"),
        ("かき", "がき"),
        ("Мой", "Мои"),
        ("เสือ", "เสื่อ"),
    ]

    assert play_titles(pairs) == {title: None for title, _ in pairs}


def test_a_title_that_could_be_several_songs_is_missing(play_titles):
    pairs = [
        ("Flower", ["Flower (Rose)", "Flower (Lily)"]),
        ("Now-Here", ["Nowhere", "Now Here"]),
        ("So", ["Só", "Sò"]),
    ]

    assert play_titles(pairs) == {title: None for title, _ in pairs}


def test_the_kind_of_album_decides_between_spellings_of_a_title(play, plex, band):
    titles = {  # What is played and on the live album, and the same on the studio album.
        "Song": "Song (2011 Remaster)",
        "Tune": "Tune - Remastered 2009",
        "Air": "Air [Digitally Remastered]",
        "Hello World": "HELLO WORLD",
        "Don't Go": "Don’t Go",  # noqa: RUF001
        "Aint It": "Ain't It",
        "Sun & Moon": "Sun and Moon",
        "Moon (and Stars)": "Moon (& Stars)",
        "Epic, Part II": "Epic, Pt. 2",
        "Saga (Part Two)": "Saga (Part 2) [2011 Remaster]",
    }
    for title, on_studio_album in titles.items():
        plex.add_track(band, title, album="On Stage", year=1980, subformats=("Live",))
        plex.add_track(band, on_studio_album, album="Studio", year=1990)

    assert albums(play(*titles)) == dict.fromkeys(titles, "Studio")


def test_no_other_difference_lets_another_album_win(play, plex, band):
    titles = {  # What is played, on the live album, and on the studio album.
        "Tú": ("Tú", "Tu"),
        "Papa": ("Papa", "Papá"),
        "Café": ("Café (Remastered)", "Cafe"),
        "Go": ("Go", "Go!"),
        "Stay!": ("STAY!", "Stay"),
        "Eva": ("Eva", "Eva (Spanish Version)"),
        "Run": ("Run", "Run (Single Edit)"),
        "Walk": ("Walk - 2011 Remaster", "Walk - Single Version"),
        "Duet": ("Duet", "Duet (feat. Sample Guest)"),
        "Slow (Acoustic)": ("Slow (Acoustic)", "Slow"),
    }
    for on_live_album, on_studio_album in titles.values():
        plex.add_track(band, on_live_album, album="On Stage", year=1990, subformats=("Live",))
        plex.add_track(band, on_studio_album, album="Studio", year=1980)

    assert albums(play(*titles)) == dict.fromkeys(titles, "On Stage")


@pytest.mark.parametrize("sign", "'’‘ʼʻ")  # noqa: RUF001
def test_a_word_that_is_another_one_without_its_apostrophe_is_another_song(play, plex, band, sign):
    pairs = {
        title.replace("'", sign): title.replace("'", "")
        for title in ("He'll", "We're", "I'd", "Can't", "Won't", "Who're")
    }
    for title, other in pairs.items():
        plex.add_track(band, title, album="On Stage", year=1990, subformats=("Live",))
        plex.add_track(band, other, album="Studio", year=1980)

    page = play(*pairs, *pairs.values())

    assert albums(page) == dict.fromkeys(pairs, "On Stage") | dict.fromkeys(
        pairs.values(), "Studio"
    )


def test_a_title_that_can_be_another_song_does_not_replace_a_clear_one(play, plex, band):
    # One of these is another song, but it isn't clear which.
    plex.add_track(band, "Nowhere", album="First", year=1990)
    plex.add_track(band, "Now Here", album="First", year=1990)
    plex.add_track(band, "Now-Here", album="Below", year=2010)
    # The other word is out before the rest is compared.
    plex.add_track(band, "We'll", album="On Stage", year=1980, subformats=("Live",))
    plex.add_track(band, "We’ll", album="Studio", year=1990)  # noqa: RUF001
    plex.add_track(band, "Well", album="First", year=1990)
    # That is also so if no title is quite the same.
    plex.add_track(band, "We're Home", album="Below", year=2010)
    plex.add_track(band, "Were Home", album="First", year=1990)
    # A remaster is as clear as the title itself.
    plex.add_track(band, "SO", album="Below", year=2010)
    plex.add_track(band, "So (Remastered)", album="Studio", year=2000)
    plex.add_track(band, "Só", album="First", year=1990)
    plex.add_track(band, "Sò", album="First", year=1990)
    # What brackets hold can make it another song.
    plex.add_track(band, "Garden (Of Stone)", album="First", year=1990)
    plex.add_track(band, "GARDEN", album="Below", year=2010)

    page = play("Now-Here", "We'll", "We’re Home!", "So", "Garden")  # noqa: RUF001

    assert albums(page) == {
        "Now-Here": "Below",
        "We'll": "Studio",
        "We’re Home!": "Below",  # noqa: RUF001
        "So": "Studio",
        "Garden": "Below",
    }


def test_capitals_alone_leave_no_doubt(play_titles):
    assert play_titles([("Rio", ["RIO", "Río", "Rìo"])]) == {"Rio": "On RIO"}


def test_the_closest_spelling_wins_on_the_same_album(play, plex, band):
    for title in ("SONG", "Song", "Song (Remastered)"):
        plex.add_track(band, title)

    play("Song")

    assert [t.title for _, t in plex.playlists[0].items] == ["Song"]


# Versions


def test_a_studio_album_comes_first_then_a_short_one_a_compilation_and_live(play, plex, band):
    kinds = [  # From the last choice to the first. Each is older than the next.
        ("Demos", (), ("Demo",)),
        ("On Stage", (), ("Live",)),
        ("Best of the Stage", ("Album",), ("Compilation", "Live")),
        ("Best of", ("Album",), ("Compilation",)),
        ("The EP", ("EP",), ()),
        ("Studio", (), ()),
    ]
    tracks = {}
    for year, (album, formats, subformats) in enumerate(kinds, 1990):
        for last in range(len(kinds)):
            if year - 1990 <= last:
                title = f"Up to {kinds[last][0]}"
                tracks[album, title] = plex.add_track(
                    band, title, album=album, year=year, formats=formats, subformats=subformats
                )

    page = play(*(f"Up to {album}" for album, _, _ in kinds))

    assert albums(page) == {
        "Up to Demos": "Demos",
        "Up to On Stage": "On Stage",
        "Up to Best of the Stage": "On Stage",  # Both are live, and this one is older.
        "Up to Best of": "Best of",
        "Up to The EP": "The EP",
        "Up to Studio": "Studio",
    }


def test_a_single_comes_after_a_studio_album_and_before_a_compilation(play, plex, band):
    for title in ("One", "Two"):
        plex.add_track(band, title, album="Best of", year=1980, subformats=("Compilation",))
        plex.add_track(band, title, album="The Single", year=1990, formats=("Single",))
    plex.add_track(band, "Two", album="Studio", year=2000, formats=("Album",))

    assert albums(play("One", "Two")) == {"One": "The Single", "Two": "Studio"}


def test_the_earliest_release_wins_even_within_a_year(play, plex, band):
    plex.add_track(band, "One", album="Undated", year=None)
    plex.add_track(band, "One", album="Autumn", year=1990, released="1990-10-01")
    plex.add_track(band, "One", album="Spring", year=1990, released="1990-03-01")
    plex.add_track(band, "One", album="Later", year=1991)

    assert albums(play("One")) == {"One": "Spring"}


def test_a_live_or_demo_version_on_a_studio_album_is_a_last_resort(play, plex, band):
    plex.add_track(band, "One (Live)", album="Deluxe", year=1990)
    plex.add_track(band, "One (Remastered 2009)", album="Best of", subformats=("Compilation",))
    plex.add_track(band, "Two (Demo)", album="Deluxe")
    plex.add_track(band, "Two (Live in Sampletown)", album="Deluxe")
    plex.add_track(band, "Three (Acoustic Version)", album="Deluxe")
    plex.add_track(band, "THREE", album="Debut", year=2010)

    page = play("One", "Two", "Three")

    assert albums(page) == {"One": "Best of", "Two": "Deluxe", "Three": "Debut"}
    titles = [t.title for _, t in plex.playlists[0].items]
    assert titles == ["One (Remastered 2009)", "Two (Live in Sampletown)", "THREE"]


@pytest.mark.parametrize(
    "version",
    [
        "Live / Remastered",
        "Bonus Track - Live at Sample Hall",
        "Remastered Live",
        "Live Edit",
        "Unplugged Version",
        "In Concert",
        "Live: Sampletown 1989",
    ],
)
@pytest.mark.parametrize("title", ["One ({})", "One - {}"])
def test_live_counts_whatever_else_the_version_says(play, plex, band, title, version):
    plex.add_track(band, title.format(version), album="Early Deluxe", year=1990)
    plex.add_track(band, "One (Remastered)", album="Studio", year=1995)

    assert albums(play("One")) == {"One": "Studio"}


def test_a_studio_album_comes_before_live_whatever_the_accents(play, plex, band):
    plex.add_track(band, "Joga", album="Studio", year=1997)
    plex.add_track(band, "Jóga (Live)", album="On Stage", year=1990, subformats=("Live",))

    assert albums(play("Jóga")) == {"Jóga": "Studio"}


def test_the_same_accents_come_before_an_earlier_album_of_the_same_kind(play, plex, band):
    for title, album, year in (
        ("Rose", "First", 1980),
        ("Rosé (Remastered)", "Second", 1990),
        ("Rosé (Mono)", "Third", 2000),
    ):
        plex.add_track(band, title, album=album, year=year)

    assert albums(play("Rosé")) == {"Rosé": "Second"}


def test_an_artist_with_many_albums(play, plex, band):
    plex.largest_page = 200
    for number in range(120):
        plex.add_track(band, "One", album=f"Live {number}", year=1900, subformats=("Live",))
    plex.add_track(band, "One", album="Studio", year=2020)

    assert albums(play("One")) == {"One": "Studio"}


# Covers


def test_a_cover_uses_the_original_artists_recording_if_there_is_no_own_one(
    browser, play, plex, band
):
    tune, other = song("Tune", cover="The Original"), song("Other Tune", cover="The Original")
    original = plex.add_artist("The Original", tune["cover"]["mbid"])
    plex.add_track(original, "Tune", album="Original Album", year=1970)
    plex.add_track(original, "Other Tune", album="Original Album", year=1970)
    # An own recording comes first, even if it is live and has another spelling.
    plex.add_track(band, "OTHER TUNE (Live)", album="On Stage", subformats=("Live",))

    page = play(tune, other)

    assert marks(page) == {"Tune": "In your library", "Other Tune": "In your library"}
    assert [(t.title, t.artist) for _, t in plex.playlists[0].items] == [
        ("Tune", original),
        ("OTHER TUNE (Live)", band),
    ]
    for view in ("Song table", "Setlist sheet"):
        page = choose_look(browser, page.path, view)
        assert albums(page) == {"Tune": "Original Album", "Other Tune": "On Stage"}
        rows = page.all(".sheet li, .song-table tbody tr")
        assert ["Recording by The Original" in row.get_text() for row in rows] == [True, False]


def test_a_name_alone_does_not_tell_who_the_original_artist_is(play, plex, band):
    tune, nameless = song("Tune", cover="The Original"), song("Nameless", cover="The Original")
    del nameless["cover"]["mbid"]
    namesake = plex.add_artist("The Original")
    plex.add_track(namesake, "Tune")
    plex.add_track(namesake, "Nameless")

    page = play(tune, nameless)

    assert marks(page) == {"Tune": "Missing", "Nameless": "Missing"}
