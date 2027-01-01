"""Runs the tests here against a container of a finished image: pytest tests/image --image NAME"""

from datetime import UTC, datetime

import pytest

from tests.fakes.base import FakeService
from tests.harness import Browser
from tests.image.container import Container, docker
from tests.image.internet import Internet

NAMES = {
    "plex_tv": "plex.tv",
    "plex_resources": "clients.plex.tv",
    "plex_app": "app.plex.tv",
    "setlistfm": "api.setlist.fm",
    "github": "api.github.com",
    "musicbrainz": "musicbrainz.org",
}


class RealTime:
    """The image has no clock that a test could move."""

    @property
    def moment(self) -> datetime:
        return datetime.now(UTC)

    def advance(self, **duration: float) -> None:
        pass

    def app_is_done(self, patience_seconds: float) -> bool:
        return True


@pytest.fixture
def clock():
    return RealTime()


@pytest.fixture(scope="session")
def image(request):
    return request.config.getoption("image")


@pytest.fixture(autouse=True)
def fakes_listen_where_a_container_can_reach_them(monkeypatch):
    address = docker("network", "inspect", "bridge", "-f", "{{(index .IPAM.Config 0).Gateway}}")
    monkeypatch.setattr(FakeService, "host", address)


@pytest.fixture
def band(plex, setlistfm):
    band = plex.add_artist("Sample Band")
    plex.add_track(band, "One")
    setlistfm.add_show(band, "2026-06-01", ["One"])
    return band


@pytest.fixture
def internet(service_urls, setlistfm, tmp_path):
    # On a real clock, two requests a second can look like three. The other tests count them.
    setlistfm.requests_a_second = 3
    sites = {NAMES[service]: url for service, url in service_urls.items()}
    internet = Internet(sites, FakeService.host, tmp_path)
    yield internet
    internet.close()
    assert internet.refused == []


@pytest.fixture
def new_container(image, tmp_path, clock, internet):
    """Makes a container as the Unraid template does. They share one data folder."""
    made = []

    def new(*options: str, image: str = image, **choices) -> Container:
        made.append(Container(image, tmp_path / "data", clock, internet, options, **choices))
        return made[-1]

    yield new
    for container in made:
        container.remove()


@pytest.fixture
def tourtape(new_container):
    container = new_container()
    container.start()
    return container


@pytest.fixture
def new_browser(tourtape):
    opened = []

    def new() -> Browser:
        opened.append(Browser(tourtape))
        opened[-1].patience_seconds = 30
        return opened[-1]

    yield new
    for browser in opened:
        browser.http.close()
