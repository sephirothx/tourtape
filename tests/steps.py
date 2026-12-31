"""Things a user does that many tests start with."""

import time
from collections.abc import Callable
from urllib.parse import parse_qs, urlsplit

from tests.fakes.lidarr import KEY
from tests.fakes.plex import FakePlexTv
from tests.harness import Browser, Page

WELCOME = "/setup"
SETUP = "/setup/media-server"
CONNECTIONS = "/settings/connections"


def start_sign_in(
    browser: Browser, path: str = SETUP, button: str = "Sign in to Plex"
) -> dict[str, str]:
    """Presses the button and returns what Plex's page is opened with."""
    plex_page = browser.submit(browser.open(path), button)
    fragment = urlsplit(plex_page.response.headers["location"]).fragment
    return {name: values[0] for name, values in parse_qs(fragment.lstrip("?")).items()}


def sign_in_to_plex(
    browser: Browser, plex_tv: FakePlexTv, token: str = "made-up-account-token"
) -> Page:
    opened_with = start_sign_in(browser)
    plex_tv.approve(opened_with["code"], token)
    return browser.open(opened_with["forwardUrl"])


def sign_in_with_plex(
    browser: Browser, plex_tv: FakePlexTv, token: str = "made-up-account-token"
) -> Page:
    """Signs in to a Tourtape that was set up before, such as in another browser."""
    opened_with = start_sign_in(browser, "/sign-in", "Sign in with Plex")
    plex_tv.approve(opened_with["code"], token)
    return browser.open(opened_with["forwardUrl"])


def sign_in_with_password(browser: Browser, password: str) -> Page:
    return browser.submit(browser.open("/sign-in"), "Sign in", password=password)


def choose_method(browser: Browser, method: str, password: str = "") -> Page:
    """Chooses how to sign in to Tourtape: password, media_server or either."""
    return browser.submit(
        browser.open("/settings/security"), "Save", method=method, password=password, again=password
    )


def connect_plex(
    browser: Browser,
    plex_tv: FakePlexTv,
    library: str = "1",
    address: str = "",
    token: str = "made-up-account-token",
) -> Page:
    """Goes through the whole connection, and waits until the library artists were read."""
    servers = sign_in_to_plex(browser, plex_tv, token)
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


SETLISTFM_SETUP = "/setup/setlistfm"


def enter_key(browser: Browser, key: str = "made-up-key", place: str = CONNECTIONS) -> Page:
    """Enters a setlist.fm key, in Settings or in the setup wizard."""
    return browser.submit(browser.open(place), "Test and save the key", key=key)


def track(browser: Browser, artist) -> str:
    """Turns on the switch of an artist of the fake Plex. Returns where the tour page is."""
    page = browser.submit(browser.open("/artists"), f"Track {artist.name}")
    assert page.path == f"/artists/{artist.mbid}"
    return page.path


def let_time_pass(
    browser: Browser, path: str, until: Callable[[Page], bool], *, seconds: float = 0.25
) -> Page:
    """Reopens a page while the clock runs. Tourtape waits between requests to setlist.fm. Take
    longer steps for what lasts minutes, as each one loads the page."""

    def done(page: Page) -> bool:
        if until(page):
            return True
        browser.app.clock.advance(seconds=seconds)
        browser.app.clock.app_is_done(0.1)
        return False

    return browser.wait_for(path, done)


def tour_page(browser: Browser, artist) -> Page:
    """The page of a tracked artist, once Tourtape has read their shows."""
    return let_time_pass(
        browser,
        f"/artists/{artist.mbid}",
        lambda page: state(page) != "Waiting for the first check",
    )


def state(page: Page) -> str:
    return page.one(".tour-header .chip").get_text(strip=True)


def played(page: Page, part: str) -> list[str]:
    """The songs in a part of the setlist sheet: "main", "encore" or "other"."""
    return [title.get_text(strip=True) for title in page.all(f".sheet .{part} .song")]


def choose_look(browser: Browser, path: str, button: str) -> Page:
    """Presses one of the buttons that change how pages look, and returns where that leads."""
    return browser.submit(browser.open(path), button)


def built_page(browser: Browser, artist) -> Page:
    """The page of a tracked artist, once Tourtape has also dealt with the tour playlist."""
    tour_page(browser, artist)
    return let_time_pass(browser, f"/artists/{artist.mbid}", lambda page: not is_building(page))


def is_building(page: Page) -> bool:
    return "every 2s" in page.one("#tour")["hx-trigger"]


def rebuild(browser: Browser, artist) -> Page:
    browser.submit(built_page(browser, artist), "Rebuild")
    return built_page(browser, artist)


def marks(page: Page) -> dict[str, str]:
    """What the tour page says about each song: "In your library", "Missing" or nothing yet."""
    return {
        row.select_one(".song").get_text(strip=True): " ".join(
            mark.get_text(strip=True) for mark in row.select(".mark")
        )
        for row in page.all(".sheet li, .song-table tbody tr, .opened li")
    }


def check_now(browser: Browser) -> Page:
    """Starts a check, and returns the Activity page once it has ended."""
    page = browser.open("/activity")
    if not is_checking(page):  # A scheduled one can be due, if the test moved the clock.
        browser.submit(page, "Check now")
    return ended_check(browser)


def ended_check(browser: Browser) -> Page:
    return let_time_pass(browser, "/activity", lambda page: not is_checking(page))


def is_checking(page: Page) -> bool:
    return "every 2s" in page.one("#activity")["hx-trigger"]


def activity(page: Page) -> list[str]:
    """What Activity says about each check, newest first."""
    return [" ".join(check.get_text(" ").split()) for check in page.all(".check")]


def albums(page: Page) -> dict[str, str | None]:
    """The album that the tour page shows for each song."""
    return {
        row.select_one(".song").get_text(strip=True): (
            album.get_text(strip=True) if (album := row.select_one(".album")) else None
        )
        for row in page.all(".sheet li, .song-table tbody tr")
    }


LIDARR_SETUP = "/setup/lidarr"
LIDARR_MODE = "/settings/missing-songs"


def connect_lidarr(
    browser: Browser,
    lidarr,
    address: str | None = None,
    key: str = KEY,
    place: str = CONNECTIONS,
) -> Page:
    """Enters the address and the key of a fake Lidarr, in Settings or in the setup wizard."""
    if address is None:
        address = lidarr.address
    page = browser.open(place)
    return browser.submit(page, "Test and save Lidarr", address=address, key=key)


def next_step(browser: Browser, page: Page | None = None, **fields: str) -> Page:
    """Presses Next on a step of the wizard, which also saves what was entered."""
    return browser.submit(page or browser.open("/"), "Next", **fields)


def finish_setup(browser: Browser, method: str = "media_server", password: str = "") -> Page:
    """Goes through what is left of the wizard after the media server, and skips the rest."""
    lidarr = next_step(browser, browser.open(SETLISTFM_SETUP))
    sign_in = next_step(browser, lidarr)
    artists = next_step(browser, sign_in, method=method, password=password, again=password)
    return browser.submit(artists, "Finish setup")


def wait_for_searches(lidarr, titles: list[list[str]]) -> None:
    """Until Lidarr searched for these albums, in any order. Tourtape asks in the background."""
    deadline = time.monotonic() + 20
    while sorted(lidarr.searches) != sorted(titles):
        assert time.monotonic() < deadline, f"searched for {lidarr.searches}"
        time.sleep(0.02)
