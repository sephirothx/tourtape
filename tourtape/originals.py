"""Finds the original artist of a cover in the library by name, for when setlist.fm gives no
MusicBrainz ID.

A wrong artist is worse than a missing song. So a name is enough only if exactly one library artist
has it and nothing speaks against them. Otherwise the user chooses. That choice is about the name,
so it counts on every tour.
"""

import json
import re
import sqlite3
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, replace

from tourtape.media_server import Track
from tourtape.spelling import without_accents, without_capitals

WITHOUT_ID = "media:"  # The key of an artist without a MusicBrainz ID begins with this.
NONE = "none"  # Chosen instead of an artist. No artist has this key.
ALBUMS_TO_NAME = 3
APOSTROPHES = re.compile("[’‘ʼʻ`\N{ACUTE ACCENT}]")  # noqa: RUF001
HYPHENS = re.compile("[\u2010-\u2015]")
# setlist.fm and media servers use these where there is no artist to name. As `_loosely` has them.
NOT_AN_ARTIST = {
    *("various", "variousartists", "va", "unknown", "unknownartist", "traditional", "trad"),
    *("anonymous", "noartist"),
}


@dataclass(frozen=True)
class Candidate:
    key: str  # As in Library.tracks.
    name: str
    albums: int = 0
    some_albums: tuple[str, ...] = ()  # The titles of a few, to tell artists apart.


@dataclass(frozen=True)
class Found:
    """What the library has under a name."""

    artist: str | None  # The key of the one to use.
    candidates: tuple[Candidate, ...]  # For the user to choose from. Empty if there is no need.
    choice: str | None  # What the user chose earlier, even if it doesn't help any more.


@dataclass(frozen=True)
class Question:
    """What the tour page shows next to a cover."""

    candidates: tuple[Candidate, ...]
    choice: str | None  # A candidate's key or NONE. None while the user still has to choose.


def comparable(name: str) -> str:
    """The name without what never makes it another artist: capitals, "&" for "and", spaces and
    the shape of apostrophes and hyphens."""
    name = HYPHENS.sub("-", APOSTROPHES.sub("'", name))
    return " ".join(without_capitals(name).replace("&", " and ").split())


def _loosely(name: str) -> str:
    """Also without accents, punctuation, spaces and "The". Artists who only have this in common
    can be different ones, so it is never enough without asking."""
    text = without_accents(comparable(name)).replace("+", " and ")
    text = re.sub(r"^the\s+(?=\S)|,\s*the$", "", " ".join(text.split()))
    kept = (c for c in text if not c.isspace() and unicodedata.category(c)[0] != "P")
    return "".join(kept) or text  # Some names have only signs.


def is_nobody(name: str) -> bool:
    """Whether this stands for several artists, or for none, as "Various Artists" does."""
    return _loosely(name) in NOT_AN_ARTIST


def nobodies(conn: sqlite3.Connection) -> set[str]:
    """The keys of the library artists that stand for several artists, or for none."""
    rows = conn.execute(
        "SELECT ifnull(mbid, 'media:' || media_id) AS key, name FROM library_artists"
    ).fetchall()
    return {row["key"] for row in rows if is_nobody(row["name"])}


class Names:
    """The names of the library artists and of the artists that setlist.fm has an ID for. Reading
    them takes a moment, so use one for several names."""

    def __init__(self, conn: sqlite3.Connection):
        self.artists = [
            (Candidate(row["key"], row["name"]), comparable(row["name"]), _loosely(row["name"]))
            for row in conn.execute(
                "SELECT ifnull(mbid, 'media:' || media_id) AS key, name FROM library_artists"
                " ORDER BY position"
            )
        ]
        self.known: dict[str, set[str]] = {}  # The MusicBrainz IDs of each name.
        for row in conn.execute(
            "SELECT original_artist AS name, original_artist_mbid AS mbid FROM tour_songs"
            " WHERE original_artist IS NOT NULL AND original_artist_mbid IS NOT NULL"
            " UNION SELECT artist_name, artist_mbid FROM tours"
        ):
            self.known.setdefault(comparable(row["name"]), set()).add(row["mbid"])


# For a rebuild


def look_up(conn: sqlite3.Connection, name: str, names: Names | None = None) -> Found:
    """Who in the library this original artist is, as far as that is certain or was chosen."""
    wanted = comparable(name)
    row = _row(conn, wanted)
    choice = _choice(row)
    if is_nobody(name):
        return Found(None, (), choice)
    names = names or Names(conn)
    same, alike = _holders(names, name)
    candidates = (*same, *alike)
    if row and choice:
        if _still_counts(row, [candidate.key for candidate in candidates]):
            return Found(None if choice == NONE else choice, candidates, choice)
    elif len(same) == 1 and _is_only_one(names, same[0]):
        return Found(same[0].key, (), None)
    return Found(None, candidates, choice)


def _holders(names: Names, name: str) -> tuple[list[Candidate], list[Candidate]]:
    """The library artists with this name, and those with a similar one. The library can have
    several entries for one artist, but only the same MusicBrainz ID proves that."""
    same: dict[str, Candidate] = {}
    alike: dict[str, Candidate] = {}
    wanted, about = comparable(name), _loosely(name)
    for candidate, exactly, loosely in names.artists:
        if exactly == wanted:
            same.setdefault(candidate.key, candidate)
        elif loosely == about:
            alike.setdefault(candidate.key, candidate)
    return list(same.values()), [c for key, c in alike.items() if key not in same]


