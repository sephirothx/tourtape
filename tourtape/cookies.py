"""Cookies that hold a secret key.

A browser that came over https gets the key in a cookie that it never sends over plain http.
That cookie has its own name, because over http a browser can't replace it: signing in at
http://tower would then fail once https://tower had been used.
"""

from datetime import timedelta

from starlette.requests import Request
from starlette.responses import Response

HTTPS = "__Secure-"


def came_over_https(request: Request) -> bool:
    """Only for a submitted form. The browser says so in Origin, which also holds behind a
    proxy that Tourtape knows nothing about."""
    return request.headers["origin"].lower().startswith("https://")


def put(
    response: Response, name: str, key: str, lifetime: timedelta, *, https: bool, path: str = "/"
) -> None:
    response.set_cookie(
        HTTPS + name if https else name,
        key,
        max_age=int(lifetime.total_seconds()),
        path=path,
        secure=https,
        httponly=True,
        samesite="lax",  # Strict would leave it out when the media server sends the user back.
    )


def keys(request: Request, name: str) -> list[tuple[str, bool]]:
    """Each key that the browser sent, and whether it was given over https."""
    sent = [(request.cookies.get(HTTPS + name), True), (request.cookies.get(name), False)]
    return [(key, https) for key, https in sent if key]


def remove(response: Response, name: str) -> None:
    response.delete_cookie(HTTPS + name, secure=True, httponly=True, samesite="lax")
    response.delete_cookie(name, httponly=True, samesite="lax")
