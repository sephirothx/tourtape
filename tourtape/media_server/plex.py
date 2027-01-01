"""Plex, as a media server."""

import logging
import re
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from functools import wraps
from time import monotonic
from typing import Any
from unicodedata import normalize
from urllib.parse import quote, urlencode, urlsplit

import httpx2

from tourtape import __version__
from tourtape.media_server import (
    Account,
    AlbumKind,
    Connection,
    LibraryArtist,
    Link,
    MediaServerError,
    MusicLibrary,
    Picture,
    Playlist,
    Server,
    SignIn,
    SignInExpired,
    SignInNeeded,
    Track,
    Unreachable,
)
from tourtape.outside import http_client
from tourtape.runtime import Runtime
from tourtape.spelling import simple

log = logging.getLogger(__name__)

PAGE_SIZE = 200
MOST_TRIES = 5  # For a listing that gets shorter while it is read.
DETAILS_AT_ONCE = 50
WAIT_FOR_BETTER = 1  # Seconds, once the server answered at one address.
TRACKS_AT_ONCE = 100  # The IDs go into the address, which must not get too long.
MBID = re.compile(r"mbid://([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.IGNORECASE)
# Of the formats and subformats of an album. The others count as a studio album.
ALBUM_KINDS = {
    "ep": AlbumKind.EP_OR_SINGLE,
    "single": AlbumKind.EP_OR_SINGLE,
    "compilation": AlbumKind.COMPILATION,
    "live": AlbumKind.LIVE,
    "broadcast": AlbumKind.LIVE,
    "demo": AlbumKind.OTHER,
    "remix": AlbumKind.OTHER,
    "dj-mix": AlbumKind.OTHER,
}
PICTURE_TYPES = ("image/jpeg", "image/png", "image/webp", "image/gif")


def _explains_nonsense[**P, R](method: Callable[P, R]) -> Callable[P, R]:
    """Answers can lack what the documentation promises. The user then gets a message."""

    @wraps(method)
    def explained(*args: P.args, **kwargs: P.kwargs) -> R:
        try:
            return method(*args, **kwargs)
        except (AttributeError, LookupError, TypeError, ValueError) as error:
            log.exception("Unexpected answer")
            raise Unreachable("Tourtape doesn't understand the answer of Plex.") from error

    return explained


class Plex:
    name = "Plex"
    address_example = "tower.example.ts.net:32400"

    def __init__(self, runtime: Runtime, installation_id: str):
        self._plex_tv = runtime.service_url("plex_tv", "https://plex.tv")
        self._resources = runtime.service_url("plex_resources", "https://clients.plex.tv")
        self._plex_app = runtime.service_url("plex_app", "https://app.plex.tv")
        self._installation_id = installation_id
        self._http = http_client(
            httpx2.Timeout(runtime.timeout_seconds, connect=min(5, runtime.timeout_seconds)),
            {
                "Accept": "application/json",
                "X-Plex-Client-Identifier": installation_id,
                "X-Plex-Product": "Tourtape",
                "X-Plex-Version": __version__,
            },
        )

    # Signing in

    @_explains_nonsense
    def start_sign_in(self, return_url: str) -> SignIn:
        pin = self._ask_plex_tv("POST", f"{self._plex_tv}/api/v2/pins", params={"strong": "true"})
        query = urlencode(
            {
                "clientID": self._installation_id,
                "code": pin["code"],
                "context[device][product]": "Tourtape",
                "forwardUrl": return_url,
            },
            quote_via=quote,
        )
        return SignIn(id=str(pin["id"]), url=f"{self._plex_app}/auth#?{query}")

    @_explains_nonsense
    def finish_sign_in(self, sign_in_id: str) -> Account | None:
        url = f"{self._plex_tv}/api/v2/pins/{quote(sign_in_id, safe='')}"
        response = self._send("GET", url, "plex.tv")
        if response.status_code in (400, 404, 410):
            raise SignInExpired("The sign-in took too long. Please start again.")
        token = _json(response, "plex.tv").get("authToken")
        if not token:
            return None
        user = self._ask_plex_tv("GET", f"{self._plex_tv}/api/v2/user", token=token)
        return Account(
            id=str(user["id"]), name=user.get("title") or user.get("username") or "", token=token
        )

    # Finding the server

    @_explains_nonsense
    def servers(self, account: Account) -> list[Server]:
        return [
            Server(id=found["clientIdentifier"], name=found["name"], owned=_flag(found, "owned"))
            for found in self._find_servers(account)
        ]

    @_explains_nonsense
    def connect(self, account: Account, server_id: str, address: str | None) -> Connection:
        found = next(
            (s for s in self._find_servers(account) if s["clientIdentifier"] == server_id), None
        )
        if not found:
            raise MediaServerError("Your Plex account no longer has this server.")
        name = found["name"]
        if address:
            working = _tidy_address(address)
            self._check_address(working, server_id, name)
        else:
            working = self._first_working(_addresses(found), server_id, name)
        return Connection(
            account=account,
            server_id=server_id,
            server_name=name,
            address=working,
            address_typed=bool(address),
            token=found["accessToken"],
        )

    @_explains_nonsense
    def reconnect(self, connection: Connection) -> Connection:
        if not connection.address_typed:
            # Choose again each time, so that a fallback such as the relay isn't kept for good.
            try:
                return self.connect(connection.account, connection.server_id, None)
            except Unreachable:
                pass  # It may be plex.tv that is down, which doesn't matter here.
        self._check_address(connection.address, connection.server_id, connection.server_name)
        return connection

    def _find_servers(self, account: Account) -> list[dict]:
        found = self._ask_plex_tv(
            "GET",
            f"{self._resources}/api/v2/resources",
            params={"includeHttps": "1", "includeRelay": "1", "includeIPv6": "1"},
            token=account.token,
            expect=list,
        )
        return [
            resource
            for resource in found
            if "server" in resource.get("provides", "").split(",")
            and all(resource.get(key) for key in ("clientIdentifier", "name", "accessToken"))
        ]

    def _first_working(self, addresses: list[str], server_id: str, name: str) -> str:
        """The first address in the list where the server answers. All are tried at once.

        Once one answers, those before it get only a moment more. Plex also lists addresses that
        nobody can reach from here, such as those of other Docker networks.
        """

        def works(address: str) -> bool:
            try:
                self._check_address(address, server_id, name)
            except Unreachable:
                return False
            return True

        pool = ThreadPoolExecutor(max_workers=max(1, len(addresses)))
        try:
            tries = [pool.submit(works, address) for address in addresses]
            open_tries, deadline = set(tries), None
            while True:
                left = None if deadline is None else max(deadline - monotonic(), 0)
                done, open_tries = wait(open_tries, left, FIRST_COMPLETED)
                worked = [t.done() and not t.exception() and t.result() for t in tries]
                working = worked.index(True) if True in worked else None
                if working is None:
                    if not open_tries:
                        break
                    continue
                if not done or open_tries.isdisjoint(tries[:working]):
                    return addresses[working]
                deadline = deadline or monotonic() + WAIT_FOR_BETTER
            for one in tries:
                one.result()  # Raises what is more than a dead address.
        finally:
            pool.shutdown(wait=False, cancel_futures=True)
        raise Unreachable(
            f"Tourtape can't reach the Plex server {name} at any address that Plex knows. "
            "You can type its address yourself."
        )

    def _check_address(self, address: str, server_id: str, name: str) -> None:
        """Makes sure that the right server answers at an address. This never sends a token."""
        where = f"the Plex server {name} at {address}"
        response = self._send("GET", f"{address}/identity", where, quick=True)
        try:
            answer = _container(response, where)
        except MediaServerError:
            if response.is_server_error:
                raise  # Plex answers like this while it starts.
            answer = {}  # Whatever this is, it isn't the server.
        if answer.get("machineIdentifier") != server_id:
            raise Unreachable(
                f"Something answers at {address}, but it isn't the Plex server {name}."
            )

    # Reading the library

    @_explains_nonsense
    def music_libraries(self, connection: Connection) -> list[MusicLibrary]:
        sections = self._ask_server(connection, "/library/sections").get("Directory", [])
        return [
            MusicLibrary(id=str(section["key"]), name=section["title"])
            for section in sections
            if section.get("type") == "artist"
        ]

    @_explains_nonsense
    def artists(self, connection: Connection, library_id: str) -> list[LibraryArtist]:
        rows = self._ask_for_all(
            connection,
            f"/library/sections/{quote(library_id, safe='')}/all",
            {"type": "8", "includeGuids": "1", "sort": "titleSort"},
        )
        # Not every listing includes the IDs, so ask again before an artist counts as without one.
        without = [str(row["ratingKey"]) for row in rows if not _mbid(row)]
        details = self._details(connection, without)
        return [
            LibraryArtist(
                media_id=str(row["ratingKey"]),
                mbid=_mbid(row) or _mbid(details.get(str(row["ratingKey"]), {})),
                name=row["title"],
                picture=row.get("thumb"),
            )
            for row in rows
        ]

    @_explains_nonsense
    def tracks(self, connection: Connection, library_id: str, artist_id: str) -> list[Track]:
        rows = self._ask_for_all(
            connection,
            f"/library/sections/{quote(library_id, safe='')}/all",
            {"type": "10", "artist.id": artist_id},
        )
        rows = [
            row
            for row in rows
            # In case a server ignores the filter: a wrong song is worse than a missing one.
            if row.get("title") and str(row.get("grandparentRatingKey", artist_id)) == artist_id
        ]
        return self._with_albums(connection, rows)

    @_explains_nonsense
    def track(self, connection: Connection, library_id: str, track_id: str) -> Track | None:
        path = f"/library/metadata/{quote(track_id, safe='')}"
        response = self._request(connection, "GET", path)
        if response.status_code == 404:
            return None
        rows = [
            row
            for row in _container(response, _where(connection)).get("Metadata", [])
            if row.get("type") == "track"
            and row.get("title")
            and str(row["ratingKey"]) == track_id
            and str(row.get("librarySectionID", library_id)) == library_id
        ]
        return self._with_albums(connection, rows)[0] if rows else None

    @_explains_nonsense
    def search_tracks(
        self, connection: Connection, library_id: str, title: str, most: int
    ) -> list[Track]:
        listed = self._ask_for_all(
            connection,
            f"/library/sections/{quote(library_id, safe='')}/all",
            # For a text, a single equals sign means "contains".
            {"type": "10", "title": title, "sort": "titleSort"},
            most=most,
        )
        # In case a server ignores the filter.
        rows = [row for row in listed if simple(title) in simple(row.get("title") or "")]
        return self._with_albums(connection, rows[:most])

    def _with_albums(self, connection: Connection, rows: list[dict]) -> list[Track]:
        # Only the details of an album tell its type and its full date.
        album_ids = dict.fromkeys(
            str(row["parentRatingKey"]) for row in rows if "parentRatingKey" in row
        )
        albums = self._details(connection, list(album_ids))
        return [_track(row, albums.get(str(row.get("parentRatingKey")), {})) for row in rows]

    def _details(self, connection: Connection, ids: list[str]) -> dict[str, dict]:
        """What listings leave out, by ID. Many are asked for at once, to save requests."""
        details = {}
        for start in range(0, len(ids), DETAILS_AT_ONCE):
            some = ",".join(ids[start : start + DETAILS_AT_ONCE])
            answer = self._ask_server(connection, f"/library/metadata/{some}")
            details |= {str(row["ratingKey"]): row for row in answer.get("Metadata", [])}
        return details

    def picture(self, connection: Connection, picture: str) -> Picture | None:
        where = f"the Plex server {connection.server_name}"
        self._check_address(connection.address, connection.server_id, connection.server_name)
        response = self._send(
            "GET",
            f"{connection.address}/photo/:/transcode",
            where,
            params={"width": 360, "height": 360, "minSize": 1, "upscale": 1, "url": picture},
            token=connection.token,
            quick=True,
        )
        content_type = response.headers.get("content-type", "").partition(";")[0].strip().lower()
        if not response.is_success or content_type not in PICTURE_TYPES:
            return None
        return Picture(response.content, content_type)

    # Playlists

    @_explains_nonsense
    def create_playlist(self, connection: Connection, name: str, track_ids: list[str]) -> Playlist:
        response = self._request(
            connection,
            "POST",
            "/playlists",
            {
                "type": "audio",
                "title": name,
                "smart": "0",
                "uri": _tracks_uri(connection, track_ids[:TRACKS_AT_ONCE]),
            },
        )
        return _playlist(_container(response, _where(connection))["Metadata"][0])

    @_explains_nonsense
    def find_playlist(self, connection: Connection, name: str) -> Playlist | None:
        rows = self._ask_for_all(connection, "/playlists", {"playlistType": "audio"})
        return next((_playlist(row) for row in rows if row.get("title") == name), None)

    @_explains_nonsense
    def has_playlist(self, connection: Connection, playlist: Playlist) -> bool:
        response = self._request(connection, "GET", _path(playlist))
        if response.status_code == 404:
            return False
        found = _playlist(_container(response, _where(connection))["Metadata"][0])
        # After a repair of its database, Plex could give the ID to another playlist.
        return found.guid == playlist.guid or not (found.guid and playlist.guid)

    def rename_playlist(self, connection: Connection, playlist: Playlist, name: str) -> None:
        self._change(connection, "PUT", _path(playlist), {"title": name})

    @_explains_nonsense
    def fill_playlist(
        self,
        connection: Connection,
        playlist: Playlist,
        track_ids: list[str],
        before_change: Callable[[], None],
    ) -> None:
        # Plex can't replace everything in one step. This order of steps never empties the
        # playlist, and doing it all again after a failure adds no track twice.
        before = self._items(connection, playlist)
        if list(before.values()) == track_ids:
            return
        before_change()
        items = f"{_path(playlist)}/items"
        missing = [track for track in track_ids if track not in before.values()]
        for start in range(0, len(missing), TRACKS_AT_ONCE):
            uri = _tracks_uri(connection, missing[start : start + TRACKS_AT_ONCE])
            self._change(connection, "PUT", items, {"uri": uri})
        now = self._items(connection, playlist)
        item_of = {track: item for item, track in now.items()}
        if not item_of.keys() >= set(track_ids):
            raise MediaServerError("Plex didn't accept every song for the playlist.")
        wanted = [item_of[track] for track in track_ids]
        for item in now.keys() - set(wanted):
            self._change(connection, "DELETE", f"{items}/{item}")
        self._put_in_order(connection, items, [item for item in now if item in wanted], wanted)
        if list(self._items(connection, playlist).values()) != track_ids:
            raise MediaServerError("Plex didn't put the songs of the playlist in order.")

    def _put_in_order(
        self, connection: Connection, items: str, order: list[str], wanted: list[str]
    ) -> None:
        stay = _longest_in_order(order, wanted)
        for place, item in enumerate(wanted):
            if item not in stay:
                after = {"after": wanted[place - 1]} if place else {}  # Without: to the start.
                self._change(connection, "PUT", f"{items}/{item}/move", after)

    def _items(self, connection: Connection, playlist: Playlist) -> dict[str, str]:
        """The ID of each entry in the playlist and of its track, in order."""
        rows = self._ask_for_all(connection, f"{_path(playlist)}/items", {}, id_of="playlistItemID")
        return {str(row["playlistItemID"]): str(row["ratingKey"]) for row in rows}

    def playlist_links(self, connection: Connection, playlist: Playlist) -> list[Link]:
        # No link to a playlist in Plexamp is documented. Both of these start playing. The first is
        # what Plexamp's own NFC tags hold, for the phone app. The second asks the web server that
        # the desktop app (tried with 4.13.2) runs for its remote control, on the user's computer.
        play = "/player/playback/playMedia"
        uri = f"{_server_uri(connection)}/playlists/{playlist.id}"
        on_computer = {
            "machineIdentifier": connection.server_id,
            "uri": uri,
            "playlistID": playlist.id,
            "shuffle": "0",
        }
        return [
            Link(
                "Play in Plexamp",
                f"https://listen.plex.tv{play}?uri={quote(uri, safe='')}",
                "Play in Plexamp needs the Plexamp app on this device.",
                device="phone",
            ),
            Link(
                "Play in Plexamp",
                f"http://127.0.0.1:32500{play}?{urlencode(on_computer)}",
                device="computer",
            ),
            Link(
                "Open in Plex",
                f"{self._plex_app}/desktop/#!/server/{quote(connection.server_id, safe='')}"
                f"/playlist?key={quote(_path(playlist), safe='')}",
            ),
        ]

    # Requests

    def _ask_for_all(
        self,
        connection: Connection,
        path: str,
        params: dict[str, str],
        id_of: str = "ratingKey",
        most: int | None = None,
    ) -> list[dict]:
        """All rows of a listing, or at least `most`. The server hands them out in parts."""
        rows: list[dict] = []
        before, tries = 0, 1
        while True:
            paging = {
                "X-Plex-Container-Start": str(len(rows)),
                "X-Plex-Container-Size": str(PAGE_SIZE),
            }
            answer = self._ask_server(connection, path, params, paging)
            part = answer.get("Metadata", [])
            rows += part
            total = int(answer.get("totalSize", len(rows)))
            if total < before:
                # Something was removed between two parts. The rest moved up, so a row that is
                # still there may be in neither of them.
                if tries == MOST_TRIES:
                    raise Unreachable("The Plex library is changing a lot right now.")
                rows, before, tries = [], 0, tries + 1
                continue
            before = total
            if len(rows) >= (total if most is None else min(most, total)):
                # A row comes twice if the library changes between two parts.
                return list({str(row[id_of]): row for row in rows}.values())
            if not part:
                raise Unreachable(f"The Plex server {connection.server_name} sent only a part.")

    def _ask_server(
        self,
        connection: Connection,
        path: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        response = self._request(connection, "GET", path, params, headers)
        return _container(response, _where(connection))

    def _change(
        self,
        connection: Connection,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
    ) -> None:
        """Changes something on the server. The answers differ, so only the status counts."""
        response = self._request(connection, method, path, params)
        _check_status(response, _where(connection))

    def _request(
        self,
        connection: Connection,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx2.Response:
        """Asks the server, after making sure that it is the one at the address."""
        self._check_address(connection.address, connection.server_id, connection.server_name)
        url = connection.address + path
        if params:
            # Everything is encoded, and a space as %20: Plex doesn't read a plus as one.
            url += "?" + urlencode(params, quote_via=quote, safe="")
        return self._send(method, url, _where(connection), headers=headers, token=connection.token)

    def _ask_plex_tv(self, method: str, url: str, expect: type = dict, **options: Any) -> Any:
        return _json(self._send(method, url, "plex.tv", **options), "plex.tv", expect)

    def _send(
        self,
        method: str,
        url: str,
        where: str,
        *,
        token: str | None = None,
        headers: dict[str, str] | None = None,
        params: dict | None = None,
        quick: bool = False,
    ) -> httpx2.Response:
        """`where` names the service in messages. `quick` is for what a page is waiting for."""
        options: dict[str, Any] = {}
        if quick:
            options["timeout"] = min(5, self._http.timeout.read or 5)
        # The token goes into a header, never into the address: addresses end up in logs.
        sent = {**(headers or {}), **({"X-Plex-Token": token} if token else {})}
        try:
            return self._http.request(method, url, params=params, headers=sent, **options)
        except (httpx2.HTTPError, httpx2.InvalidURL, ValueError) as error:
            raise Unreachable(f"Tourtape can't reach {where}.") from error


def _where(connection: Connection) -> str:
    return f"the Plex server {connection.server_name}"


def _server_uri(connection: Connection) -> str:
    return f"server://{connection.server_id}/com.plexapp.plugins.library"


def _tracks_uri(connection: Connection, track_ids: list[str]) -> str:
    return f"{_server_uri(connection)}/library/metadata/{','.join(track_ids)}"


def _path(playlist: Playlist) -> str:
    return f"/playlists/{quote(playlist.id, safe='')}"


def _playlist(row: dict) -> Playlist:
    return Playlist(id=str(row["ratingKey"]), guid=row.get("guid"))


def _track(row: dict, album: dict) -> Track:
    year = int(row["parentYear"]) if row.get("parentYear") else None
    tags = [tag["tag"].lower() for name in ("Format", "Subformat") for tag in album.get(name, [])]
    kinds = [ALBUM_KINDS.get(tag, AlbumKind.STUDIO_ALBUM) for tag in tags]
    return Track(
        id=str(row["ratingKey"]),
        title=normalize("NFC", row["title"].strip()),
        album_id=str(row["parentRatingKey"]) if "parentRatingKey" in row else None,
        album=row.get("parentTitle"),
        # A live compilation counts as live.
        album_kind=max(kinds, default=AlbumKind.STUDIO_ALBUM),
        released=album.get("originallyAvailableAt") or (str(year) if year else None),
        guid=row.get("guid"),
        artist_id=str(row["grandparentRatingKey"]) if "grandparentRatingKey" in row else None,
        artist=row.get("originalTitle") or row.get("grandparentTitle"),
        album_artist=row.get("grandparentTitle"),
    )


def _longest_in_order(items: list[str], wanted: list[str]) -> set[str]:
    """As many of the items as possible that already follow each other as wanted."""
    place = {item: number for number, item in enumerate(wanted)}
    runs: list[list[str]] = []  # The longest one that ends with each item.
    for item in items:
        before = [run for run in runs if place[run[-1]] < place[item]]
        runs.append([*max(before, key=len, default=[]), item])
    return set(max(runs, key=len, default=[]))


def _check_status(response: httpx2.Response, where: str) -> None:
    if response.status_code == 401:
        raise SignInNeeded("Plex no longer accepts the sign-in. Please sign in to Plex again.")
    if not response.is_success:
        raise Unreachable(
            f"Tourtape can't reach {where}. It answered with error {response.status_code}."
        )


def _json(response: httpx2.Response, where: str, expect: type = dict) -> Any:
    _check_status(response, where)
    try:
        answer = response.json()
    except ValueError:
        answer = None
    if not isinstance(answer, expect):
        raise Unreachable(f"Tourtape doesn't understand the answer of {where}.")
    return answer


def _container(response: httpx2.Response, where: str) -> dict:
    container = _json(response, where).get("MediaContainer")
    if not isinstance(container, dict):
        raise Unreachable(f"Tourtape doesn't understand the answer of {where}.")
    return container


def _mbid(row: dict) -> str | None:
    for guid in row.get("Guid", []):
        if match := MBID.fullmatch(guid.get("id", "")):
            return match[1].lower()
    return None


def _flag(row: dict, name: str) -> bool:
    return row.get(name) in (True, 1, "1", "true")


def _addresses(server: dict) -> list[str]:
    """Where the server may be: at home first, through Plex's relay last."""
    connections = sorted(
        server.get("connections", []), key=lambda c: (_flag(c, "relay"), not _flag(c, "local"))
    )
    addresses = []
    for connection in connections:
        if uri := connection.get("uri"):
            addresses.append(uri.rstrip("/"))
        # Some routers block the names that Plex uses for https at home.
        if _flag(connection, "local") and not _flag(server, "httpsRequired"):
            host, port = connection.get("address"), connection.get("port")
            if host and port:
                addresses.append(
                    f"http://[{host}]:{port}" if ":" in host else f"http://{host}:{port}"
                )
    return list(dict.fromkeys(addresses))


def _tidy_address(typed: str) -> str:
    """The address to use for what the user typed, such as `tower:32400` or a full URL."""
    typed = typed.strip()
    try:
        url = urlsplit(typed if "://" in typed else f"http://{typed}")
        port = url.port
    except ValueError:
        url, port = urlsplit(""), None
    if (
        url.scheme not in ("http", "https")
        or not url.hostname
        or url.username is not None
        or url.path not in ("", "/")
        or url.query
        or url.fragment
        or any(c.isspace() for c in typed)
    ):
        raise MediaServerError(
            "That doesn't look like an address. Type a name or number, such as "
            "tower.example.ts.net or http://192.0.2.10:32400."
        )
    if port is None and "://" not in typed:
        return f"http://{url.netloc.rstrip(':')}:32400"
    return f"{url.scheme}://{url.netloc}"
