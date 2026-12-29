"""Fake Plex: plex.tv with its sign-in, and media servers.

The shapes follow the Plex API; every value is made up.
"""

import struct
from dataclasses import dataclass, field
from itertools import count
from urllib.parse import parse_qs
from zlib import compress, crc32

import pytest

from tests.fakes.base import NO_ANSWER, FakeService, Request, Response

# Which outside service each fixture stands in for.
SERVICES = {"plex_tv": "plex_tv", "plex_resources": "plex_tv", "plex_app": "plex_tv"}

NOT_FOUND = Response(404, b"<html><h1>404 Not Found</h1></html>", "text/html")
FAILED = Response(500, b"<html><h1>500 Internal Server Error</h1></html>", "text/html")
OWNER = 1000001  # The Plex account that the servers belong to.
GUEST_TOKEN = "made-up-guest-token-"  # For a server. The number of the account follows.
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
class Album:
    key: str
    title: str
    artist: Artist
    year: int | None
    released: str | None
    formats: tuple[str, ...]
    subformats: tuple[str, ...]

    def details(self) -> dict:
        """What the real one says only about albums that are asked for by their key."""
        row = {
            "ratingKey": self.key,
            "key": f"/library/metadata/{self.key}/children",
            "type": "album",
            "title": self.title,
            "parentRatingKey": self.artist.key,
        }
        if self.year:
            row["year"] = self.year
        if self.released:
            row["originallyAvailableAt"] = self.released
        for name, tags in (("Format", self.formats), ("Subformat", self.subformats)):
            if tags:
                row[name] = [{"id": 125, "tag": tag} for tag in tags]
        return row


@dataclass
class Track:
    key: str
    title: str
    artist: Artist
    on: Album
    year: int | None  # Of the album.
    guid: str | None = None  # None for one that goes with the key.
    performer: str | None = None  # If not the artist of the album.

    @property
    def album(self) -> str:
        return self.on.title

    def row(self) -> dict:
        row = {
            "ratingKey": self.key,
            "key": f"/library/metadata/{self.key}",
            "type": "track",
            "title": self.title,
            "guid": self.guid or f"plex://track/{int(self.key):024x}",
            "parentRatingKey": self.on.key,
            "parentTitle": self.album,
            "grandparentRatingKey": self.artist.key,
            "grandparentTitle": self.artist.name,
            "duration": 45035,
        }
        if self.performer:
            row["originalTitle"] = self.performer
        if self.year:
            row["parentYear"] = self.year
        return row


@dataclass
class Playlist:
    key: str
    title: str
    guid: str
    items: list[tuple[int, Track]]  # Each with its playlistItemID.
    owner: int = OWNER  # Nobody else can see it.
    was_empty: bool = False  # At any time.

    def row(self) -> dict:
        return {
            "ratingKey": self.key,
            "key": f"/playlists/{self.key}/items",
            "guid": self.guid,
            "type": "playlist",
            "title": self.title,
            "summary": "",
            "smart": False,
            "playlistType": "audio",
            "leafCount": len(self.items),
        }

    @property
    def songs(self) -> list[str]:
        return [track.title for _, track in self.items]


@dataclass
class Section:
    key: str
    title: str
    type: str = "artist"
    artists: list[Artist] = field(default_factory=list)
    tracks: list[Track] = field(default_factory=list)


