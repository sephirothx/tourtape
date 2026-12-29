"""The icons for places outside of Tourtape's own pages."""

import struct
from xml.etree import ElementTree

from tests.harness import ROOT
from tests.steps import connect_plex

RAW = "https://raw.githubusercontent.com/sephirothx/tourtape/main/"


def size_and_transparency(png: bytes) -> tuple[int, int, bool]:
    assert png.startswith(b"\x89PNG\r\n\x1a\n")
    width, height, _, colour_type = struct.unpack(">IIBB", png[16:26])
    return width, height, colour_type in (4, 6) or b"tRNS" in png


def test_a_phone_gets_the_home_screen_icon_without_a_session(
    browser, other_browser, plex_tv, plex, tourtape
):
    plex.add_artist("Sample Band")
    connect_plex(browser, plex_tv)

    page = other_browser.open("/sign-in")
    link = page.one("link[rel=apple-touch-icon]")["href"]
    response = other_browser.http.get(tourtape.url + link)

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    # Not transparent, as Apple doesn't say what would show through.
    assert size_and_transparency(response.content) == (180, 180, False)


def test_the_template_for_unraid_has_an_icon_that_is_in_the_repository():
    icon = ElementTree.parse(ROOT / "unraid/tourtape.xml").getroot().findtext("Icon")

    assert icon.startswith(RAW)
    width, height, _ = size_and_transparency((ROOT / icon.removeprefix(RAW)).read_bytes())
    assert width == height


def test_the_link_preview_is_what_github_asks_for():
    picture = (ROOT / "artwork/social-preview.png").read_bytes()

    assert size_and_transparency(picture) == (1280, 640, False)
    assert len(picture) < 1_000_000
