"""Works out a tour from its shows: which songs were played, how often and where in a show."""

import re
from collections import Counter
from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
from statistics import mean, median
from typing import NamedTuple

from tourtape.setlistfm import Show, SongPlayed
from tourtape.solos import is_solo


class SongId(NamedTuple):
    """Tells the songs of a tour apart. Two songs with the same title are different if they are
    by different artists. What doesn't apply is ''."""

    title: str
    original_artist: str  # Of a cover.
    original_artist_mbid: str

    @property
    def is_solo(self) -> bool:
        """Whether this is a solo or jam, going by the title."""
        return is_solo(self.title, cover=bool(self.original_artist))

    @property
    def key(self) -> str:
        """For addresses of pages. It is the same on every tour."""
        return sha256(repr(tuple(self)).encode()).hexdigest()[:16]


@dataclass(frozen=True)
class Song:
    title: str
    original_artist: str | None  # Of a cover.
    original_artist_mbid: str | None
    shows: int  # In how many shows of the tour it was played.
    position: float  # Its average place in a show, from 0 (the start) to 1 (the end).
    encore_share: float  # How many of those times it was in an encore, from 0 to 1.
    typical: bool  # Whether it is in the typical set.

    @property
    def id(self) -> SongId:
        return SongId(self.title, self.original_artist or "", self.original_artist_mbid or "")

    @property
    def encore(self) -> bool:
        return self.encore_share > 0.5


@dataclass(frozen=True)
class Tour:
    label: str
    shows: int
    first_day: date
    last_day: date
    credit_url: str
    songs: tuple[Song, ...]  # The typical set in concert order, then the other songs.


def usable(show: Show, today: date) -> bool:
    """Shows in the future and shows without songs are ignored everywhere. Solos and jams are no
    songs here even if the library has them, so that it never decides which tour is the latest."""
    return show.day <= today and any(
        not identity.is_solo for song in show.setlist for identity in _identities(song)
    )


def solos(shows: list[Show]) -> set[str]:
    """The titles of all solos and jams in these shows."""
    return {
        identity.title
        for show in shows
        for song in show.setlist
        for identity in _identities(song)
        if identity.is_solo
    }


def work_out(label: str, shows: list[Show], solos_in_library: Collection[str]) -> Tour:
    """The tour that these shows make up. All must be usable, and there must be at least one.

    Solos and jams are left out, except those whose titles are in `solos_in_library`.
    """
    shows = sorted(shows, key=lambda show: (show.day, show.id))
    played: dict[SongId, list[tuple[Show, float, bool]]] = {}
    lengths = []
    for show, entries in zip(shows, _songs(shows, solos_in_library), strict=True):
        # A song that was played twice counts once, where it came first.
        songs: dict[SongId, bool] = {}
        for identity, encore in entries:
            songs.setdefault(identity, encore)
        lengths.append(len(songs))
        for number, (identity, encore) in enumerate(songs.items()):
            place = (number + 0.5) / len(songs)
            played.setdefault(identity, []).append((show, place, encore))

    # The most-played first. After a tie comes the song played more recently, and then an order
    # that stays the same each time.
    def rank(identity: SongId) -> tuple:
        times = played[identity]
        last = times[-1][0]
        return -len(times), -last.day.toordinal(), mean(place for _, place, _ in times), identity

    ranked = sorted(played, key=rank)
    length = int(median(lengths) + 0.5)  # Between two lengths, the longer one.
    songs = []
    for number, identity in enumerate(ranked):
        times = played[identity]
        title, original_artist, original_artist_mbid = identity
        songs.append(
            Song(
                title=title,
                original_artist=original_artist or None,
                original_artist_mbid=original_artist_mbid or None,
                shows=len(times),
                position=mean(place for _, place, _ in times),
                encore_share=sum(encore for _, _, encore in times) / len(times),
                typical=number < length,
            )
        )
    # Encore songs come last, even if they were in the main set at some shows.
    typical = sorted(songs[:length], key=lambda song: (song.encore, song.position))
    return Tour(
        label=label,
        shows=len(shows),
        first_day=shows[0].day,
        last_day=shows[-1].day,
        credit_url=shows[-1].credit_url,
        songs=(*typical, *songs[length:]),
    )


def _songs(shows: list[Show], solos_in_library: Collection[str]) -> list[list[tuple[SongId, bool]]]:
    """The songs of each show and whether they were in an encore. Medleys are split, and then
    solos and jams are left out.

    setlist.fm names one original artist, or none, for a whole medley. So a song of a medley is
    the one that was played outside of medleys under the same title, if there is one. Otherwise
    the original artist that its medleys name most often counts.
    """
    alone: Counter[SongId] = Counter()
    in_medleys: Counter[SongId] = Counter()
    for show in shows:
        for song in show.setlist:
            identities = _identities(song)
            (in_medleys if len(identities) > 1 else alone).update(identities)
    likeliest: dict[str, SongId] = {}
    for identity in sorted(alone | in_medleys, key=lambda i: (alone[i], in_medleys[i], i)):
        likeliest[identity.title] = identity

    def name(song: SongPlayed) -> list[SongId]:
        return [i if i in alone or i.is_solo else likeliest[i.title] for i in _identities(song)]

    return [
        [
            (identity, song.encore)
            for song in show.setlist
            for identity in name(song)
            if identity.title in solos_in_library or not identity.is_solo
        ]
        for show in shows
    ]


def _identities(song: SongPlayed) -> list[SongId]:
    """The songs in a medley such as "A / B", or the one song that this is.

    Empty ones are left out, like songs without a name. A solo or jam in a medley is never a
    cover, because the original artist is that of the songs around it.
    """
    parts = re.split(r"(?:^|\s+)/(?=\s|$)", song.title)
    titles = [part.strip() for part in parts if part.strip()]
    original = song.original_artist or "", song.original_artist_mbid or ""
    if len(titles) == 1:
        return [SongId(titles[0], *original)]
    plain = [SongId(title, "", "") for title in titles]
    return [p if p.is_solo else SongId(p.title, *original) for p in plain]
