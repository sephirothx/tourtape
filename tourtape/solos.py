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
JAMS = {"jam", "jams", "improvisation", "improvisations", "improv"}
# Nobody is called that, so with one of these a title is more than a solo and a name.
NOT_IN_A_NAME = _set("a an the this that my your our no not is for from in of on to with")


def is_solo(title: str, cover: bool) -> bool:
    """Whether this is the title of a solo or jam. If in doubt, it is a song."""
    text = normalize("NFKC", title).casefold().strip()
    if _names_solo(text) or _names_jam(text, INSTRUMENTS | KINDS_OF_INSTRUMENT | SOLOS):
        return True
    # "Jam" is also the name of a song. If someone else recorded it first, it is that one.
    return not cover and _names_jam(text, set())


def _names_solo(text: str) -> bool:
    """An instrument and "solo", with a name before or after it, such as "Neil Sample Drum Solo",
    "Drum Solo (Neil Sample)", "Drum Solo by Neil Sample" or "Drum Solo - Neil Sample"."""
    text = text.rstrip(" !.")
    if in_brackets := re.fullmatch(r"([^(\[]+)(?:\([^()]*\)|\[[^\[\]]*\])", text):
        text = in_brackets[1]
    after = re.fullmatch(r"(.+?)(?: by | [-\u2013\u2014] )(.+)", text)
    if after and _is_name(_words(after[2])) and _ends_with_solo(_words(after[1])):
        return True
    return _ends_with_solo(_words(text))


def _ends_with_solo(words: list[str]) -> bool:
    if len(words) < 2 or words[-1] not in SOLOS or words[-2] not in INSTRUMENTS:
        return False
    known = INSTRUMENTS | KINDS_OF_INSTRUMENT | KINDS_OF_JAM | SOLOS | JAMS
    return _is_name([word for word in words if word not in known])


def _names_jam(text: str, others: set[str]) -> bool:
    """A jam or improvisation without a name: "Slow Jam" and the like are songs. With `others`,
    it is one that names an instrument."""
    words = _words(text.removesuffix(" session"))
    if not words or words[-1] not in JAMS or words == ["jams"]:
        return False
    if others and not INSTRUMENTS & set(words):
        return False
    return set(words) <= JAMS | KINDS_OF_JAM | others


def _is_name(words: list[str]) -> bool:
    return len(words) <= 3 and not NOT_IN_A_NAME & set(words)


def _words(text: str) -> list[str]:
    """Without "and" and a number at the end."""
    words = [word.strip(".") for word in re.split(r"[\s&+,/#\u2010-\u2014-]+", text)]
    words = [word for word in words if word and word != "and"]
    if words and words[-1].isdigit():
        words.pop()
        if words and words[-1] in ("part", "pt"):
            words.pop()
    if words and words[-1].endswith("solo") and words[-1][:-4] in INSTRUMENTS:  # "Drumsolo".
        words[-1:] = [words[-1][:-4], "solo"]
    return words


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
