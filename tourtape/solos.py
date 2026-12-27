"""Solos and jams: telling them from songs by their title, and which of them the library has.

A solo or jam counts as a song only if the library has a track of that artist with that exact
title. Each rebuild looks that up, as it reads the artist's tracks anyway. If the answer changed,
the shows are read again, because the setlists aren't kept. So reading shows never needs the media
server, and one that is away changes nothing.
"""

import re
import sqlite3
from collections.abc import Collection
from unicodedata import normalize

# A title is a solo only if all of it is understood. Whatever is left over could be a song's name.
_INSTRUMENT = (
    r"(?:(?:acoustic|electric|double|lead|slide|rhythm|upright|hammond|pedal|lap) )*"
    r"(?:drums?|percussion|congas?|bongos?|timbales|tablas?|vibraphone|marimba|xylophone"
    r"|guitars?|steel|bass|basses|banjo|mandolin|ukulele|sitar|harp"
    r"|keyboards?|keys|pianos?|organ|synth|synthesi[sz]er|moog|accordion|theremin"
    r"|violin|viola|cello|fiddle|saxophone|sax|trumpet|trombone|horns?|flute|clarinet|oboe"
    r"|harmonica|didgeridoo|bagpipes?|vocals?|voice|dj)"
)
# Such as "Neil's". Without the 's, it could be the name of a song that has a solo.
_BY_SOMEONE = r"(?:(?:\S+ ){0,2}\S+(?:'s|s') )?"
_WITH_INSTRUMENT = (
    rf"{_BY_SOMEONE}{_INSTRUMENT}(?: (?:and )?{_INSTRUMENT})*"
    r" ?(?:solos?|jams?|improvisations?|improv)"
)
_WITHOUT = (
    r"(?:(?:full band|band|group|instrumental|improvised|intro|outro|opening|closing|encore) )?"
    r"(?:jam|jam session|improvisations?|improv)"
)
_NUMBER = r"(?: \d{1,2})?"
SOLO = re.compile(
    rf"(?:{_WITHOUT} and )?{_WITH_INSTRUMENT}"
    rf"(?: and (?:{_WITH_INSTRUMENT}|{_WITHOUT}))*{_NUMBER}(?: \(.*\)| by .*)?"
)
JAM = re.compile(rf"{_WITHOUT}{_NUMBER}")


def is_solo(title: str, cover: bool) -> bool:
    """Whether this is the title of a solo or jam. If in doubt, it is a song."""
    text = normalize("NFKC", title).casefold().replace("\N{RIGHT SINGLE QUOTATION MARK}", "'")
    text = re.sub(r"\s*[&+,/]\s*(?:and\s)?", " and ", text)
    text = " ".join(re.sub(r"[-\N{HYPHEN}\N{NON-BREAKING HYPHEN}\N{EN DASH}#]", " ", text).split())
    # A jam that someone else recorded first is a song with that name.
    return bool(SOLO.fullmatch(text) or (not cover and JAM.fullmatch(text)))


def in_library(conn: sqlite3.Connection, mbid: str) -> set[str]:
    """The artist's solos and jams that count as songs, as far as is known."""
    return _titles(conn, mbid, in_library=True)


def not_in_library(conn: sqlite3.Connection, mbid: str) -> set[str]:
    """The artist's solos and jams that don't count as songs."""
    return _titles(conn, mbid, in_library=False)


def _titles(conn: sqlite3.Connection, mbid: str, in_library: bool) -> set[str]:
    rows = conn.execute(
        "SELECT title FROM solos WHERE artist_mbid = ? AND in_library = ?", [mbid, in_library]
    )
    return {row["title"] for row in rows}


def remember(conn: sqlite3.Connection, mbid: str, titles: Collection[str]) -> None:
    """Keeps the titles of the solos and jams on the latest tour, for the next rebuild."""
    known = in_library(conn, mbid)
    conn.execute("DELETE FROM solos WHERE artist_mbid = ?", [mbid])
    conn.executemany(
        "INSERT INTO solos (artist_mbid, title, in_library) VALUES (?, ?, ?)",
        [(mbid, title, title in known) for title in titles],
    )


def look_up(conn: sqlite3.Connection, mbid: str, own_titles: Collection[str]) -> bool:
    """Compares the solos and jams with the titles of the artist's own tracks. Returns whether
    the answer changed. The shows are then marked to be read again."""
    changed = [
        (row["title"] in own_titles, mbid, row["title"])
        for row in conn.execute("SELECT * FROM solos WHERE artist_mbid = ?", [mbid])
        if (row["title"] in own_titles) != bool(row["in_library"])
    ]
    if not changed:
        return False
    conn.executemany("UPDATE solos SET in_library = ? WHERE artist_mbid = ? AND title = ?", changed)
    conn.execute("UPDATE tracked_artists SET read_at = NULL WHERE mbid = ?", [mbid])
    return True
