"""The statistics of a tour: a few numbers, and how many of its songs are from each album.

A song counts for the earliest studio album in the library on which the artist on tour recorded it,
or for the best other one, such as a single or a live album, if it is on none.
A missing song counts for the album that Tourtape offers to add. Each rebuild looks the first up,
as it reads the artist's tracks anyway.
"""

import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, replace
from hashlib import sha256

from tourtape import originals
from tourtape.albums import Offer
from tourtape.matching import earliest, earliest_solo, is_about
from tourtape.media_server import Track
from tourtape.song_choices import Picked
from tourtape.spelling import without_capitals
from tourtape.tours import Song, SongId, Tour

COLOURS = 8  # More couldn't be told apart. The other albums share one.


@dataclass(frozen=True)
class Album:
    title: str
    released: str | None


@dataclass(frozen=True)
class Group:
    """The songs of one album, or those without one."""

    id: str  # Stays the same whatever place it has.
    name: str
    songs: tuple[Song, ...]  # The most-played first.
    colour: str  # For the style sheet.


@dataclass(frozen=True)
class Piece:
    """A part of the strip. Both numbers are percentages of its width."""

    name: str
    songs: int
    colour: str
    start: float
    width: float


@dataclass(frozen=True)
class Statistics:
    songs_a_show: int  # The length of the typical set.
    different_songs: int
    at_every_show: int
    covers: int
    groups: tuple[Group, ...]  # Empty as long as nobody has looked into the library.
    strip: tuple[Piece, ...]


def of(
    tour: Tour, artist_mbid: str, albums: Mapping[SongId, Album], offers: Mapping[SongId, Offer]
) -> Statistics:
    """`offers` are those for missing songs."""
    groups = _groups(tour.songs, artist_mbid, albums, offers)
    return Statistics(
        songs_a_show=sum(song.typical for song in tour.songs),
        different_songs=len(tour.songs),
        at_every_show=sum(song.shows == tour.shows for song in tour.songs),
        covers=sum(_is_cover(song) for song in tour.songs),
        groups=groups,
        strip=_strip(groups, len(tour.songs)),
    )


def without_albums(statistics: Statistics) -> Statistics:
    return replace(statistics, groups=(), strip=())


def _is_cover(song: Song) -> bool:
    return bool(song.original_artist or song.original_artist_mbid)


def _groups(
    songs: Iterable[Song],
    artist_mbid: str,
    albums: Mapping[SongId, Album],
    offers: Mapping[SongId, Offer],
) -> tuple[Group, ...]:
    # Two albums can have the same title, such as the name of the band. The year tells them apart.
    found: dict[tuple[str, str], tuple[Album, list[Song]]] = {}
    covers: list[Song] = []
    others: list[Song] = []
    offered: list[tuple[Song, Album]] = []

    def add(song: Song, album: Album, key: tuple[str, str]) -> None:
        found.setdefault(key, (album, []))[1].append(song)

    for song in songs:
        offer = offers.get(song.id)
        if album := albums.get(song.id):
            add(song, album, _key(album))
        elif offer and offer.artist_mbid == artist_mbid:
            offered.append((song, Album(offer.title, offer.released)))
        else:
            (covers if _is_cover(song) else others).append(song)
    in_library = sorted(found)
    for song, album in offered:
        # The library can date it otherwise than Lidarr does. It is still the same album.
        same = [key for key in in_library if key[0] == _key(album)[0]]
        add(song, album, same[0] if len(same) == 1 else _key(album))

    ranked = sorted(
        found.items(),
        key=lambda item: (-len(item[1][1]), -sum(song.shows for song in item[1][1]), item[0]),
    )
    titles = [title for title, _ in found]
    groups = [
        Group(
            sha256(f"{title} {year}".encode()).hexdigest()[:12],
            f"{album.title} ({year})" if year and titles.count(title) > 1 else album.title,
            _by_plays(theirs),
            f"album-{number}" if number <= COLOURS else "more-albums",
        )
        for number, ((title, year), (album, theirs)) in enumerate(ranked, start=1)
    ]
    if covers:
        groups.append(Group("covers", "Covers", _by_plays(covers), "covers"))
    if others:
        groups.append(Group("others", "Other", _by_plays(others), "others"))
    return tuple(groups)


