"""Plex, as a media server."""

import logging
import re
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import wraps
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import httpx2

from tourtape import __version__
from tourtape.media_server import (
    Account,
    Connection,
    LibraryArtist,
    MediaServerError,
    MusicLibrary,
    Picture,
    Server,
    SignIn,
    SignInExpired,
    SignInNeeded,
    Unreachable,
)
from tourtape.runtime import Runtime

log = logging.getLogger(__name__)

PAGE_SIZE = 200
DETAILS_AT_ONCE = 50
MBID = re.compile(r"mbid://([0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})", re.IGNORECASE)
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

    def __init__(self, runtime: Runtime, installation_id: str):
        self._plex_tv = runtime.service_url("plex_tv", "https://plex.tv")
        self._resources = runtime.service_url("plex_resources", "https://clients.plex.tv")
        self._plex_app = runtime.service_url("plex_app", "https://app.plex.tv")
        self._installation_id = installation_id
        # Redirects are never followed: they could carry the token to another address.
        self._http = httpx2.Client(
            follow_redirects=False,
            timeout=httpx2.Timeout(
                runtime.timeout_seconds, connect=min(5, runtime.timeout_seconds)
            ),
            headers={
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
        """The first address in the list where the server answers. All are tried at once."""

        def works(address: str) -> bool:
            try:
                self._check_address(address, server_id, name)
            except Unreachable:
                return False
            return True

        pool = ThreadPoolExecutor(max_workers=max(1, len(addresses)))
        try:
            for address, answer in zip(addresses, pool.map(works, addresses), strict=True):
                if answer:
                    return address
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
        details = {}
        for start in range(0, len(without), DETAILS_AT_ONCE):
            ids = ",".join(without[start : start + DETAILS_AT_ONCE])
            answer = self._ask_server(connection, f"/library/metadata/{ids}")
            details |= {str(row["ratingKey"]): row for row in answer.get("Metadata", [])}
        return [
            LibraryArtist(
                media_id=str(row["ratingKey"]),
                mbid=_mbid(row) or _mbid(details.get(str(row["ratingKey"]), {})),
                name=row["title"],
                picture=row.get("thumb"),
            )
            for row in rows
        ]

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

    def _ask_for_all(self, connection: Connection, path: str, params: dict[str, str]) -> list[dict]:
        """All rows of a listing, which the server hands out in parts."""
        rows: list[dict] = []
        while True:
            paging = {
                "X-Plex-Container-Start": str(len(rows)),
                "X-Plex-Container-Size": str(PAGE_SIZE),
            }
            answer = self._ask_server(connection, path, params, paging)
            part = answer.get("Metadata", [])
            rows += part
            total = int(answer.get("totalSize", len(rows)))
            if len(rows) >= total:
                # A row comes twice if the library changes between two parts.
                return list({str(row["ratingKey"]): row for row in rows}.values())
            if not part:
                raise Unreachable(f"The Plex server {connection.server_name} sent only a part.")

    # Requests

    def _ask_server(
        self,
        connection: Connection,
        path: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict:
        """Asks the server, after making sure that it is the one at the address."""
        self._check_address(connection.address, connection.server_id, connection.server_name)
        where = f"the Plex server {connection.server_name}"
        response = self._send(
            "GET",
            connection.address + path,
            where,
            params=params,
            headers=headers,
            token=connection.token,
        )
        return _container(response, where)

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


def _json(response: httpx2.Response, where: str, expect: type = dict) -> Any:
    if response.status_code == 401:
        raise SignInNeeded("Plex no longer accepts the sign-in. Please sign in to Plex again.")
    if not response.is_success:
        raise Unreachable(
            f"Tourtape can't reach {where}. It answered with error {response.status_code}."
        )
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
