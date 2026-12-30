"""Settings: its tabs, the search, and what can be changed there."""

import pytest

from tests.steps import (
    CONNECTIONS,
    LIDARR_MODE,
    artist_names,
    artists_page,
    connect_lidarr,
    connect_plex,
    enter_key,
    finish_setup,
    sign_in_to_plex,
)

TABS = [
    "Connections",
    "Playlists",
    "Your choices",
    "Missing songs",
    "Schedule",
    "Security",
    "About",
]


@pytest.fixture(autouse=True)
def signed_in(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)
    finish_setup(browser)


def tabs(page):
    return page.all(".tabs a")


def found(browser, search: str) -> list[str]:
    page = browser.submit(browser.open("/settings"), "Search", search=search)
    return [link["href"] for link in page.all("#results a")]


def test_settings_has_seven_tabs(browser):
    page = browser.open("/settings")
    assert [tab.get_text(strip=True) for tab in tabs(page)] == TABS

    for tab in tabs(page):
        page = browser.open(tab["href"])
        assert page.path == tab["href"]
        assert page.one(".tabs [aria-current=page]").get_text() == tab.get_text()
        assert page.one(".sidebar [aria-current=page]").get_text(strip=True) == "Settings"


@pytest.mark.parametrize("with_lidarr", [False, True])
def test_every_setting_is_found(browser, lidarr, with_lidarr):
    """Goes by what is on the tabs, so a new field that the search doesn't know fails here."""
    if with_lidarr:
        connect_lidarr(browser, lidarr)
    seen = set()
    for tab in tabs(browser.open("/settings")):
        page = browser.open(tab["href"])
        for control in page.all("main input:not([type=hidden]), main select, main button[name]"):
            if control["name"] == "search":
                continue
            setting = control.find_parent(class_="setting")
            assert setting, f"{control} isn't part of a setting"
            if control.name == "select":
                assert setting.select_one(f"label[for='{control['id']}']")
        for setting in page.all(".setting"):
            is_theme = setting["id"] == "setting-theme"
            address = f"{CONNECTIONS if is_theme else tab['href']}#{setting['id']}"
            seen.add(address)
            names = [setting.select_one(".setting-name").find(["label", "p"])]
            names += setting.select(".field > span:first-child, button[name]")
            names += [choice.find(string=True) for choice in setting.select(".choice > span")]
            names += setting.select("option")
            for name in names:
                assert address in found(browser, name.get_text(strip=True)), name

    assert len(seen) == 20


@pytest.mark.parametrize(
    ("search", "setting"),
    [
        ("dark mode", "theme"),
        ("api token", "setlistfm-key"),
        ("SETLISTFM", "setlistfm-key"),
        ("lidarr apikey", "lidarr-key"),
        ("lidarr url", "lidarr-address"),
        ("turn off lidarr", "lidarr-mode"),
        ("plex login", "media-server-account"),
        ("host", "media-server-server"),
        ("folder", "media-server-library"),
        ("cron", "check-interval"),
        ("weekly", "check-interval"),
        ("turn off automatic", "scheduled-checks"),
        ("schedule", "check-time"),
        ("change password", "sign-in"),
        ("grid", "artists-view"),
        ("song table", "tour-view"),
        ("rarities", "other-songs"),
        ("typical set", "other-songs"),
        ("original artist", "covers"),
        ("remaster", "version"),
        ("rename playlist", "playlist-name"),
        ("ignored songs", "song-choices"),
        ("update", "new-versions"),
        ("replace own choice", "better-matches"),
    ],
)
def test_a_setting_is_found_by_other_words(browser, search, setting):
    assert f"setting-{setting}" in [address.partition("#")[2] for address in found(browser, search)]


def test_a_search_says_where_a_setting_is_and_when_there_is_none(browser):
    page = browser.submit(browser.open("/settings"), "Search", search="time check")
    assert "Time of the scheduled checks in Schedule" in page.one("#results").get_text(
        " ", strip=True
    )

    page = browser.submit(page, "Search", search="<b>jellyfin")
    assert "No setting matches" in page.text
    assert page.one("#search")["value"] == "<b>jellyfin"

    assert browser.submit(page, "Search", search=" ").path == CONNECTIONS


def test_the_open_page_shows_only_what_was_found(browser):
    part = browser.open("/settings/search?search=daily", {"HX-Request": "true"})
    assert part.all("html") == []
    assert part.one("a")["href"] == "/settings/schedule#setting-check-interval"

    assert browser.open("/settings/search?search=", {"HX-Request": "true"}).response.text == ""


# Connections


def media_server_part(page) -> str:
    return page.one("#media-server").get_text(" ", strip=True)


def test_the_plex_connection_is_shown_and_can_be_tested(browser, plex):
    page = browser.open(CONNECTIONS)
    for fact in ("Sample User", "Sample Server", plex.url, "Music"):
        assert fact in media_server_part(page)

    page = browser.submit(page, "Test Plex")
    assert "answered just now" in media_server_part(page)

    plex.outage = "down"
    page = browser.submit(page, "Test Plex")
    assert "can't reach" in page.one("#media-server .problem").get_text()
    assert "just now" not in media_server_part(page)
    # Opening that address again shows the tab.
    assert browser.open(page.path).path == CONNECTIONS


