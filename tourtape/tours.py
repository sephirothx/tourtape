"""Works out a tour from its shows: which songs were played, how often and where in a show."""

from dataclasses import dataclass
from datetime import date
from statistics import mean, median
from typing import NamedTuple

from tourtape.setlistfm import Show, SongPlayed


class SongId(NamedTuple):
    """Tells the songs of a tour apart. Two songs with the same title are different if they are
    by different artists. What doesn't apply is ''."""

    title: str
    original_artist: str  # Of a cover.
    original_artist_mbid: str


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
    """Shows in the future and shows without songs are ignored everywhere."""
    return show.day <= today and bool(show.setlist)


def work_out(label: str, shows: list[Show]) -> Tour:
    """The tour that these shows make up. All must be usable, and there must be at least one."""
    shows = sorted(shows, key=lambda show: (show.day, show.id))
    played: dict[SongId, list[tuple[Show, float, bool]]] = {}
    lengths = []
    for show in shows:
        # A song that was played twice counts once, where it came first.
        songs = {_identity(song): song for song in reversed(show.setlist)}
        in_order = sorted(songs.values(), key=show.setlist.index)
        lengths.append(len(in_order))
        for number, song in enumerate(in_order):
            place = (number + 0.5) / len(in_order)
            played.setdefault(_identity(song), []).append((show, place, song.encore))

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


def _identity(song: SongPlayed) -> SongId:
    return SongId(song.title, song.original_artist or "", song.original_artist_mbid or "")
