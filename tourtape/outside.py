"""The connection to every outside service."""

import httpx2

from tourtape import __version__
from tourtape.redaction import learn


def http_client(timeout: float | httpx2.Timeout, headers: dict[str, str]) -> httpx2.Client:
    """Use this for every service. What it sends as a key or a token is kept out of the logs."""
    return httpx2.Client(
        # Redirects are never followed: they could carry the key or token to another address.
        follow_redirects=False,
        timeout=timeout,
        headers={"User-Agent": f"Tourtape/{__version__}", **headers},
        event_hooks={"request": [_learn_secrets]},
    )


def _learn_secrets(request: httpx2.Request) -> None:
    for name, value in [*request.headers.items(), *request.url.params.multi_items()]:
        learn(name, value)
