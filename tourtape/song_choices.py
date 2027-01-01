"""What the user decided about single songs: which track to use, or to ignore the song.

A choice belongs to the song and the artist who plays it, so it counts on all of their tours. A
rebuild puts the choices on top of what matching.py finds. It also notices better matches: tracks
that matching.py finds now and that weren't there when the user chose.
"""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from difflib import SequenceMatcher

from tourtape import playlist_choices
from tourtape.media_server import Track
from tourtape.originals import WITHOUT_ID
from tourtape.spelling import by_sound, simple
from tourtape.tours import SongId

LIKELY_TITLES = 5
LIKELY_TRACKS = 12  # A title can be on many albums.


@dataclass(frozen=True)
class Picked:
    """The chosen track, as it was then."""

    id: str | None  # None if it was chosen in another library.
    guid: str | None
    title: str
    artist: str | None
    artist_key: str | None  # As in Library.tracks.
    album: str | None


@dataclass(frozen=True)
class Better:
    id: str
    title: str
    artist: str | None
    album: str | None


@dataclass(frozen=True)
class Choice:
    artist_mbid: str
    artist: str
    song: SongId
    picked: Picked | None  # None for an ignored song.
    known: frozenset[str] | None  # None until a rebuild has looked what there is.
    better: Better | None

    @property
    def ignored(self) -> bool:
        return self.picked is None

    def knows(self, track: Track) -> bool:
        """Whether the user chose although this track was there, or declined it later."""
        return bool(self.known and self.known & _marks(track))


def _marks(track: Track | Better) -> set[str]:
    """A track can get a new ID, or a new title. It is still the same one."""
    return {track.id, f"{track.title}\n{track.album}"}


# For the pages


def of(conn: sqlite3.Connection, mbid: str) -> dict[SongId, Choice]:
    rows = conn.execute("SELECT * FROM song_choices WHERE artist_mbid = ?", [mbid])
    return {choice.song: choice for choice in map(_choice, rows)}


def everyones(conn: sqlite3.Connection) -> list[Choice]:
    choices = map(_choice, conn.execute("SELECT * FROM song_choices"))
    return sorted(choices, key=lambda c: (simple(c.artist), c.artist_mbid, simple(c.song.title)))


def better_matches(conn: sqlite3.Connection) -> list[Choice]:
    """The choices for whose songs a better match waits for an answer."""
    tracked = {row["mbid"] for row in conn.execute("SELECT mbid FROM tracked_artists")}
    return [c for c in everyones(conn) if c.better and c.artist_mbid in tracked]


def count_better(conn: sqlite3.Connection) -> int:
    [number] = conn.execute(
        "SELECT count(*) FROM song_choices WHERE better IS NOT NULL"
        " AND artist_mbid IN (SELECT mbid FROM tracked_artists)"
    ).fetchone()
    return number


def with_track(conn: sqlite3.Connection) -> list[str]:
    """The artists, by MusicBrainz ID, for whose songs the user chose a track."""
    rows = conn.execute("SELECT DISTINCT artist_mbid FROM song_choices WHERE ignored = 0")
    return [row["artist_mbid"] for row in rows]


def count_ignored(conn: sqlite3.Connection) -> int:
    return conn.execute("SELECT count(*) FROM song_choices WHERE ignored = 1").fetchone()[0]


def find_song(conn: sqlite3.Connection, mbid: str, key: str) -> tuple[str, SongId] | None:
    """The name of the artist and their song with this key. It is on their latest tour, or there
    is a choice about it."""
    return next((found for found in _known(conn, mbid) if found[1].key == key), None)


def known(conn: sqlite3.Connection, mbid: str) -> set[SongId]:
    """The songs of this artist that `find_song` finds, so they have a page."""
    return {song for _, song in _known(conn, mbid)}


def _known(conn: sqlite3.Connection, mbid: str) -> list[tuple[str, SongId]]:
    rows = conn.execute(
        "SELECT ifnull(artist.name, tours.artist_name) AS artist, title,"
        " ifnull(original_artist, '') AS original_artist,"
        " ifnull(original_artist_mbid, '') AS original_artist_mbid"
        " FROM tour_songs JOIN tours ON tours.id = tour_songs.tour_id AND latest = 1"
        " LEFT JOIN tracked_artists artist ON artist.mbid = artist_mbid WHERE artist_mbid = ?1"
        " UNION ALL SELECT artist_name, title, original_artist, original_artist_mbid"
        " FROM song_choices WHERE artist_mbid = ?1",
        [mbid],
    )
    return [(artist or "this artist", SongId(*song)) for artist, *song in rows]


def named(title: str, album: str | None) -> str:
    """A track, in words for the user."""
    return f"{title} from {album}" if album else title


# What the user decides. Ask for a rebuild in the same transaction.


def choose(
    conn: sqlite3.Connection, mbid: str, artist: str, song: SongId, track: Track, artist_key: str
) -> None:
    """`artist_key` is that of the artist who has the track in the library."""
    conn.execute(
        "REPLACE INTO song_choices (artist_mbid, artist_name, title, original_artist,"
        " original_artist_mbid, ignored, track_id, track_guid, track_title, track_artist,"
        " track_artist_key, track_album) VALUES (?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?)",
        [
            *(mbid, artist, *song),
            *(track.id, track.guid, track.title, track.artist, artist_key, track.album),
        ],
    )
    # So that no page has to wait for the rebuild.
    conn.execute(
        "UPDATE matches SET track_id = ?, album = ?, track_title = ?, by_original_artist = 0,"
        " chosen = 1, recorded_by = ?"
        " WHERE tour_id IN (SELECT id FROM tours WHERE artist_mbid = ? AND latest = 1)"
        " AND title = ? AND original_artist = ? AND original_artist_mbid = ?",
        [
            *(track.id, track.album, track.title),
            None if artist_key == mbid else track.artist,
            *(mbid, *song),
        ],
    )


