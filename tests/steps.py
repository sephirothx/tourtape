"""Things a user does that many tests start with."""

from urllib.parse import parse_qs, urlsplit

from tests.fakes.plex import FakePlexTv
from tests.harness import Browser, Page

SETUP = "/setup/media-server"


def start_sign_in(browser: Browser) -> dict[str, str]:
    """Presses the button and returns what Plex's page is opened with."""
    plex_page = browser.submit(browser.open(SETUP), "Sign in to Plex")
    fragment = urlsplit(plex_page.response.headers["location"]).fragment
    return {name: values[0] for name, values in parse_qs(fragment.lstrip("?")).items()}


def sign_in_to_plex(browser: Browser, plex_tv: FakePlexTv) -> Page:
    opened_with = start_sign_in(browser)
    plex_tv.approve(opened_with["code"])
    return browser.open(opened_with["forwardUrl"])


def connect_plex(
    browser: Browser, plex_tv: FakePlexTv, library: str = "1", address: str = ""
) -> Page:
    """Goes through the whole connection, and waits until the library artists were read."""
    servers = sign_in_to_plex(browser, plex_tv)
    server = plex_tv.servers[0]["clientIdentifier"]
    libraries = browser.submit(servers, "Connect", server=server, address=address)
    browser.submit(libraries, "Use this library", library=library)
    return artists_page(browser)


def artists_page(browser: Browser) -> Page:
    """The Artists page, once Tourtape has finished reading the library."""
    return browser.wait_for("/artists", lambda page: not is_reading(page))


def is_reading(page: Page) -> bool:
    return "every 1s" in page.one("#artists")["hx-trigger"]


def artist_names(page: Page) -> list[str]:
    return [card.h2.get_text(strip=True) for card in page.all(".card")]