class FakePlexServer(FakeService):
    """A Plex Media Server. It holds one music library, "Music", with key 1."""

    largest_page = 3  # The real one may also send fewer rows than were asked for.

    def __init__(self, name: str = "Sample Server", machine_id: str = "sample-machine-1"):
        self.name = name
        self.machine_id = machine_id
        self.token = "made-up-server-token"
        self.maintenance = False
        self.ignores_artist_filter = False  # A listing of tracks then has those of everyone.
        self.repeats_rows = False  # As when the library changes between two pages.
        self.fails_listings = False  # Of artists.
        self.redirects_to: str | None = None  # Another address, for all but /identity.
        self.sections = {
            "1": Section("1", "Music"),
            "2": Section("2", "Films", type="movie"),
        }
        self.playlists: list[Playlist] = []
        # What goes wrong with changes, by method. A number: how many still work before the
        # others get an error.
        self.changes_left: dict[str, int] = {}
        self.loses_answers_to: set[str] = set()  # These are carried out all the same.
        self.hangs_after_changes = False  # They are carried out, but never answered.
        self._keys = count(17)
        self._item_ids = count(5001)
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

    def add_track(
        self,
        artist: Artist,
        title: str,
        *,
        album: str = "Sample Album",
        year: int | None = 1997,
        released: str | None = None,
        formats: tuple[str, ...] = (),
        subformats: tuple[str, ...] = (),
        library: str = "1",
    ) -> Track:
        """The album's type, such as "EP" or "Live", counts when the album is new."""
        tracks = self.sections[library].tracks
        on = next((t.on for t in tracks if t.artist is artist and t.album == album), None)
        if not on:
            key = str(next(self._keys))
            on = Album(key, album, artist, year, released, formats, subformats)
        track = Track(str(next(self._keys)), title, artist, on, year)
        tracks.append(track)
        return track

    def remove_track(self, track: Track) -> None:
        """Like the real one, this takes it out of every playlist too."""
        for section in self.sections.values():
            section.tracks = [t for t in section.tracks if t is not track]
        for playlist in self.playlists:
            playlist.items = [item for item in playlist.items if item[1] is not track]

    def add_playlist(
        self, title: str, tracks: list[Track], key: str | None = None, owner: int = OWNER
    ) -> Playlist:
        taken = {playlist.key for playlist in self.playlists}
        key = key or next(new for new in map(str, self._keys) if new not in taken)
        items = [(next(self._item_ids), track) for track in tracks]
        guid = f"com.plexapp.agents.none://made-up-{self.machine_id}-{next(self._item_ids)}"
        self.playlists.append(Playlist(key, title, guid, items, owner))
        return self.playlists[-1]

    @property
    def playlist_names(self) -> list[str]:
        return [playlist.title for playlist in self.playlists]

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
        account = self._account_of(request)
        if account is None:
            return UNAUTHORIZED
        if request.method != "GET":
            assert "+" not in request.raw_query  # The real one doesn't read it as a space.
            left = self.changes_left.get(request.method)
            if left == 0:
                return FAILED
            if left:
                self.changes_left[request.method] -= 1
        if request.path.startswith("/playlists"):
            answer = self._playlist_request(request, account)
            if self.hangs_after_changes and request.method != "GET":
                self._released.wait(30)
            return NO_ANSWER if request.method in self.loses_answers_to else answer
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
                albums = {t.on.key: t.on for s in self.sections.values() for t in s.tracks}
                rows += [albums[key].details() for key in keys.split(",") if key in albums]
                rows += [
                    {**track.row(), "librarySectionID": int(section.key)}
                    for section in self.sections.values()
                    for track in section.tracks
                    if track.key in keys.split(",")
                ]
                return _container(Metadata=rows) if rows else NOT_FOUND
            case ["photo", ":", "transcode"]:
                pictures = [a.picture for s in self.sections.values() for a in s.artists]
                if request.query["url"] in pictures:
                    return Response(
                        200, _png(pictures.index(request.query["url"]) % 256), "image/png"
                    )
        return NOT_FOUND

    def _account_of(self, request: Request) -> int | None:
        token = request.headers.get("x-plex-token", "")
        if token == self.token:
            return OWNER
        return int(token.removeprefix(GUEST_TOKEN)) if token.startswith(GUEST_TOKEN) else None

    def _playlist_request(self, request: Request, account: int) -> Response:
        own = [playlist for playlist in self.playlists if playlist.owner == account]
        path = request.path.strip("/").split("/")[1:]
        if not path:
            if request.method == "GET":
                assert request.query.get("playlistType") == "audio"
                return self._page(request, [playlist.row() for playlist in own])
            assert (request.query["type"], request.query["smart"]) == ("audio", "0")
            tracks = self._tracks_of(request)
            playlist = self.add_playlist(request.query["title"], tracks, owner=account)
            return _container(Metadata=[playlist.row()])
        playlist = next((p for p in own if p.key == path[0]), None)
        if not playlist:
            return NOT_FOUND
        ids = [item_id for item_id, _ in playlist.items]
        match request.method, path[1:]:
            case "GET", []:
                return _container(Metadata=[playlist.row()])
            case "PUT", []:
                playlist.title = request.query["title"]
                return Response()
            case "GET", ["items"]:
                rows = [{**track.row(), "playlistItemID": i} for i, track in playlist.items]
                return self._page(request, rows)
            case "PUT", ["items"]:
                playlist.items += [(next(self._item_ids), t) for t in self._tracks_of(request)]
            case "DELETE", ["items", item_id] if int(item_id) in ids:
                del playlist.items[ids.index(int(item_id))]
            case "PUT", ["items", item_id, "move"] if int(item_id) in ids:
                item = playlist.items.pop(ids.index(int(item_id)))
                after = request.query.get("after")
                ids = [i for i, _ in playlist.items]
                playlist.items.insert(ids.index(int(after)) + 1 if after else 0, item)
            case _:
                return NOT_FOUND
        playlist.was_empty |= not playlist.items
        return _container(Metadata=[playlist.row()])

    def _tracks_of(self, request: Request) -> list[Track]:
        root = f"server://{self.machine_id}/com.plexapp.plugins.library/library/metadata/"
        assert request.query["uri"].startswith(root)
        keys = request.query["uri"].removeprefix(root).split(",")
        tracks = {track.key: track for s in self.sections.values() for track in s.tracks}
        return [tracks[key] for key in keys if key in tracks]

    def _listing(self, request: Request, section: Section) -> Response:
        if request.query["type"] == "10":
            of_artist = request.query.get("artist.id")
            title = request.query.get("title")
            assert of_artist or title, "the whole library is a lot to ask for"
            tracks = [
                track
                for track in section.tracks
                if (not of_artist or self.ignores_artist_filter or track.artist.key == of_artist)
                and (not title or title.lower() in track.title.lower())
            ]
            return self._page(request, [track.row() for track in tracks])
        assert request.query["type"] == "8", "only artists and tracks so far"
        if self.fails_listings:
            return FAILED
        artists = sorted(section.artists, key=lambda artist: artist.name.lower())
        if self.repeats_rows and request.headers.get("x-plex-container-start", "0") != "0":
            artists = [artists[0], *artists]
        with_ids = request.query.get("includeGuids") == "1"
        return self._page(request, [a.row(with_ids and a.id_in_listing) for a in artists])

    def _page(self, request: Request, rows: list[dict]) -> Response:
        start = int(request.headers.get("x-plex-container-start", 0))
        size = int(request.headers.get("x-plex-container-size", self.largest_page))
        part = rows[start : start + min(size, self.largest_page)]
        paging = {"size": len(part), "totalSize": len(rows), "offset": start}
        if not part:
            return _container(**paging)  # Without "Metadata", like the real one.
        return _container(**paging, Metadata=part)


class FakePlexTv(FakeService):
    """plex.tv, with one account until a test adds more."""

    def __init__(self):
        self.accounts = {
            "made-up-account-token": {
                "id": OWNER,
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
                        "address": server.host,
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
                account = self.accounts[token]["id"]
                servers = self.servers
                if account != OWNER:
                    own = {"owned": False, "accessToken": f"{GUEST_TOKEN}{account}"}
                    servers = [{**server, **own} for server in servers]
                player = {"name": "Phone", "provides": "client,player", "clientIdentifier": "p"}
                return Response.json([player, *servers])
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
