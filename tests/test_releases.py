"""The version, its notes, and looking for a newer one."""

import re
import time

import pytest

from tests.harness import ROOT
from tests.steps import connect_plex
from tourtape import __version__

ABOUT = "/settings/about"
NEWS = ".sidebar .news"
NOTHING = {"tag_name": None}


@pytest.fixture
def signed_in(browser, plex_tv, plex):
    connect_plex(browser, plex_tv)


def assert_never_asked(github, clock, **duration):
    """The background thread sees the new time within a moment."""
    before = len(github.requests)
    clock.advance(**duration)
    time.sleep(0.5)
    assert len(github.requests) == before


def turn(browser, look):
    return browser.submit(browser.open(ABOUT), "Save", look=look)


def test_the_newest_notes_are_those_of_this_version():
    """The workflow makes the release from them. Above them can be what isn't released yet."""
    sections = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8").split("\n## ")[1:]
    if sections[0].startswith("Unreleased\n"):
        sections = sections[1:]
    heading, _, notes = sections[0].partition("\n")
    assert re.fullmatch(r"\d+\.\d+\.\d+", __version__)
    assert heading == __version__
    assert notes.strip()


def test_about_shows_the_version_and_the_commit(browser, signed_in, tourtape):
    assert "commit" not in browser.open(ABOUT).one("#installed").text

    tourtape.commit = "1a2b3c4d5e6f"
    tourtape.restart()

    installed = browser.open(ABOUT).one("#installed")
    assert f"Tourtape {__version__} (commit 1a2b3c4)." in installed.get_text()
    assert installed.a["href"].endswith(f"/releases/tag/v{__version__}")


def test_the_sidebar_shows_the_number_of_a_release_and_leads_to_about(browser, signed_in):
    version = browser.open("/artists").one(".sidebar .version")
    assert version.get_text(" ", strip=True) == f"Version {__version__}"
    assert version["href"] == ABOUT
    assert browser.open("/artists").all(".sidebar .edge") == []


@pytest.mark.parametrize(("changes", "words"), [(1, "1 change"), (12, "12 changes")])
def test_edge_says_how_far_it_is_past_the_release(browser, signed_in, tourtape, changes, words):
    tourtape.commit, tourtape.changes = "1a2b3c4d5e6f", changes
    tourtape.restart()

    page = browser.open(ABOUT)

    assert page.one(".sidebar .edge").get_text() == "edge"
    version = page.one(".sidebar .version")
    assert version.get_text(" ", strip=True) == f"Version {__version__}+{changes} (1a2b3c4)"
    assert version["href"] == ABOUT
    installed = page.one("#installed")
    said = f"This is Tourtape edge, {words} after {__version__} (commit 1a2b3c4)."
    assert said in installed.get_text()
    assert installed.a["href"].endswith("/blob/1a2b3c4d5e6f/CHANGELOG.md")


def test_edge_hears_of_a_release_after_it(browser, signed_in, tourtape, github):
    tourtape.commit, tourtape.changes = "1a2b3c4d5e6f", 12
    tourtape.restart()
    github.newest = f"v{__version__}"
    page = turn(browser, "on")
    assert "There is no newer release." in page.text
    assert page.all(".news") == []

    github.newest = "v99.0.0"
    page = turn(browser, "on")

    assert "Tourtape 99.0.0 is out." in page.one("#newer").text
    assert "no newer release" not in page.text
    assert page.all(NEWS)


def test_nobody_sees_the_version_before_signing_in(browser, signed_in):
    page = browser.submit(browser.open(ABOUT), "Sign out")
    assert page.path == "/sign-in"
    assert __version__ not in str(page.html)


def test_github_is_not_asked_until_the_user_wants_it(browser, signed_in, github, clock):
    github.newest = "v99.0.0"
    assert_never_asked(github, clock, days=3)
    page = browser.open(ABOUT)
    assert page.one("[name=look][checked]")["value"] == "off"
    assert page.all(".news") == []

    turn(browser, "off")
    assert github.requests == []


def test_a_newer_version_is_announced_to_whoever_is_signed_in(browser, signed_in, github):
    github.newest = "v99.10.0"

    page = turn(browser, "on")

    assert "Tourtape 99.10.0 is out." in page.one("#newer").text
    assert page.all("#newer a")[0]["href"].endswith("/releases/tag/v99.10.0")
    assert len(page.all(".settings-body .tabs .news")) == 1
    assert browser.open("/artists").one(NEWS).get_text() == "New version"
    assert browser.submit(page, "Sign out").all(".news") == []


def test_turning_it_off_forgets_what_was_found_and_ends_the_requests(
    browser, signed_in, github, clock
):
    github.newest = "v99.0.0"
    turn(browser, "on")

    page = turn(browser, "off")

    assert "99.0.0" not in page.text
    assert page.all(".news") == []
    assert_never_asked(github, clock, days=3)


@pytest.mark.parametrize("newest", [None, "v0.0.9", f"v{__version__}"])
def test_no_news_if_this_is_the_newest(browser, signed_in, github, newest):
    github.newest = newest
    page = turn(browser, "on")
    assert "You have the newest version." in page.text
    assert page.all(".news") == []


@pytest.mark.parametrize("checks", ["on", "off"])
def test_it_looks_again_each_day_even_without_scheduled_checks(
    browser, signed_in, github, clock, checks
):
    browser.submit(browser.open("/settings/schedule"), "Save", checks=checks)
    turn(browser, "on")
    github.newest = "v99.0.0"
    assert_never_asked(github, clock, hours=23)
    assert browser.open(ABOUT).all(NEWS) == []

    clock.advance(hours=2)
    browser.wait_for(ABOUT, lambda page: page.all(NEWS))


@pytest.mark.parametrize("trouble", ["down", "no number", "nothing"])
def test_a_failure_is_shown_keeps_the_news_and_is_tried_again(
    browser, signed_in, github, clock, trouble
):
    github.newest = "v99.0.0"
    turn(browser, "on")
    if trouble == "down":
        github.outage = "down"
    else:
        github.newest = "nightly/../../elsewhere" if trouble == "no number" else NOTHING

    page = turn(browser, "on")
    assert "couldn't ask GitHub" in page.one(".problem").text
    assert "99.0.0 is out" in page.text

    github.outage, github.newest = None, "v99.1.0"
    clock.advance(hours=1, seconds=1)
    page = browser.wait_for(ABOUT, lambda page: not page.all(".problem"))
    assert "99.1.0 is out" in page.text
