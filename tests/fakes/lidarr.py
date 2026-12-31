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
    is_new: bool = False  # Lidarr is still reading what albums they have.
    add_options: dict = field(default_factory=lambda: {"monitor": "none"})  # Used once it did.

    def row(self) -> dict:
        row = {
            "id": self.id,
            "artistName": self.name,
            "foreignArtistId": self.mbid,
            "monitored": self.monitored,
            "status": "continuing",
            "ended": False,
            "metadataProfileId": 1,
            "qualityProfileId": 1,
        }
        if self.is_new:
            row["addOptions"] = self.add_options
        return row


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
    is_read: bool = True  # Whether Lidarr knows its editions. Without them it grabs nothing.
    searched: str | None = None  # When indexers were last asked about it.
    search_flag: bool = False  # Lidarr searches for it after the next scan of its artist.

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
            "releases": [{"id": self.id * 10, "albumId": self.id, "monitored": True}]
            if self.is_read
            else [],
            "statistics": {
                "trackFileCount": len(self.files),
                "trackCount": len(self.songs),
                "totalTrackCount": len(self.songs),
                "sizeOnDisk": 0,
            },
        }
        if self.searched:
            row["lastSearchTime"] = self.searched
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
        # What its metadata service has, by ID: an album to add, such as MusicBrainz knows too.
        self.known: dict[str, dict] = {}
        self.folders = [
            {
                "id": 1,
                "name": "Music",
                "path": "/music",
                "defaultMetadataProfileId": 4,
                "defaultQualityProfileId": 3,
                "defaultMonitorOption": "all",
                "defaultNewItemMonitorOption": "all",
                "defaultTags": [],
                "accessible": True,
            }
        ]
        self.added: list[dict] = []  # What was sent to add an album.
        self.commands: list[dict] = []  # Its tasks of the last minutes, as it lists them.
        self._as_read: dict[int, dict[int, bool]] = {}
        self.indexers = 1  # How many are on for automatic searches.
        self.read_lately = False  # Whether it read all its artists in the last hours.
        self.is_slow = False  # Then what it has to do waits for `finish`.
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

    def can_find(self, artist, mbid: str, title: str) -> None:
        """Lets Lidarr find an album that it doesn't have. `artist` is one of the fake Plex."""
        self.known[mbid] = {
            "title": title,
            "foreignAlbumId": mbid,
            "albumType": "Album",
            "secondaryTypes": [],
            "monitored": False,
            "artist": {"artistName": artist.name, "foreignArtistId": artist.mbid},
        }

    def finish(self) -> None:
        """Lidarr gets to the tasks that wait."""
        for command in self.commands:
            if command["status"] != "completed":
                self._carry_out(command)

    def finish_adding(self, artist: Artist) -> None:
        """What Lidarr does once it has read a new artist and looked through the music folder. With
        a large one, that is long after it was asked."""
        options, artist.is_new = artist.add_options, False
        theirs = [album for album in self.albums if album.artist is artist]
        wanted = options.get("albumsToMonitor")
        for album in theirs:
            album.monitored = album.mbid in wanted if wanted else options.get("monitor") == "all"
        if options.get("searchForMissingAlbums"):
            found = [a for a in theirs if a.monitored and a.is_read and not a.files]
            self._search(found)

    def rescan(self, artist: Artist) -> None:
        """A scan of this artist's folder, such as after a refresh days later."""
        flagged = [a for a in self.albums if a.artist is artist and a.search_flag]
        for album in flagged:
            album.search_flag = False
        self._search(flagged)

    def _search(self, albums: list[Album]) -> None:
        if not self.indexers:
            return
        for album in albums:
            self.searches.append([album.title])
            album.searched = f"2026-07-01T12:00:{len(self.searches):02}Z"

    def _push(self, name: str, **body) -> dict:
        """The same task isn't queued twice."""
        for command in self.commands:
            if (command["name"], command["body"]) == (name, body) and (
                command["status"] != "completed"
            ):
                return command
        command = {
            "id": next(self._ids),
            "name": name,
            "commandName": name,
            "status": "started",
            "result": "unknown",
            "trigger": "manual",
            "body": body,
        }
        self.commands.append(command)
        # It reads its albums now, and saves them whole at the end. A change in between is lost.
        self._as_read[command["id"]] = {
            album.id: album.monitored
            for album in self.albums
            if name == "RefreshArtist" and album.artist.id in body["artistIds"]
        }
        if not self.is_slow:
            self._carry_out(command)
        return command

    def _carry_out(self, command: dict) -> None:
        body = command["body"]
        for album in self.albums:
            album.monitored = self._as_read[command["id"]].get(album.id, album.monitored)
            if album.artist.id in body.get("artistIds", ()) or album.id == body.get("albumId"):
                album.is_read = True
        if command["name"] == "AlbumSearch":
            self._search([a for a in self.albums if a.id in body["albumIds"]])
        command["status"] = "completed"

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
            case "GET", ["album"] if "foreignAlbumId" in query:
                return Response.json(
                    [a.row() for a in self.albums if a.mbid == query["foreignAlbumId"]]
                )
            case "GET", ["album", "lookup"]:
                found = self.known.get(query["term"].removeprefix("lidarr:"))
                return Response.json([found] if found else [])
            case "GET", ["rootfolder"]:
                return Response.json(self.folders)
            case "POST", ["album"]:
                return self._add(self._body(request))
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
            case "GET", ["command"]:
                return Response.json(self.commands)
            case "POST", ["command"]:
                body = self._body(request)
                name = body.pop("name")
                assert name in ("AlbumSearch", "RefreshAlbum")
                return Response.json(self._push(name, **body), 201)
        return _not_found()

    def _add(self, body: dict) -> Response:
        """As the real one, but it never gets to the artist's other albums.

        It searches for nothing now. For an artist that it has, `searchForNewAlbum` is only a flag
        that waits for the next scan of this artist, and adding an album usually starts none.
        """
        if any(album.mbid == body["foreignAlbumId"] for album in self.albums):
            return Response.json([{"errorMessage": "This album has already been added."}], 400)
        self.added.append(body)
        wanted = body["artist"]
        mbid = wanted["foreignArtistId"]
        artist = next((a for a in self.artists if a.mbid.lower() == mbid.lower()), None)
        if not artist:
            assert wanted["rootFolderPath"] in [folder["path"] for folder in self.folders]
            assert wanted["qualityProfileId"]
            assert wanted["metadataProfileId"]
            artist = Artist(next(self._ids), mbid, wanted["artistName"], wanted["monitored"])
            artist.is_new, artist.add_options = True, wanted["addOptions"]
            self.artists.append(artist)
        album = self.add_album(artist, body["title"], [], monitored=body["monitored"])
        album.mbid = body["foreignAlbumId"]
        album.is_read = False
        # With a new artist, Lidarr drops this flag if it is to search for all of theirs.
        album.search_flag = body["addOptions"]["searchForNewAlbum"] and not (
            "id" not in wanted and wanted["addOptions"]["searchForMissingAlbums"]
        )
        if self.read_lately and "id" in wanted:
            self._push("RefreshAlbum", albumId=album.id, isNewAlbum=True)
        else:
            self._push("RefreshArtist", artistIds=[artist.id], isNewArtist=False)
        return Response.json(album.row(), 201)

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
