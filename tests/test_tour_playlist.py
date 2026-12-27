"""The tour playlist in Plex, and what the tour page says about it."""

import pytest

from tests.steps import built_page, connect_plex, enter_key, track

NAME = "Sample Band – Sample Tour (2026)"


@pytest.fixture
def band(plex):
    return plex.add_artist("Sample Band")


@pytest.fixture
def build(browser, plex_tv, setlistfm, band):
    """Connects everything, tracks the band and returns its page once the playlist was dealt with."""

    def run():
        connect_plex(browser, plex_tv)
        enter_key(browser)
        track(browser, band)
        return built_page(browser, band)

    return run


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
