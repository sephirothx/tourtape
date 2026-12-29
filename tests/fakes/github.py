"""Fake GitHub, which knows the newest release of Tourtape."""

import pytest

from tests.fakes.base import FakeService, Request, Response


class FakeGitHub(FakeService):
    def __init__(self):
        self.newest: str | dict | None = None  # The tag of the newest release.
        super().__init__()

    def handle(self, request: Request) -> Response:
        assert (request.method, request.path) == (
            "GET",
            "/repos/sephirothx/tourtape/releases/latest",
        )
        if self.newest is None:
            return Response.json({"message": "Not Found", "status": "404"}, 404)
        if isinstance(self.newest, dict):  # An answer as a whole.
            return Response.json(self.newest)
        return Response.json({"tag_name": self.newest, "draft": False, "prerelease": False})


@pytest.fixture
def github():
    fake = FakeGitHub()
    yield fake
    fake.close()


SERVICES = {"github": "github"}
