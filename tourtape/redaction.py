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
_WORD = r"(?:key|token|password|passwd|secret|authorization|cookie)"
_NAME = re.compile(rf"[\w-]*{_WORD}", re.IGNORECASE)
# A name starts where no other can, or a long text with many hyphens would take forever.
_START = r"(?<![\w-])"
_VALUE = r"""[^\s"'&,;<>)}\]]+"""
# Names that no title ends with: "X-Plex-Token", "apikey", "password".
_CLEAR_NAME = (
    rf"(?:[\w-]*[-_]{_WORD}|(?:api|auth|access|refresh|client|private){_WORD}"
    r"|password|passwd|authorization)"
)
_NAMED_VALUES = [
    re.compile(_START + pattern, re.IGNORECASE)
    for pattern in (
        # As in an address: apikey=...
        rf"""([\w-]*{_WORD}["']?\s*(?:=|%3D)\s*["']?){_VALUE}""",
        # As in JSON or a header: "token": "...", Authorization: Bearer ...
        rf"""((?:{_CLEAR_NAME}["']?|{_WORD}["'])\s*:\s*["']?(?:(?:bearer|basic)\s+)?){_VALUE}""",
        rf"""({_WORD}\s*:\s*["']){_VALUE}""",
        # Anything else with a colon can be a title, such as "Turkey: Part Two". So the value
        # has to look like a key: long, with a digit.
        rf"""([\w-]*{_WORD}\s*:\s*)(?=[^\s\d]{{0,50}}\d)(?=\S{{12}}){_VALUE}""",
    )
]
SHORTEST = 6  # Hiding a shorter value everywhere would make other text unreadable.

_lock = threading.Lock()
_known: dict[str, re.Pattern[str]] = {}  # What finds each secret.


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
            if value not in _known:
                _known[value] = re.compile("".join(map(_however_written, value)))


def _however_written(character: str) -> str:
    """A pattern for it as it is, and as it looks in addresses, JSON and tracebacks."""
    if re.fullmatch("[A-Za-z0-9]", character):
        return character
    # Encoded twice, a % is %25 and a backslash is two.
    percent = quote(character, safe="").replace("%", "%(?:25){0,3}")
    if len(percent) == 1:  # `quote` leaves these alone, but others don't.
        percent = f"%(?:25){{0,3}}{ord(character):02x}"
    units = character.encode("utf-16-be").hex()
    unicode = "".join(rf"\\{{1,8}}u{units[i : i + 4]}" for i in range(0, len(units), 4))
    plain = "[+ ]" if character in "+ " else re.escape(character)
    return rf"(?:\\{{0,8}}{plain}|(?i:{percent}|{unicode}))"


def redact(text: str) -> str:
    with _lock:
        longest_first = sorted(_known.items(), key=lambda known: len(known[0]), reverse=True)
    for _, secret in longest_first:
        text = secret.sub(HIDDEN, text)
    for named_value in _NAMED_VALUES:
        text = named_value.sub(rf"\1{HIDDEN}", text)
    return text
