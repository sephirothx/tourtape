"""Protection that applies to every request."""

from urllib.parse import urlsplit

from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import PlainTextResponse
from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADERS = {
    "Content-Security-Policy": "default-src 'self'; base-uri 'none'; frame-ancestors 'none'",
    "Referrer-Policy": "same-origin",
    "X-Content-Type-Options": "nosniff",
}


class Protection:
    """Refuses changes that another site asks for, and adds the security headers.

    Browsers send Origin with every POST. A GET must therefore never change anything
    that another site could want to change.
    """

    def __init__(self, app: ASGIApp):
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in HEADERS.items():
                    headers.setdefault(name, value)
            await send(message)

        app = self.app
        if scope["method"] not in ("GET", "HEAD") and not _from_own_page(Headers(scope=scope)):
            app = PlainTextResponse("This request did not come from Tourtape's own pages.", 403)
        await app(scope, receive, send_with_headers)


def _from_own_page(headers: Headers) -> bool:
    # Only the host is compared: behind a proxy, Tourtape doesn't see whether https was used.
    origin = urlsplit(headers.get("origin", "")).netloc
    return bool(origin) and origin.lower() == headers.get("host", "").lower()
