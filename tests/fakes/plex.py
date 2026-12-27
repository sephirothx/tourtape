"""Fake Plex: plex.tv with its sign-in, and media servers.

The shapes follow the Plex API; every value is made up.
"""

import struct
from dataclasses import dataclass, field
from itertools import count
from urllib.parse import parse_qs
from zlib import compress, crc32

import pytest

from tests.fakes.base import FakeService, Request, Response

# Which outside service each fixture stands in for.
SERVICES = {"plex_tv": "plex_tv", "plex_resources": "plex_tv", "plex_app": "plex_tv"}

NOT_FOUND = Response(404, b"<html><h1>404 Not Found</h1></html>", "text/html")
UNAUTHORIZED = Response(401, b"<html><h1>401 Unauthorized</h1></html>", "text/html")


def _png(shade: int) -> bytes:
    """A picture of one grey pixel."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", crc32(kind + data))

    header = struct.pack(">IIBBBBB", 1, 1, 8, 0, 0, 0, 0)
    pixels = compress(bytes([0, shade]))
    return b"\x89PNG\r\n\x1a\n" + b"".join(
        [chunk(b"IHDR", header), chunk(b"IDAT", pixels), chunk(b"IEND", b"")]
    )


@dataclass
class Artist:
    name: str
    mbid: str | None
    key: str
    picture: str | None
    id_in_listing: bool = True

    def row(self, with_ids: bool) -> dict:
        row = {
            "ratingKey": self.key,
            "key": f"/library/metadata/{self.key}/children",
            "guid": f"plex://artist/{int(self.key):024x}" if self.mbid else f"local://{self.key}",
            "type": "artist",
            "title": self.name,
        }
        if self.picture:
            row["thumb"] = self.picture
        if self.mbid and with_ids:
            row["Guid"] = [{"id": f"mbid://{self.mbid}"}]
        return row


@dataclass
class Section:
    key: str
    title: str
    type: str = "artist"
    artists: list[Artist] = field(default_factory=list)


class FakePlexServer(FakeService):
    """A Plex Media Server. It holds one music library, "Music", with key 1."""

    largest_page = 3  # The real one may also send fewer rows than were asked for.

    def __init__(self, name: str = "Sample Server", machine_id: str = "sample-machine-1"):
        self.name = name
        self.machine_id = machine_id
        self.token = "made-up-server-token"
        self.maintenance = False
        self.repeats_rows = False  # As when the library changes between two pages.
        self.redirects_to: str | None = None  # Another address, for all but /identity.
        self.sections = {
            "1": Section("1", "Music"),
            "2": Section("2", "Films", type="movie"),
        }
        self._keys = count(17)
        super().__init__()

    @property
    def tokens_received(self) -> list[str]:
        return [r.headers["x-plex-token"] for r in self.requests if "x-plex-token" in r.headers]

    def add_library(self, key: str, title: str) -> None:
        self.sections[key] = Section(key, title)

    def add_artist(
        self,
        name: str,
        mbid: str | None = "",
        *,
        picture: bool = True,
        id_in_listing: bool = True,
        library: str = "1",
    ) -> Artist:
        """Pass mbid=None for an artist that Plex couldn't match."""
        key = str(next(self._keys))
        if mbid == "":
            mbid = f"{int(key):08d}-1111-4111-8111-111111111111"
        thumb = f"/library/metadata/{key}/thumb/1790000000" if picture else None
        artist = Artist(name, mbid, key, thumb, id_in_listing)
        self.sections[library].artists.append(artist)
        return artist

    def handle(self, request: Request) -> Response:
        if self.maintenance:
            error = {"code": 503, "title": "Maintenance", "state": "databaseMigration"}
            response = Response.json({"Response": error}, 503)
            response.headers["Retry-After"] = "5"
            return response
        if request.path == "/identity":
            return _container(claimed=True, machineIdentifier=self.machine_id, version="1.43.5.0")
        if self.redirects_to:
            return Response(302, headers={"Location": self.redirects_to + request.path})
        if request.headers.get("x-plex-token") != self.token:
            return UNAUTHORIZED
        match request.path.strip("/").split("/"):
            case ["library", "sections"]:
                return _container(
                    Directory=[
                        {"key": s.key, "type": s.type, "title": s.title}
                        for s in self.sections.values()
                    ]
                )
            case ["library", "sections", key, "all"] if key in self.sections:
                return self._listing(request, self.sections[key])
            case ["library", "metadata", keys]:
                rows = [
                    artist.row(with_ids=True)
                    for section in self.sections.values()
                    for artist in section.artists
                    if artist.key in keys.split(",")
                ]
                return _container(Metadata=rows) if rows else NOT_FOUND
            case ["photo", ":", "transcode"]:
                pictures = [a.picture for s in self.sections.values() for a in s.artists]
                if request.query["url"] in pictures:
                    return Response(
                        200, _png(pictures.index(request.query["url"]) % 256), "image/png"
                    )
        return NOT_FOUND

    def _listing(self, request: Request, section: Section) -> Response:
        assert request.query["type"] == "8", "only artists so far"
        artists = sorted(section.artists, key=lambda artist: artist.name.lower())
        start = int(request.headers.get("x-plex-container-start", 0))
        size = int(request.headers.get("x-plex-container-size", self.largest_page))
        if self.repeats_rows and start:
            artists = [artists[0], *artists]
        part = artists[start : start + min(size, self.largest_page)]
        with_ids = request.query.get("includeGuids") == "1"
        paging = {"size": len(part), "totalSize": len(artists), "offset": start}
        if not part:
            return _container(**paging)  # Without "Metadata", like the real one.
        rows = [artist.row(with_ids and artist.id_in_listing) for artist in part]
        return _container(**paging, Metadata=rows)


