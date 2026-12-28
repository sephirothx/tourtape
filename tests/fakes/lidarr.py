"""Fake Lidarr. The shapes follow its source code; every value is made up.

Tests type its address into Tourtape as a user would, so it is in no SERVICES.
"""

import json
from dataclasses import dataclass, field
from itertools import count
from uuid import NAMESPACE_URL, uuid5

import pytest

from tests.fakes.base import NO_ANSWER, FakeService, Request, Response

KEY = "made-up-lidarr-key"


@dataclass
class Artist:
    id: int
    mbid: str
    name: str
    monitored: bool

    def row(self) -> dict:
        return {
            "id": self.id,
            "artistName": self.name,
            "foreignArtistId": self.mbid,
            "monitored": self.monitored,
            "status": "continuing",
            "ended": False,
            "metadataProfileId": 1,
            "qualityProfileId": 1,
        }


@dataclass
class Album:
    id: int
    artist: Artist
    title: str
    songs: list[str]
    type: str
    secondary: list[str]
    released: str | None
    monitored: bool
    files: set[str] = field(default_factory=set)  # The songs that Lidarr has.
    mbid: str = ""

    def row(self) -> dict:
        # What is null in Lidarr is left out.
        row = {
            "id": self.id,
            "title": self.title,
            "artistId": self.artist.id,
            "foreignAlbumId": self.mbid,
            "monitored": self.monitored,
            "anyReleaseOk": True,
            "albumType": self.type,
            "secondaryTypes": self.secondary,
            "duration": 3200000,
            "mediumCount": 1,
            "releases": [{"id": self.id * 10, "albumId": self.id, "monitored": True}],
        }
        if self.released:
            row["releaseDate"] = f"{self.released}T00:00:00Z"
        return row

    def tracks(self) -> list[dict]:
        return [
            {
                "id": self.id * 100 + number,
                "artistId": self.artist.id,
                "albumId": self.id,
                "title": title,
                "trackNumber": str(number),
                "absoluteTrackNumber": number,
                "mediumNumber": 1,
                "hasFile": title in self.files,
                "trackFileId": int(title in self.files),
                "duration": 245000,
                "explicit": False,
            }
            for number, title in enumerate(self.songs, 1)
        ]


class FakeLidarr(FakeService):
    def __init__(self):
        self.key = KEY
        self.app_name = "Lidarr"
        self.base = ""  # The URL base, such as "/lidarr".
        self.redirects_to = ""  # Where a request without the URL base is sent. "": here.
        self.artists: list[Artist] = []
        self.albums: list[Album] = []
        self.searches: list[list[str]] = []  # The titles of the albums in each search.
        # What goes wrong, by the method and the end of the path, such as "PUT /album/monitor".
        self.errors: dict[str, Response] = {}
        self.loses_answers_to: set[str] = set()  # The same, but these are carried out.
        self._ids = count(7)
        super().__init__()

    @property
    def address(self) -> str:
        return self.url + self.base

    @property
    def sent(self) -> list[str]:
        """Everything that was sent to change something."""
        return [f"{r.method} {r.path}" for r in self.requests if r.method != "GET"]

    @property
    def monitored(self) -> list[str]:
        return [album.title for album in self.albums if album.monitored]

    def add_artist(self, artist, *, monitored: bool = True) -> Artist:
        """`artist` is one of the fake Plex."""
        added = Artist(next(self._ids), artist.mbid.upper(), artist.name, monitored)
        self.artists.append(added)
        return added

    def add_album(
        self,
        artist: Artist,
        title: str,
        songs: list[str],
        released: str | None = "1997-05-21",
        *,
        type: str = "Album",
        secondary: tuple[str, ...] = (),
        monitored: bool = False,
    ) -> Album:
        number = next(self._ids)
        album = Album(number, artist, title, songs, type, list(secondary), released, monitored)
        album.mbid = str(uuid5(NAMESPACE_URL, f"{artist.mbid} {title} {number}"))
        self.albums.append(album)
        return album

    def handle(self, request: Request) -> Response:
        if self.base and not request.path.startswith(f"{self.base}/"):
            place = f"{self.redirects_to}{self.base}{request.path}"
            return Response(307, headers={"Location": place})
        path = request.path.removeprefix(self.base)
        if path == "/ping":
            return Response.json({"status": "OK"})
        if request.headers.get("x-api-key") != self.key:
            return Response(401)
        for name, error in self.errors.items():
            method, end = name.split(" ")
            if request.method == method and f"{path}?{request.raw_query}".find(end) >= 0:
                return error
        response = self._answer(request, path.removeprefix("/api/v1"))
        if f"{request.method} {path.removeprefix('/api/v1')}" in self.loses_answers_to:
            return NO_ANSWER
        return response

    def _answer(self, request: Request, path: str) -> Response:
        query = request.query
        match request.method, path.strip("/").split("/"):
            case "GET", ["system", "status"]:
                return Response.json(
                    {"appName": self.app_name, "version": "3.0.0.0", "urlBase": self.base}
                )
            case "GET", ["artist"]:
                wanted = query["mbId"].lower()
                return Response.json([a.row() for a in self.artists if a.mbid.lower() == wanted])
            case "GET", ["track"]:
                return Response.json(
                    [
                        track
                        for album in self.albums
                        if album.artist.id == int(query["artistId"])
                        for track in album.tracks()
                    ]
                )
            case "GET", ["album"]:
                return Response.json(
                    [a.row() for a in self.albums if a.artist.id == int(query["artistId"])]
                )
            case "GET", ["album", number]:
                found = [a.row() for a in self.albums if a.id == int(number)]
                return Response.json(found[0]) if found else _not_found()
            case "PUT", ["album", "monitor"]:
                body = self._body(request)
                albums = [a for a in self.albums if a.id in body["albumIds"]]
                for album in albums:
                    album.monitored = body["monitored"]
                return Response.json([a.row() for a in albums], 202)
            case "POST", ["command"]:
                body = self._body(request)
                assert body["name"] == "AlbumSearch"
                self.searches.append([a.title for a in self.albums if a.id in body["albumIds"]])
                return Response.json(
                    {
                        "id": 900,
                        "name": "AlbumSearch",
                        "commandName": "Album Search",
                        "status": "queued",
                        "result": "unknown",
                        "trigger": "manual",
                        "body": {"albumIds": body["albumIds"]},
                    },
                    201,
                )
        return _not_found()

    @staticmethod
    def _body(request: Request) -> dict:
        assert request.headers["content-type"].startswith("application/json")
        return json.loads(request.body)


def _not_found() -> Response:
    return Response.json({"message": "NotFound", "description": "at NzbDrone.Core.Made.Up"}, 404)


FAILED = Response.json({"message": "Oops", "description": "at NzbDrone.Core.Made.Up"}, 500)


@pytest.fixture
def lidarr():
    fake = FakeLidarr()
    yield fake
    fake.close()


@pytest.fixture
def other_lidarr():
    fake = FakeLidarr()
    yield fake
    fake.close()
