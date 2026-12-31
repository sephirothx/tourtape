import importlib
import pkgutil
from pathlib import Path

import pytest

from tests import fakes
from tests.harness import Browser, Clock, Tourtape

# Every module in tests/fakes brings its own fixtures, and says in SERVICES which outside
# service each one stands in for.
FAKES = [f"tests.fakes.{module.name}" for module in pkgutil.iter_modules(fakes.__path__)]
pytest_plugins = FAKES


def pytest_addoption(parser):
    parser.addoption("--part", help="Run only this part of the tests, such as 1/3.")
    parser.addoption("--image", help="The container image that tests/image is about.")


def pytest_ignore_collect(collection_path, config):
    """The tests of the image need Docker, so they run only when they are asked for."""
    if collection_path == Path(__file__).parent / "image" and not config.getoption("image"):
        return True
    return None


def pytest_collection_modifyitems(config, items):
    """Deals the tests out in turn, so every test is in exactly one part."""
    if chosen := config.getoption("part"):
        part, parts = map(int, chosen.split("/"))
        if not 1 <= part <= parts:
            raise pytest.UsageError(f"There is no part {chosen}.")
        items[:] = items[part - 1 :: parts]


@pytest.fixture
def clock(tmp_path):
    return Clock(tmp_path / "clock")


@pytest.fixture
def service_urls(request):
    urls = {}
    for name in FAKES:
        for service, fixture in getattr(importlib.import_module(name), "SERVICES", {}).items():
            urls[service] = request.getfixturevalue(fixture).url
    return urls


@pytest.fixture
def tourtape(request, tmp_path, clock, service_urls):
    app = Tourtape(tmp_path, clock, service_urls)
    if "hanging" in getattr(getattr(request.node, "callspec", None), "params", {}).values():
        app.timeout_seconds = 2.0  # The test has to sit it out.
    app.start()
    yield app
    app.kill()  # Nothing is left to see, and ending in good order takes longer than many tests.


@pytest.fixture
def new_browser(tourtape):
    """Opens another browser, with its own cookies."""
    opened = []

    def new() -> Browser:
        opened.append(Browser(tourtape))
        return opened[-1]

    yield new
    for browser in opened:
        browser.http.close()


@pytest.fixture
def browser(new_browser):
    return new_browser()


@pytest.fixture
def other_browser(new_browser):
    return new_browser()