def _is_only_one(names: Names, artist: Candidate) -> bool:
    """Whether nobody else is known who has the same name, but another MusicBrainz ID."""
    own = set() if artist.key.startswith(WITHOUT_ID) else {artist.key}
    return len(own | names.known.get(comparable(artist.name), set())) <= 1


def with_albums(candidate: Candidate, tracks: Iterable[Track]) -> Candidate:
    """`tracks` are all that the library has of them."""
    albums = {
        track.album_id or track.album: (track.album_kind, track.released or "9999", track.album)
        for track in tracks
        if track.album
    }
    titles = dict.fromkeys(title for _, _, title in sorted(albums.values()))
    return replace(candidate, albums=len(albums), some_albums=tuple(list(titles)[:ALBUMS_TO_NAME]))


def remember(conn: sqlite3.Connection, name: str, candidates: Iterable[Candidate]) -> None:
    """Keeps what the user can choose from, or that there is nothing to choose."""
    saved = [
        [candidate.key, candidate.name, candidate.albums, candidate.some_albums]
        for candidate in candidates
    ]
    conn.execute(
        "INSERT INTO original_artists (name, candidates) VALUES (?, ?)"
        " ON CONFLICT DO UPDATE SET candidates = excluded.candidates",
        [comparable(name), json.dumps(saved)],
    )


# For the pages


def question(conn: sqlite3.Connection, name: str, played_by: str) -> Question | None:
    """What there is to choose for this name since the last rebuild that looked for it. None if
    only the artist who played the cover has the name: their own recordings count anyway."""
    row = _row(conn, comparable(name))
    candidates = _candidates(row)
    if all(candidate.key == played_by for candidate in candidates):
        return None
    keys = [candidate.key for candidate in candidates]
    return Question(candidates, _choice(row) if _still_counts(row, keys) else None)


def choose(conn: sqlite3.Connection, name: str, choice: str) -> bool:
    """Saves the key of a candidate, or NONE. Returns whether that changed anything. What can't
    be chosen is ignored."""
    row = _row(conn, comparable(name))
    keys = [candidate.key for candidate in _candidates(row)]
    if not row or choice not in (*keys, NONE) or not keys:
        return False
    if choice == _choice(row) and _still_counts(row, keys):
        return False
    conn.execute(
        "UPDATE original_artists SET choice = ?, declined = ? WHERE name = ?",
        [choice, json.dumps(keys if choice == NONE else []), row["name"]],
    )
    return True


def is_used(conn: sqlite3.Connection, name: str) -> bool:
    """Whether the user chose an artist for this name, or a latest tour has a match by one. The
    library may have changed since that match was found, so this doesn't look there."""
    if _choice(_row(conn, comparable(name))) not in (None, NONE):
        return True  # A rebuild may still be on its way with that artist.
    rows = conn.execute(
        "SELECT DISTINCT original_artist FROM matches JOIN tours ON tours.id = matches.tour_id"
        " WHERE latest = 1 AND by_original_artist = 1 AND original_artist_mbid = ''"
    )
    return comparable(name) in {comparable(row["original_artist"]) for row in rows}


def in_words(conn: sqlite3.Connection, name: str, choice: str) -> str:
    """What the user chose for this name."""
    if choice == NONE:
        return f"You said that none of the artists offered is the original artist {name}."
    names = {
        candidate.key: candidate.name for candidate in _candidates(_row(conn, comparable(name)))
    }
    return f"You chose {names[choice]} from your library as the original artist {name}."


def played_by(conn: sqlite3.Connection, name: str) -> set[str]:
    """The artists, by MusicBrainz ID, whose latest tour has a cover that this name is about."""
    rows = conn.execute(
        "SELECT DISTINCT artist_mbid, original_artist FROM tour_songs"
        " JOIN tours ON tours.id = tour_songs.tour_id WHERE latest = 1"
        " AND original_artist IS NOT NULL AND original_artist_mbid IS NULL"
    )
    wanted = comparable(name)
    return {row["artist_mbid"] for row in rows if comparable(row["original_artist"]) == wanted}


def forget_library(conn: sqlite3.Connection) -> None:
    """Another library was chosen. An artist without a MusicBrainz ID has a key that means
    somebody else there."""
    conn.execute("UPDATE original_artists SET candidates = '[]'")
    conn.execute(
        "UPDATE original_artists SET choice = NULL, declined = '[]'"
        " WHERE choice LIKE 'media:%' OR declined LIKE '%\"media:%'"
    )


def _row(conn: sqlite3.Connection, name: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM original_artists WHERE name = ?", [name]).fetchone()


def _choice(row: sqlite3.Row | None) -> str | None:
    return row and row["choice"]


def _candidates(row: sqlite3.Row | None) -> tuple[Candidate, ...]:
    saved = json.loads(row["candidates"]) if row else []
    return tuple(Candidate(key, name, albums, tuple(some)) for key, name, albums, some in saved)


def _still_counts(row: sqlite3.Row, keys: list[str]) -> bool:
    """Whether the choice does for these candidates. Not if the chosen artist has left the
    library, or if one arrived whom the user didn't decline."""
    if row["choice"] == NONE:
        return set(keys) <= set(json.loads(row["declined"]))
    return row["choice"] in keys
