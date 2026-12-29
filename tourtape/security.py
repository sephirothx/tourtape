"""Protection that applies to every request. Nothing is open unless it is listed here."""

from collections.abc import Collection
from ipaddress import ip_address
from urllib.parse import urlsplit

from starlette.concurrency import run_in_threadpool
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import PlainTextResponse, RedirectResponse, Response
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from tourtape import cookies
from tourtape.access import Access, Session

SESSION_COOKIE = "tourtape_session"

SIGN_IN = "/sign-in"
WELCOME = "/setup"
SETUP = "/setup/media-server"

# Exact paths, so that something new needs a session unless someone adds it here.
OPEN = {
    SIGN_IN,
    f"{SIGN_IN}/media-server",
    f"{SIGN_IN}/media-server/check",
    # What the sign-in page is made of.
    "/static/apple-touch-icon.png",
    "/static/figtree-2.002.woff2",
    "/static/htmx-2.0.11.min.js",
    "/static/logo.svg",
    "/static/sidebar.js",
    "/static/style.css",
}
OPEN_DURING_SETUP = {WELCOME, SETUP, f"{SETUP}/sign-in"}

# Names that a stranger on the internet can't point at an address in someone's home.
HOME_NAMES = (
    ".home",
    ".home.arpa",
    ".internal",
    ".lan",
    ".local",
    ".localdomain",
    ".localhost",
    ".ts.net",  # Tailscale. Assumes that it lets nobody point such a name at any address.
)

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'; "
    "connect-src 'self' http://127.0.0.1:32500",  # Plexamp on the user's computer: plexamp.js.
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


def lead_to(request: Request, address: str) -> Response:
    """Leads to another page, also from a request for only a part of one."""
    if "hx-request" in request.headers:
        # A plain redirect would put the whole page inside the part that was asked for.
        return Response(status_code=401, headers={"HX-Redirect": address})
    return RedirectResponse(address, 303)


class Protection:
    """Refuses unknown host names, changes that another site asks for, and visitors without a
    session. Also adds the security headers.

    Browsers send Origin with every POST. A GET must therefore never change anything
    that another site could want to change.
    """

    def __init__(self, app: ASGIApp, access: Access, host_names: Collection[str]):
        self.app = app
        self.access = access
        self.host_names = {name.lower().rstrip(".") for name in host_names}

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] == "lifespan":
            await self.app(scope, receive, send)
            return
        if scope["type"] != "http":
            await send({"type": "websocket.close"})  # There are none.
            return

        path = scope["path"]

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers.setdefault(name, value)
                if not path.startswith("/static/"):
                    # After signing out, the back button must not show a page again.
                    headers.setdefault("Cache-Control", "no-store")
            await send(message)

        request = Request(scope)
        answer = self._refuse_other_sites(request) or await run_in_threadpool(
            self._ask_to_sign_in, request
        )
        await (answer or self.app)(scope, receive, send_with_headers)

    def _refuse_other_sites(self, request: Request) -> Response | None:
        host = request.headers.get("host", "").lower()
        if not self._is_own_name(host):
            # Otherwise a site could give its own name this address, and count as one of our pages.
            return PlainTextResponse(
                "Tourtape doesn't know this host name. If it is yours, add it to "
                "TOURTAPE_HOSTNAMES and start Tourtape again.",
                421,
            )
        # Only the host is compared: behind a proxy, Tourtape doesn't see whether https was used.
        origin = urlsplit(request.headers.get("origin", "")).netloc.lower()
        if request.method not in ("GET", "HEAD") and origin != host:
            return PlainTextResponse("This request did not come from Tourtape's own pages.", 403)
        return None

    def _is_own_name(self, host: str) -> bool:
        try:
            name = (urlsplit(f"//{host}").hostname or "").rstrip(".")
        except ValueError:
            return False
        if not name:
            return False
        try:
            ip_address(name)
        except ValueError:
            return "." not in name or name.endswith(HOME_NAMES) or name in self.host_names
        return True

    def _ask_to_sign_in(self, request: Request) -> Response | None:
        request.state.session = session = self._session(request)
        path = request.scope["path"]
        if path in OPEN or (session and path.startswith("/static/")):
            return None
        if self.access.setup_is_open():
            if path in OPEN_DURING_SETUP:
                return None
            # Without a music library, the other pages have nothing to show.
            if session and (path in ("/", "/sign-out") or path.startswith(f"{WELCOME}/")):
                return None
            start = "/" if session else WELCOME  # The first one leads to where setup stands.
        elif session:
            return None
        else:
            start = SIGN_IN
        return lead_to(request, start)

    def _session(self, request: Request) -> Session | None:
        for key, _ in cookies.keys(request, SESSION_COOKIE):
            if session := self.access.session(key):
                return session
        return None
