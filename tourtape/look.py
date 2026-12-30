"""What the user chose about how pages look. It counts on all their devices."""

import sqlite3
from collections.abc import Mapping

from tourtape import settings

# The first of each is used until the user chooses.
CHOICES = {
    "theme": ("device", "dark", "light"),
    "artists": ("cards", "table"),
    "tour": ("sheet", "table"),
}
# The ID of each in setting_list.py.
SETTINGS = {"theme": "theme", "artists": "artists-view", "tour": "tour-view"}


def chosen(conn: sqlite3.Connection) -> dict[str, str]:
    saved = {name: settings.get(conn, f"look.{name}") for name in CHOICES}
    return {
        name: saved[name] if saved[name] in choices else choices[0]
        for name, choices in CHOICES.items()
    }


def choose(conn: sqlite3.Connection, wanted: Mapping[str, object]) -> None:
    """Saves the choices that are in there. What isn't a choice is ignored."""
    for name, choices in CHOICES.items():
        if wanted.get(name) in choices:
            settings.put(conn, f"look.{name}", wanted[name])
