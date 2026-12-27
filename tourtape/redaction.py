"""Keeps keys, tokens and passwords out of the logs and of what is kept in words.

Nobody has to remember this for a new service. What is saved in the settings and what is sent to
a service (see outside.py) is learned by its name, and `redact` also recognises such names in the
text itself.
"""

import re
import threading
from typing import Any
from urllib.parse import quote

HIDDEN = "[hidden]"
_SECRET = r"[\w-]*(?:key|token|password|passwd|secret|authorization|cookie)"  # noqa: S105
_NAME = re.compile(_SECRET, re.IGNORECASE)
_NAMED_VALUE = re.compile(
    rf"""(\b{_SECRET}["']?\s*(?:[=:]|%3D)\s*["']?(?:(?:bearer|basic)\s+)?)[^\s"'&,;<>)}}\]]+""",
    re.IGNORECASE,
)
SHORTEST = 6  # Hiding a shorter value everywhere would make other text unreadable.

_lock = threading.Lock()
_known: set[str] = set()


def learn(name: str, value: Any) -> None:
    """Remembers what is secret in a value with this name, or in what it holds."""
    if isinstance(value, dict):
        for inner_name, inner in value.items():
            learn(str(inner_name), inner)
    elif isinstance(value, list | tuple):
        for inner in value:
            learn(name, inner)
    elif isinstance(value, str) and len(value) >= SHORTEST and _NAME.fullmatch(name):
        with _lock:
            _known.update((value, quote(value, safe="")))


def redact(text: str) -> str:
    with _lock:
        longest_first = sorted(_known, key=len, reverse=True)
    for secret in longest_first:
        text = text.replace(secret, HIDDEN)
    return _NAMED_VALUE.sub(rf"\1{HIDDEN}", text)
