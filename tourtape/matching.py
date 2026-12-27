"""Chooses the track in the library for each song. Nothing else decides what a match is."""

from collections.abc import Iterable

from tourtape.media_server import Track
from tourtape.tours import SongId


def match(songs: Iterable[SongId], own_tracks: list[Track]) -> dict[SongId, Track | None]:
    """The match of each song, or None for a missing song.

    `own_tracks` are those of the artist who played the songs. For now, only the exact title counts.
    """
    by_title: dict[str, Track] = {}
    for track in sorted(own_tracks, key=_oldest_first):
        by_title.setdefault(track.title, track)
    return {song: by_title.get(song.title) for song in songs}


def _oldest_first(track: Track) -> tuple:
    # The ID comes last, so that the choice is the same each time.
    return track.year is None, track.year, track.id
