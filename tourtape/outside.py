"""The connection to every outside service."""

import threading
from time import monotonic
from typing import Any

import httpx2

from tourtape import __version__
from tourtape.redaction import learn

# The timeout is for each wait, and starts again with every byte that arrives. A whole request
# gets this many times as long, so an answer that trickles in can't hold up everything else.
TIMEOUTS_PER_REQUEST = 6


def http_client(timeout: float | httpx2.Timeout, headers: dict[str, str]) -> httpx2.Client:
    """Use this for every service. What it sends as a key or a token is kept out of the logs."""
    return httpx2.Client(
        # Redirects are never followed: they could carry the key or token to another address.
        follow_redirects=False,
        timeout=timeout,
        headers={"User-Agent": f"Tourtape/{__version__}", **headers},
        event_hooks={"request": [_learn_secrets, _set_deadline]},
    )


def _learn_secrets(request: httpx2.Request) -> None:
    for name, value in [*request.headers.items(), *request.url.params.multi_items()]:
        learn(name, value)


_current = threading.local()  # The deadline of the request that this thread is waiting for.


def _set_deadline(request: httpx2.Request) -> None:
    _current.deadline = monotonic() + TIMEOUTS_PER_REQUEST * request.extensions["timeout"]["read"]
    request.extensions = {**request.extensions, "trace": _keep_deadline}


def _keep_deadline(event: str, info: dict[str, Any]) -> None:
    """Makes each new connection wait for an answer only until the deadline."""
    if not event.endswith(("connect_tcp.complete", "start_tls.complete")):
        return
    stream = info["return_value"]
    read = stream.read

    def read_in_time(max_bytes: int, timeout: float | None = None) -> bytes:
        left = max(_current.deadline - monotonic(), 0.001)
        return read(max_bytes, left if timeout is None else min(timeout, left))

    stream.read = read_in_time