def _key(album: Album) -> tuple[str, str]:
    return without_capitals(album.title), (album.released or "")[:4]


def _by_plays(songs: list[Song]) -> tuple[Song, ...]:
    return tuple(sorted(songs, key=lambda song: -song.shows))


def _strip(groups: tuple[Group, ...], total: int) -> tuple[Piece, ...]:
    pieces: list[Piece] = []
    more = [group for group in groups if group.colour == "more-albums"]
    before = 0
    for group in groups:
        name, songs = group.name, len(group.songs)
        if group.colour == "more-albums":
            if group is not more[0]:
                continue
            songs = sum(len(album.songs) for album in more)
            name = group.name if len(more) == 1 else f"{len(more)} more albums"
        start, width = round(100 * before / total, 3), round(100 * songs / total, 3)
        pieces.append(Piece(name, songs, group.colour, start, width))
        before += songs
    return tuple(pieces)


# Which album a song is on


def look_up(
    songs: Collection[SongId],
    artist_mbid: str,
    own_tracks: list[Track],
    picks: Mapping[SongId, Picked],
    nobodies: Collection[str],
) -> dict[SongId, Album]:
    """The album of each song that the artist on tour recorded. Their own choice of a track counts
    only if it says that the song has another title in the library, or is by someone else.
    `nobodies` are from originals.py."""
    names = {originals.comparable(track.album_artist or "") for track in own_tracks}

    def is_own(picked: Picked) -> bool:
        if picked.artist_key in nobodies and picked.artist_key != artist_mbid:
            # On a compilation, the name tells who it is.
            return originals.comparable(picked.artist or "") in names - {""}
        return picked.artist_key == artist_mbid

    titles: dict[SongId, list[str]] = {}  # What to look for, the best first.
    for song in songs:
        picked = picks.get(song)
        if not picked or not picked.artist_key:
            titles[song] = [song.title]
        elif not is_own(picked):
            titles[song] = []
        elif is_about(song.title, picked.title):
            # The song's own title can also fit several songs, of which the user chose one.
            titles[song] = [song.title, picked.title]
        else:
            titles[song] = [picked.title]
    # Unlike for a match, the kind and the date of the album count more than the exact title.
    found = earliest({title for wanted in titles.values() for title in wanted}, own_tracks)
    albums = {}
    for song, wanted in titles.items():
        tracks = [
            earliest_solo(title, own_tracks) if song.is_solo else found[title] for title in wanted
        ]
        if track := next((track for track in tracks if track and track.album), None):
            albums[song] = Album(track.album, track.released)
    return albums


def save(conn: sqlite3.Connection, tour_id: int, albums: Mapping[SongId, Album]) -> None:
    conn.execute("DELETE FROM song_albums WHERE tour_id = ?", [tour_id])
    conn.executemany(
        "INSERT INTO song_albums (tour_id, title, original_artist, original_artist_mbid, album,"
        " released) VALUES (?, ?, ?, ?, ?, ?)",
        [(tour_id, *song, album.title, album.released) for song, album in albums.items()],
    )


def saved(conn: sqlite3.Connection, artist_mbid: str) -> dict[SongId, Album]:
    """For the artist's latest tour."""
    rows = conn.execute(
        "SELECT song_albums.* FROM song_albums JOIN tours ON tours.id = tour_id"
        " WHERE artist_mbid = ? AND latest = 1",
        [artist_mbid],
    )
    return {
        SongId(row["title"], row["original_artist"], row["original_artist_mbid"]): Album(
            row["album"], row["released"]
        )
        for row in rows
    }
