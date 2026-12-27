"""The fonts of the pages: they come from Tourtape itself, like everything else that pages load."""

import re
from urllib.parse import urljoin

from tests.steps import built_page, connect_plex, enter_key, track

FONT_FACE = re.compile(r"@font-face\s*{([^}]*)}")


def loaded_by(browser, page) -> tuple[list[str], dict[str, str]]:
    """The addresses that a page loads by itself, and where each font it brings comes from."""
    addresses = [urljoin(page.url, tag["href"]) for tag in page.all("link[href]")]
    addresses += [urljoin(page.url, tag["src"]) for tag in page.all("[src]")]
    fonts = {}
    for link in page.all("link[rel=stylesheet]"):
        sheet = browser.open(urljoin(page.url, link["href"]))
        assert sheet.response.headers["content-type"].startswith("text/css"), sheet.url
        css = sheet.response.text
        assert "@import" not in css
        addresses += [urljoin(sheet.url, url) for url in re.findall(r"url\([\"']?([^\"')]+)", css)]
        for rule in FONT_FACE.findall(css):
            family = re.search(r"font-family:\s*\"?([^;\"]+)", rule)[1]
            fonts[family] = urljoin(sheet.url, re.search(r"url\([\"']?([^\"')]+)", rule)[1])
            assert re.search(r"font-display:\s*swap", rule), family
    return addresses, fonts


def assert_served(browser, address: str) -> None:
    font = browser.open(address)
    assert font.url == address, "It leads elsewhere."
    assert font.status == 200
    assert font.response.headers["content-type"] == "font/woff2"
    assert font.response.content.startswith(b"wOF2")


def test_visitors_without_a_session_get_the_font_of_the_page(browser, other_browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    page = other_browser.open("/")
    assert page.path == "/sign-in"

    _, fonts = loaded_by(other_browser, page)

    assert list(fonts) == ["Figtree"]
    assert_served(other_browser, fonts["Figtree"])


def test_the_setlist_sheet_has_a_font_of_its_own(browser, plex_tv, plex, setlistfm):
    band = plex.add_artist("Sample Band")
    setlistfm.add_show(band, "2026-06-01", ["Opener"])
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)

    page = built_page(browser, band)
    _, fonts = loaded_by(browser, page)

    assert page.one(".sheet")
    assert set(fonts) == {"Figtree", "Permanent Marker"}
    for address in fonts.values():
        assert_served(browser, address)


def test_no_page_loads_anything_from_another_site(browser, plex_tv, plex, setlistfm):
    band = plex.add_artist("Sample Band")
    setlistfm.add_show(band, "2026-06-01", ["Opener"])
    pages = [browser.open("/setup"), browser.open("/setup/media-server")]
    connect_plex(browser, plex_tv)
    enter_key(browser)
    track(browser, band)
    pages.append(built_page(browser, band))
    paths = ["/artists", "/tours", "/missing", "/activity", "/logs", "/setup/setlistfm"]
    paths += [f"/settings/{tab}" for tab in ("connections", "playlists", "schedule", "security")]
    pages += [browser.open(path) for path in paths]

    for page in pages:
        assert page.status == 200, page.url
        addresses, _ = loaded_by(browser, page)
        assert addresses
        for address in addresses:
            assert address.startswith(f"{browser.app.url}/"), f"{page.url} loads {address}"
        # The browser would refuse it, too.
        policy = page.response.headers["content-security-policy"]
        assert "default-src 'self'" in policy
        assert "font-src" not in policy