def test_a_test_notices_that_plex_needs_a_new_sign_in_or_lost_the_library(browser, plex):
    music = plex.sections.pop("1")
    page = browser.submit(browser.open(CONNECTIONS), "Test Plex")
    assert "is gone" in page.one("#media-server .problem").get_text()

    plex.sections["1"] = music
    plex.token = "a-new-token"
    page = browser.submit(browser.open(CONNECTIONS), "Test Plex")
    assert page.one("#media-server .problem a")["href"] == "/setup/media-server"


def test_only_the_library_can_be_changed(browser, plex):
    plex.add_library("3", "Live recordings")
    plex.add_artist("Stage Band", library="3")

    page = browser.open("/setup/media-server/library")
    assert page.one("[name=library][checked]")["value"] == "1"
    page = browser.submit(page, "Use this library", library="3")

    assert page.path == CONNECTIONS
    assert "Live recordings" in media_server_part(page)
    assert artist_names(artists_page(browser)) == ["Stage Band"]


def test_a_lidarr_connection_that_fails_leaves_the_earlier_one_in_use(
    browser, lidarr, other_lidarr
):
    connect_lidarr(browser, lidarr)
    other_lidarr.outage = "down"

    page = connect_lidarr(browser, other_lidarr)
    assert f"connection to {lidarr.address} stays in use" in page.one("#lidarr").get_text(" ")

    other_lidarr.outage = None
    page = browser.submit(browser.open(CONNECTIONS), "Test and save Lidarr")
    assert "stays in use" not in page.text
    assert page.one("[name=address]")["value"] == other_lidarr.address


def test_a_new_lidarr_connection_that_failed_can_be_discarded(browser, lidarr, other_lidarr):
    connect_lidarr(browser, lidarr)
    page = connect_lidarr(browser, lidarr, key="refused-key")
    assert "Connected" in page.one("#lidarr").get_text()

    page = browser.submit(page, "Discard the new connection")
    assert page.path == CONNECTIONS
    assert "in use yet" not in page.text
    assert page.one("[name=address]")["value"] == lidarr.address
    page = browser.submit(page, "Test and save Lidarr")
    assert "accepted the address and the key just now" in page.text

    other_lidarr.outage = "down"
    connect_lidarr(browser, other_lidarr)
    page = browser.submit(browser.open(CONNECTIONS), "Discard the new connection")
    assert page.one("[name=address]")["value"] == lidarr.address


@pytest.mark.parametrize("change", ["Change the server", "Change the library"])
def test_a_change_starts_from_the_connected_account(browser, plex_tv, plex, change):
    """Even after someone began to connect another account and left it at that."""
    plex_tv.accounts["a-guests-token"] = {"id": 1000009, "title": "Sample Guest"}
    page = sign_in_to_plex(browser, plex_tv, "a-guests-token")
    assert "Sample Guest" in page.text
    browser.submit(page, "Connect", server="sample-machine-1")
    page = browser.open(CONNECTIONS)
    assert "Sample User" in media_server_part(page)

    page = browser.submit(page, change)

    assert "another Plex account" not in page.text
    assert "Sample Guest" not in page.text
    if change == "Change the server":
        page = browser.submit(page, "Connect", server="sample-machine-1")
    page = browser.submit(page, "Use this library", library="1")
    assert "Sample User" in media_server_part(page)


# The other tabs


def test_choices_are_saved(browser, tourtape, lidarr):
    connect_lidarr(browser, lidarr)
    assert "Saved" in browser.submit(browser.open(LIDARR_MODE), "Save", mode="off").text
    page = browser.submit(browser.open("/settings/schedule"), "Save", time="21:30")
    assert "Saved" in page.text
    assert "1 July 2026, 21:30" in page.text
    browser.submit(browser.open("/settings/playlists"), "Song table")
    page = browser.submit(browser.open("/settings/playlists"), "Table")
    assert page.path == "/settings/playlists"
    tourtape.restart()

    assert browser.open(LIDARR_MODE).one("[name=mode][checked]")["value"] == "off"
    assert browser.open("/settings/schedule").one("[name=time]")["value"] == "21:30"
    pressed = browser.open("/settings/playlists").all(
        ".setting:not(#setting-theme) [aria-pressed=true]"
    )
    assert [button.get_text(strip=True) for button in pressed] == ["Table", "Song table"]


def test_saved_keys_can_be_replaced_but_not_read(browser, setlistfm, lidarr, clock):
    enter_key(browser)
    connect_lidarr(browser, lidarr)
    page = browser.open(CONNECTIONS)
    for field in page.all("input[type=password]"):
        assert not field.get("value")

    setlistfm.keys = {"replacement-key"}
    clock.advance(seconds=5)
    page = enter_key(browser, "replacement-key")
    assert "accepted your key just now" in page.text
    assert "replacement-key" not in page.response.text
