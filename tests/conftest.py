import importlib
import pkgutil

import pytest

from tests import fakes
from tests.harness import Browser, Clock, Tourtape

# Every module in tests/fakes brings its own fixtures, and says in SERVICES which outside
# service each one stands in for.
FAKES = [f"tests.fakes.{module.name}" for module in pkgutil.iter_modules(fakes.__path__)]
pytest_plugins = FAKES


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
def tourtape(tmp_path, clock, service_urls):
    app = Tourtape(tmp_path, clock, service_urls)
    app.start()
    yield app
    app.stop()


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