def ignore(conn: sqlite3.Connection, mbid: str, artist: str, song: SongId) -> None:
    conn.execute(
        "REPLACE INTO song_choices (artist_mbid, artist_name, title, original_artist,"
        " original_artist_mbid, ignored) VALUES (?, ?, ?, ?, ?, 1)",
        [mbid, artist, *song],
    )
    # A song without a row was not looked for, so it isn't missing from now on.
    conn.execute(
        "DELETE FROM matches WHERE tour_id IN (SELECT id FROM tours WHERE artist_mbid = ?)"
        " AND title = ? AND original_artist = ? AND original_artist_mbid = ?",
        [mbid, *song],
    )


def let_tourtape_decide(conn: sqlite3.Connection, mbid: str, song: SongId) -> None:
    """Forgets the choice."""
    conn.execute(
        "DELETE FROM song_choices WHERE artist_mbid = ?"
        " AND title = ? AND original_artist = ? AND original_artist_mbid = ?",
        [mbid, *song],
    )


def stop_ignoring(conn: sqlite3.Connection, mbid: str, song: SongId) -> None:
    """Forgets that the user ignored it, and lists it as missing again, unless songs like it are
    left out. This needs no rebuild: the next check looks whether it still is missing, or
    album_arrivals.py if its album is on its way."""
    let_tourtape_decide(conn, mbid, song)
    conn.execute(
        "INSERT INTO matches (tour_id, title, original_artist, original_artist_mbid)"
        " SELECT tour_id, title, ifnull(original_artist, ''), ifnull(original_artist_mbid, '')"
        " FROM tour_songs JOIN tours ON tours.id = tour_id"
        " WHERE artist_mbid = ? AND latest = 1 AND title = ?"
        " AND ifnull(original_artist, '') = ? AND ifnull(original_artist_mbid, '') = ?"
        " AND (typical OR ?)"
        " ON CONFLICT DO NOTHING",
        [mbid, *song, playlist_choices.chosen(conn)["other-songs"] != "leave_out"],
    )
    # Its album can have arrived meanwhile, and the rebuild for that left the song out.
    conn.execute(
        "UPDATE album_arrivals SET seen = NULL WHERE EXISTS (SELECT 1 FROM json_each(songs)"
        " WHERE json_extract(value, '$[0]') = ? AND json_extract(value, '$[1]') = ?)",
        [mbid, song.title],
    )


def keep_mine(conn: sqlite3.Connection, choice: Choice) -> None:
    """Declines the better match for good. This needs no rebuild."""
    _save(conn, choice, {*(choice.known or ()), *_marks(choice.better)}, None)


# For a rebuild


def know(conn: sqlite3.Connection, choice: Choice, tracks: Iterable[Track]) -> None:
    """These are there already, so none of them can be a better match later."""
    _save(conn, choice, {mark for track in tracks for mark in _marks(track)}, None)


def offer(conn: sqlite3.Connection, choice: Choice, track: Track) -> None:
    _save(conn, choice, choice.known, Better(track.id, track.title, track.artist, track.album))


def withdraw_offers(conn: sqlite3.Connection, mbid: str) -> None:
    """What was better may be gone, or its song may not be on the tour any more."""
    conn.execute("UPDATE song_choices SET better = NULL WHERE artist_mbid = ?", [mbid])


def forget_library(conn: sqlite3.Connection) -> None:
    """Another library was chosen, where the IDs mean something else. The titles still count."""
    conn.execute(
        "UPDATE song_choices SET track_id = NULL, track_guid = NULL, known = NULL, better = NULL,"
        " track_artist_key = CASE WHEN track_artist_key LIKE ? THEN NULL ELSE track_artist_key END",
        [f"{WITHOUT_ID}%"],
    )


# Suggestions


def likely(title: str, tracks: Iterable[Track]) -> list[Track]:
    """The tracks whose titles look or sound most like this one, best first. This is only for the
    order in which a person sees them, never for a match."""
    wanted = by_sound(title)

    def likeness(track: Track) -> float:
        return SequenceMatcher(None, wanted, by_sound(track.title)).ratio()

    ranked = sorted(tracks, key=lambda track: (-likeness(track), simple(track.title)))
    titles = list(dict.fromkeys(simple(track.title) for track in ranked))[:LIKELY_TITLES]
    return [track for track in ranked if simple(track.title) in titles][:LIKELY_TRACKS]


# Rows


def _save(
    conn: sqlite3.Connection, choice: Choice, known: Iterable[str] | None, better: Better | None
) -> None:
    conn.execute(
        "UPDATE song_choices SET known = ?, better = ? WHERE artist_mbid = ?"
        " AND title = ? AND original_artist = ? AND original_artist_mbid = ?",
        [
            None if known is None else json.dumps(sorted(known)),
            better and json.dumps([better.id, better.title, better.artist, better.album]),
            choice.artist_mbid,
            *choice.song,
        ],
    )


def _choice(row: sqlite3.Row) -> Choice:
    picked = Picked(
        row["track_id"],
        row["track_guid"],
        row["track_title"],
        row["track_artist"],
        row["track_artist_key"],
        row["track_album"],
    )
    return Choice(
        artist_mbid=row["artist_mbid"],
        artist=row["artist_name"],
        song=SongId(row["title"], row["original_artist"], row["original_artist_mbid"]),
        picked=None if row["ignored"] else picked,
        known=None if row["known"] is None else frozenset(json.loads(row["known"])),
        better=Better(*json.loads(row["better"])) if row["better"] else None,
    )
