"""Fake setlist.fm. The shapes follow recorded answers of its API; every value is made up."""

from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from itertools import count
from uuid import NAMESPACE_DNS, uuid5

import pytest

from tests.fakes.base import FakeService, Request, Response

SERVICES = {"setlistfm": "setlistfm"}

SITE = "https://www.setlist.fm"
PER_PAGE = 20

FORBIDDEN = Response.json({"message": "Forbidden"}, 403)
TOO_MANY = Response.json({"message": "Too many requests"}, 429)


@dataclass
class Show:
    id: str
    mbid: str
    artist: str
    date: date
    tour: str | None
    sets: list[dict]
    listed_for: str  # The artist whose shows it is listed among.

    def row(self) -> dict:
        row = {
            "id": self.id,
            "versionId": f"v{self.id}",
            "eventDate": f"{self.date:%d-%m-%Y}",
            "lastUpdated": "2026-06-30T23:59:47.441+0000",
            "artist": {
                "mbid": self.mbid,
                "name": self.artist,
                "sortName": self.artist,
                "disambiguation": "",
                "url": f"{SITE}/setlists/{_slug(self.artist)}-{self.mbid[:8]}.html",
            },
            "venue": {
                "id": "cccc3333",
                "name": "Sample Hall",
                "city": {"id": "1", "name": "Sampletown", "country": {"code": "CH"}},
                "url": f"{SITE}/venue/sample-hall-cccc3333.html",
            },
            "sets": {"set": self.sets},
            "url": f"{SITE}/setlist/{_slug(self.artist)}/{self.date.year}/{self.id}.html",
        }
        if self.tour:
            row["tour"] = {"name": self.tour}
        return row


def song(name: str, *, tape: bool = False, cover: str | None = None, by_name: bool = False) -> dict:
    """A song as setlist.fm gives it. What doesn't apply is left out, never false. `by_name` if
    it doesn't say which MusicBrainz ID the original artist has."""
    row: dict = {"name": name}
    if tape:
        row["tape"] = True
    if cover:
        mbid = str(uuid5(NAMESPACE_DNS, cover))
        row["cover"] = {"mbid": mbid, "name": cover, "sortName": cover, "disambiguation": ""}
        if by_name:
            del row["cover"]["mbid"]
    return row


class FakeSetlistFm(FakeService):
    """It refuses more than two requests a second, on the clock that the test controls."""

    def __init__(self, clock):
        self.clock = clock
        self.keys = {"made-up-key"}
        self.shows: list[Show] = []
        self.search_misses: set[str] = set()  # Tour names that the search doesn't find.
        self.search_lags = False  # The search then finds shows, but not yet those with songs.
        self.search_is_old = False  # The search then still has every show without its songs.
        self.requests_a_second = 2
        self.requests_left: int | None = None  # A number, for the daily limit.
        self.refuses_next = 0  # That many requests get "too many", whatever the limits say.
        self.error: Response | None = None  # The answer to everything, if set.
        self.errors: dict[str, Response] = {}  # The same for one artist, by MusicBrainz ID.
        self.request_times: list[datetime] = []
        self._ids = count(1)
        super().__init__()

    def add_show(
        self,
        artist,
        day: str,
        songs: Sequence = (),
        encore: Sequence = (),
        *,
        tour: str | None = "Sample Tour",
        listed_for=None,
    ) -> Show:
        """`artist` is one of the fake Plex. Songs are titles, or made with `song`."""
        sets = [
            {**extra, "song": [song(s) if isinstance(s, str) else s for s in part]}
            for extra, part in (({}, songs), ({"encore": 1}, encore))
            if part
        ]
        show = Show(
            f"5e7f{next(self._ids):04x}",
            artist.mbid,
            artist.name,
            date.fromisoformat(day),
            tour,
            sets,
            (listed_for or artist).mbid,
        )
        self.shows.append(show)
        return show

    @property
    def whole_readings(self) -> int:
        """How often a whole tour was asked for."""
        return sum(
            request.path.endswith("/search/setlists") and request.query["p"] == "1"
            for request in self.requests
        )

    @property
    def most_in_a_second(self) -> int:
        times = self.request_times
        return max(
            sum(start <= time < start + timedelta(seconds=1) for time in times) for start in times
        )

    def handle(self, request: Request) -> Response:
        now = self.clock.moment
        just_before = [t for t in self.request_times if now - timedelta(seconds=1) < t <= now]
        self.request_times.append(now)
        if self.error:
            return self.error
        if request.headers.get("x-api-key") not in self.keys:
            return FORBIDDEN
        if len(just_before) >= self.requests_a_second or self.requests_left == 0:
            return TOO_MANY
        if self.refuses_next:
            self.refuses_next -= 1
            return TOO_MANY
        if self.requests_left:
            self.requests_left -= 1
        for mbid, error in self.errors.items():
            if mbid in request.path or mbid == request.query.get("artistMbid"):
                return error
        if request.headers.get("accept") != "application/json":
            return Response(200, b"<setlists/>", "application/xml")
        match request.path.strip("/").split("/"):
            case ["rest", "1.0", "artist", mbid, "setlists"]:
                return self._page(request, [s for s in self.shows if s.listed_for == mbid])
            case ["rest", "1.0", "search", "setlists"]:
                # Fuzzy like the real one: one shared word is enough.
                wanted = set(request.query["tourName"].lower().split())
                return self._page(
                    request,
                    [
                        replace(s, sets=[]) if self.search_is_old else s
                        for s in self.shows
                        if s.listed_for == request.query["artistMbid"]
                        and s.tour not in self.search_misses
                        and not (self.search_lags and s.sets)
                        and wanted & set((s.tour or "").lower().split())
                    ],
                )
            case ["rest", "1.0", "search", "artists"]:
                return Response.json(
                    {"type": "artists", "itemsPerPage": 30, "page": 1, "total": 1, "artist": []}
                )
        return self._not_found()

    def _page(self, request: Request, shows: list[Show]) -> Response:
        page = int(request.query.get("p", 1))
        newest_first = sorted(shows, key=lambda show: show.date, reverse=True)
        part = newest_first[(page - 1) * PER_PAGE : page * PER_PAGE]
        if not part:
            return self._not_found()
        return Response.json(
            {
                "type": "setlists",
                "itemsPerPage": PER_PAGE,
                "page": page,
                "total": len(shows),
                "setlist": [show.row() for show in part],
            }
        )

    @staticmethod
    def _not_found() -> Response:
        return Response.json(
            {
                "code": 404,
                "status": "Not Found",
                "message": "not found",
                "timestamp": "2026-07-01T12:00:00.000+0000",
            },
            404,
        )


def _slug(name: str) -> str:
    return "-".join(name.lower().split())


@pytest.fixture
def setlistfm(clock):
    fake = FakeSetlistFm(clock)
    yield fake
    fake.close()