class FakePlexTv(FakeService):
    """plex.tv, with one account until a test adds more."""

    def __init__(self):
        self.accounts = {
            "made-up-account-token": {
                "id": 1000001,
                "uuid": "aaaabbbbccccdddd",
                "username": "sample-user",
                "title": "Sample User",
                "email": "sample@example.test",
            }
        }
        self.pins: dict[str, dict] = {}
        self.servers: list[dict] = []
        self._ids = count(100000001)
        super().__init__()

    def offer(
        self,
        server: FakePlexServer,
        addresses: list[str] | None = None,
        *,
        names_blocked: bool = False,
        https_required: bool = False,
    ) -> None:
        """Lists a server for the account, at its real address unless others are given.

        With `names_blocked`, the host names that Plex made for the server lead nowhere, but
        its plain address and port work. Some home routers cause this.
        """
        self.servers = [s for s in self.servers if s["clientIdentifier"] != server.machine_id]
        self.servers.append(
            {
                "name": server.name,
                "product": "Plex Media Server",
                "provides": "server",
                "clientIdentifier": server.machine_id,
                "owned": True,
                "accessToken": server.token,
                "httpsRequired": https_required,
                "connections": [
                    {
                        "protocol": "http",
                        "address": "127.0.0.1",
                        "port": int(address.rpartition(":")[2]),
                        "uri": "http://127.0.0.1:1" if names_blocked else address,
                        "local": True,
                        "relay": False,
                        "IPv6": False,
                    }
                    for address in addresses or [server.url]
                ],
            }
        )

    def approve(self, code: str, token: str = "made-up-account-token") -> None:
        """The user signs in on the Plex page that was opened with this code."""
        [pin] = [pin for pin in self.pins.values() if pin["code"] == code]
        pin["authToken"] = token

    def expire_pins(self) -> None:
        self.pins.clear()

    def handle(self, request: Request) -> Response:
        client = request.headers.get("x-plex-client-identifier")
        if not client:
            return Response(400, b"<h1>400 Bad Request</h1>", "text/html")
        token = request.headers.get("x-plex-token")
        match request.method, request.path.strip("/").split("/"):
            case "POST", ["api", "v2", "pins"]:
                fields = {k: v[-1] for k, v in parse_qs(request.body).items()} | request.query
                assert fields.get("strong") == "true"
                number = next(self._ids)
                pin = {"id": number, "code": f"madeupcode{number}", "authToken": None}
                self.pins[str(number)] = {**pin, "client": client}
                return Response.json(pin, 201)
            case "GET", ["api", "v2", "pins", number]:
                pin = self.pins.get(number)
                if not pin or pin["client"] != client:
                    return Response.json({"errors": [{"code": 1020, "status": 404}]}, 404)
                return Response.json({k: v for k, v in pin.items() if k != "client"})
            case "GET", ["api", "v2", "user"]:
                if account := self.accounts.get(token):
                    return Response.json({**account, "authToken": token})
                return Response.json({"errors": [{"code": 1001, "status": 401}]}, 401)
            case "GET", ["api", "v2", "resources"]:
                if token not in self.accounts:
                    return Response.json({"errors": [{"code": 1001, "status": 401}]}, 401)
                player = {"name": "Phone", "provides": "client,player", "clientIdentifier": "p"}
                return Response.json([player, *self.servers])
        return NOT_FOUND


def _container(**content) -> Response:
    return Response.json({"MediaContainer": {"size": 0, **content}})


@pytest.fixture
def plex_tv():
    fake = FakePlexTv()
    yield fake
    fake.close()


@pytest.fixture
def add_plex_server():
    """Starts more Plex servers, for tests that need another than `plex`."""
    started = []

    def add(name: str, machine_id: str) -> FakePlexServer:
        started.append(FakePlexServer(name, machine_id))
        return started[-1]

    yield add
    for fake in started:
        fake.close()


@pytest.fixture
def plex(plex_tv, add_plex_server):
    """The user's Plex server, which plex.tv knows about."""
    fake = add_plex_server("Sample Server", "sample-machine-1")
    plex_tv.offer(fake)
    return fake
