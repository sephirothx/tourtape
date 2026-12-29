"""What the user chose about how tour playlists are made."""

import re
import sqlite3
import unicodedata
from collections.abc import Mapping

from tourtape import settings

# By the ID of the setting. The first of each is used until the user chooses.
CHOICES = {
    "other-songs": ("include", "leave_out"),
    "covers": ("original", "missing"),
    "version": ("earliest", "latest"),
    "better-matches": ("ask", "use"),
}
NAME = "playlist-name"
# Control and format characters, line breaks and the like.
UNPRINTABLE = ("Cc", "Cf", "Cs", "Co", "Zl", "Zp")
UNTIL_CHOSEN = "{Artist} – {Tour} ({Year})"
LONGEST_NAME = 200
PLACEHOLDERS = ("{Artist}", "{Tour}", "{Year}")


def chosen(conn: sqlite3.Connection) -> dict[str, str]:
    """How playlists are made: a changed choice needs a rebuild. The name isn't one of these."""
    saved = {id: settings.get(conn, f"playlists.{id}") for id in CHOICES}
    return {
        id: saved[id] if saved[id] in options else options[0] for id, options in CHOICES.items()
    }


def choose(conn: sqlite3.Connection, wanted: Mapping[str, object]) -> bool:
    """Saves the choices that are in there, and returns whether that changed any. What isn't a
    choice is ignored."""
    before = chosen(conn)
    for id, options in CHOICES.items():
        if wanted.get(id) in options:
            settings.put(conn, f"playlists.{id}", wanted[id])
    return chosen(conn) != before


# The name of new playlists


def name(conn: sqlite3.Connection) -> str:
    return settings.get(conn, f"playlists.{NAME}", UNTIL_CHOSEN)


def choose_name(conn: sqlite3.Connection, wanted: str) -> None:
    """Call `problem_with` first."""
    settings.put(conn, f"playlists.{NAME}", " ".join(wanted.split()))


def problem_with(name: str) -> str | None:
    """Why this can't be the name, in words for the user."""
    # These two join letters in some scripts, and pictures in emoji.
    seen = re.sub("[\u200c\u200d]", "", name)
    if any(unicodedata.category(c) in UNPRINTABLE for c in seen):
        return "The playlist name has a character that can't be shown. Type it again."
    if not seen.strip():
        return f"Type a name for new playlists, such as {UNTIL_CHOSEN}."
    if len(name) > LONGEST_NAME:
        return f"The playlist name can have at most {LONGEST_NAME} characters."
    known = f"{', '.join(PLACEHOLDERS[:-1])} and {PLACEHOLDERS[-1]}"
    unknown = [found for found in re.findall(r"\{[^{}]*\}", name) if found not in PLACEHOLDERS]
    if unknown:
        return f"Tourtape doesn't know {', '.join(unknown)}. It can fill in {known}."
    if re.search(r"[{}]", re.sub(r"\{[^{}]*\}", " ", name)):
        return f"There is a curly bracket too many or too few. They are only for {known}."
    return None


def fill_in(name: str, artist: str, tour: str, year: int | str) -> str:
    values = dict(zip(PLACEHOLDERS, (artist, tour, str(year)), strict=True))
    # All at once, because a tour can have a name that looks like a placeholder.
    return re.sub("|".join(map(re.escape, values)), lambda found: values[found[0]], name)
