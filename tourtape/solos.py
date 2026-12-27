"""Solos and jams: telling them from songs by their title, and which of them the library has.

A solo or jam, or a title that may be one, counts as a song only if the library has a track of
that artist with that exact title. Each rebuild looks that up, as it reads the artist's tracks
anyway. If the answer changed, the shows are read again, because the setlists aren't kept. So
reading shows never needs the media server, and one that is away changes nothing.
"""

import re
import sqlite3
from collections.abc import Callable, Collection
from unicodedata import normalize


def _set(words: str) -> set[str]:
    return set(words.split())


INSTRUMENTS = _set(
    "drum drums percussion conga congas bongo bongos timbales tabla tablas vibraphone marimba"
    " xylophone guitar guitars steel bass basses banjo mandolin ukulele sitar harp keyboard"
    " keyboards keys keytar piano pianos organ synth synthesizer synthesiser moog accordion"
    " theremin violin viola cello fiddle saxophone sax trumpet trombone horn horns flute clarinet"
    " oboe harmonica didgeridoo bagpipe bagpipes vocal vocals voice dj"
)
KINDS_OF_INSTRUMENT = _set("acoustic electric double lead slide rhythm upright pedal lap")
KINDS_OF_JAM = _set(
    "full band group instrumental improvised extended intro outro opening closing encore"
)
SOLOS = {"solo", "solos"}
# Wherever it is in a title: "The Edge Guitar Solo", "Drum Solo by Neil Sample", "Old Whale (Drum
# Solo)", "Drumsolo". Some of these are songs, which only the exact title in the library tells.
SOLO = re.compile(rf"\b(?:{'|'.join(sorted(INSTRUMENTS))})\W*solos?\b")
# What a song only includes, in brackets: "Old Whale (incl. Drum Solo)", "Old Whale (Live, with Drum
# Solo)". The rest of the title tells whether it is a solo.
_INCLUDED = r"(?<!\w)(?:(?:inc|incl|including|includes|with|feat|ft|featuring)\b|w/)[^()\[\]{}]*"
INCLUDED = re.compile(rf"[(\[{{]\s*{_INCLUDED}[)\]}}]|{_INCLUDED}(?=[)\]}}])")
JAMS = {"jam", "jams", "improvisation", "improvisations", "improv"}


def is_solo(title: str, cover: bool) -> bool:
    """Whether this is, or may be, the title of a solo or jam."""
    text = replace_included(normalize("NFKC", title).casefold(), lambda part: "").strip()
    if SOLO.search(text) or _names_jam(text, INSTRUMENTS | KINDS_OF_INSTRUMENT | SOLOS):
        return True
    # "Jam" is also the name of a song. If someone else recorded it first, it is that one.
    return not cover and _names_jam(text, set())


def replace_included(text: str, by: Callable[[str], str]) -> str:
    """Replaces what says in brackets that a song includes a solo. The text is in small letters."""
    return INCLUDED.sub(
        lambda part: by(part[0].strip("()[]{}")) if SOLO.search(part[0]) else part[0], text
    )


def _names_jam(text: str, others: set[str]) -> bool:
    """A jam or improvisation without a name: "Slow Jam" and the like are songs. With `others`,
    it is one that names an instrument."""
    words = _words(text.removesuffix(" session"))
    if not words or words[-1] not in JAMS or words == ["jams"]:
        return False
    if others and not INSTRUMENTS & set(words):
        return False
    return set(words) <= JAMS | KINDS_OF_JAM | others


def _words(text: str) -> list[str]:
    """Without "and" and a number at the end."""
    words = [word.strip(".") for word in re.split(r"[\s&+,/#\u2010-\u2014-]+", text)]
    words = [word for word in words if word and word != "and"]
    if words and words[-1].isdigit():
        words.pop()
        if words and words[-1] in ("part", "pt"):
            words.pop()
    return words


def in_library(conn: sqlite3.Connection, mbid: str) -> set[str]:
    """The artist's solos and jams that count as songs, as far as is known."""
    rows = conn.execute("SELECT title FROM solos WHERE artist_mbid = ? AND in_library = 1", [mbid])
    return {row["title"] for row in rows}


def remember(conn: sqlite3.Connection, mbid: str, titles: Collection[str]) -> None:
    """Keeps the titles of the solos and jams on the latest tour, for the next rebuild."""
    known = in_library(conn, mbid)
    conn.execute("DELETE FROM solos WHERE artist_mbid = ?", [mbid])
    conn.executemany(
        "INSERT INTO solos (artist_mbid, title, in_library) VALUES (?, ?, ?)",
        [(mbid, title, title in known) for title in titles],
    )


def look_up(conn: sqlite3.Connection, mbid: str, own_titles: Collection[str]) -> None:
    """Compares the solos and jams with the titles of the artist's own tracks. If the answer
    changed, the shows are marked to be read again."""
    changed = [
        (row["title"] in own_titles, mbid, row["title"])
        for row in conn.execute("SELECT * FROM solos WHERE artist_mbid = ?", [mbid])
        if (row["title"] in own_titles) != bool(row["in_library"])
    ]
    if not changed:
        return
    conn.executemany("UPDATE solos SET in_library = ? WHERE artist_mbid = ? AND title = ?", changed)
    conn.execute("UPDATE tracked_artists SET read_at = NULL WHERE mbid = ?", [mbid])
