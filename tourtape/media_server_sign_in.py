"""The way to the media server's sign-in page and back, for the pages that need it."""

import secrets
import sqlite3
from dataclasses import dataclass
from datetime import timedelta
from hashlib import sha256

from starlette.requests import Request
from starlette.responses import RedirectResponse, Response

from tourtape import cookies
from tourtape.media_server import Account
from tourtape.services import Services

COOKIE = "tourtape_sign_in"  # Ties the sign-in to the browser that started it.
TIME = timedelta(minutes=30)
MOST_AT_ONCE = 200  # Anyone can start one.


@dataclass(frozen=True)
class Started:
    key_hash: str
    sign_in_id: str
    url: str
    https: bool


class MediaServerSignIn:
    """Starts at a page and comes back to it. What it says about the user counts only there."""

    def __init__(self, page: str):
        self.page = page

    def start(self, request: Request) -> Response:
        """Sends the user to the media server. Only for a submitted form."""
        services: Services = request.app.state.services
        # What the browser calls this address, which a proxy may have hidden from Tourtape.
        own_address = request.headers["origin"]
        sign_in = services.media_server.start_sign_in(own_address + self.page)
        key = secrets.token_urlsafe()
        now = services.clock.now()
        with services.database.write() as conn:
            conn.execute(
                "DELETE FROM media_server_sign_ins WHERE started_at <= ? OR key_hash NOT IN"
                " (SELECT key_hash FROM media_server_sign_ins ORDER BY started_at DESC LIMIT ?)",
                [(now - TIME).isoformat(), MOST_AT_ONCE],
            )
            conn.execute(
                "INSERT INTO media_server_sign_ins VALUES (?, ?, ?, ?, ?)",
                [_hash(key), self.page, sign_in.id, sign_in.url, now.isoformat()],
            )
        response = RedirectResponse(sign_in.url, 303)
        https = cookies.came_over_https(request)
        cookies.put(response, COOKIE, key, TIME, https=https, path=self.page)
        return response

    def started(self, request: Request) -> Started | None:
        services: Services = request.app.state.services
        with services.database.read() as conn:
            for key, https in cookies.keys(request, COOKIE):
                row = conn.execute(
                    "SELECT * FROM media_server_sign_ins"
                    " WHERE key_hash = ? AND page = ? AND started_at > ?",
                    [_hash(key), self.page, (services.clock.now() - TIME).isoformat()],
                ).fetchone()
                if row:
                    return Started(row["key_hash"], row["sign_in_id"], row["url"], https)
        return None

    def account(self, request: Request, started: Started) -> Account | None:
        """Who signed in, according to the media server. None if nobody did yet."""
        services: Services = request.app.state.services
        return services.media_server.finish_sign_in(started.sign_in_id)

    def use_up(self, conn: sqlite3.Connection, started: Started) -> bool:
        """Each sign-in counts once. False if it was used already, such as by another tab."""
        return bool(
            conn.execute(
                "DELETE FROM media_server_sign_ins WHERE key_hash = ?", [started.key_hash]
            ).rowcount
        )


def _hash(key: str) -> str:
    return sha256(key.encode()).hexdigest()
