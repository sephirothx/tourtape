"""The missing songs on the latest tours of the tracked artists.

A song is missing once a rebuild has looked for it and found no match. One that wasn't looked for
yet has no row in `matches`, so it is never listed here.
"""

import sqlite3
from dataclasses import dataclass
from hashlib import sha256

from tourtape import song_choices
from tourtape.spelling import without_accents, without_capitals
from tourtape.tours import SongId

# Matches can still hold songs that the tour doesn't have any more, so its songs count.
_MISSING = """
    FROM tracked_artists artist
    JOIN tours tour ON tour.artist_mbid = artist.mbid AND tour.latest = 1
    JOIN tour_songs song ON song.tour_id = tour.id
    JOIN matches ON matches.tour_id = tour.id
        AND matches.title = song.title
        AND matches.original_artist = ifnull(song.original_artist, '')
        AND matches.original_artist_mbid = ifnull(song.original_artist_mbid, '')
    WHERE matches.track_id IS NULL
"""


@dataclass(frozen=True)
class MissingSong:
    id: str  # Stays the same as long as this artist plays this song on their latest tour.
    song: SongId
    title: str
    original_artist: str | None  # Of a cover.
    original_artist_mbid: str | None
    is_cover: bool
    artist_mbid: str
    artist: str
    tour_label: str
    shows: int  # In how many shows of the tour it was played.
    tour_shows: int

    @property
    def key(self) -> str:
        """Of the song alone, for the address of its page."""
        return self.song.key


@dataclass(frozen=True)
class Tally:
    """What the sidebar shows on every page."""

    number: int  # How many wait for the user: missing songs and better matches.
    waiting: bool  # Whether that can change soon, because there are artists still to look at.


def tally(conn: sqlite3.Connection) -> Tally:
    [number] = conn.execute(f"SELECT count(*) {_MISSING}").fetchone()
    return Tally(number + song_choices.count_better(conn), bool(waiting(conn)))


@dataclass(frozen=True)
class Waiting:
    """A tracked artist whose missing songs aren't known yet, or may be different by now."""

    mbid: str
    name: str
    for_shows: bool  # To be read. Otherwise the songs still have to be looked for.
    is_unknown: bool  # No song was looked for yet, so nothing is known about what is missing.


def waiting(conn: sqlite3.Connection) -> list[Waiting]:
    rows = conn.execute(
        "SELECT mbid, name, read_at IS NULL AS for_shows, NOT EXISTS (SELECT 1 FROM matches"
        " JOIN tours ON tours.id = tour_id WHERE artist_mbid = mbid AND latest = 1)"
        " AND NOT EXISTS (SELECT 1 FROM song_choices WHERE artist_mbid = mbid AND ignored = 1)"
        " AS is_unknown"
        " FROM tracked_artists"
        " WHERE read_at IS NULL OR rebuild_request IS NOT NULL ORDER BY tracked_at, mbid"
    )
    return [
        Waiting(row["mbid"], row["name"], bool(row["for_shows"]), bool(row["is_unknown"]))
        for row in rows
    ]


def songs(conn: sqlite3.Connection) -> list[MissingSong]:
    """First those with the largest share of their tour's shows. After a tie come those played at
    more shows, and then the artists by name, each with their songs in the tour's order."""
    rows = conn.execute(
        "SELECT artist.mbid, artist.name, tour.label, tour.shows AS tour_shows, song.number,"
        f" song.title, song.original_artist, song.original_artist_mbid, song.shows {_MISSING}"
    ).fetchall()
    rows.sort(
        key=lambda row: (
            -row["shows"] / row["tour_shows"],
            -row["shows"],
            without_accents(without_capitals(row["name"])),
            row["mbid"],
            row["number"],
        )
    )
    return [
        MissingSong(
            id=_id(row),
            song=SongId(
                row["title"], row["original_artist"] or "", row["original_artist_mbid"] or ""
            ),
            title=row["title"],
            original_artist=row["original_artist"],
            original_artist_mbid=row["original_artist_mbid"],
            is_cover=bool(row["original_artist"] or row["original_artist_mbid"]),
            artist_mbid=row["mbid"],
            artist=row["name"],
            tour_label=row["label"],
            shows=row["shows"],
            tour_shows=row["tour_shows"],
        )
        for row in rows
    ]


def is_missing(conn: sqlite3.Connection, mbid: str, song: SongId) -> bool:
    return any((s.artist_mbid, s.song) == (mbid, song) for s in songs(conn))


def _id(row: sqlite3.Row) -> str:
    song = row["mbid"], row["title"], row["original_artist"], row["original_artist_mbid"]
    return f"missing-{sha256(repr(song).encode()).hexdigest()[:16]}"
