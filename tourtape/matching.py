"""Chooses the track in the library for each song. Nothing else decides what a match is.

A wrong song is worse than a missing one, so a title that could be several songs has no match.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import IntEnum

from tourtape.media_server import AlbumKind, Track
from tourtape.spelling import without_accents, without_capitals
from tourtape.tours import SongId


@dataclass(frozen=True)
class Match:
    track: Track
    by_original_artist: bool  # And not by the artist who played the song.


def match(
    songs: Iterable[SongId], own_tracks: list[Track], tracks_of: Callable[[str], list[Track]]
) -> dict[SongId, Match | None]:
    """The match of each song, or None for a missing song.

    `own_tracks` are those of the artist who played the songs. `tracks_of` gets those of an
    original artist by their MusicBrainz ID. It is asked only for covers without an own match.
    """
    own = _titled(own_tracks)
    originals: dict[str, list[tuple[Title, Track]]] = {}
    matches: dict[SongId, Match | None] = {}
    for song in songs:
        title, mbid = Title(song.title), song.original_artist_mbid
        track, by_original_artist = _best(title, own), False
        if not track and mbid:
            if mbid not in originals:
                originals[mbid] = _titled(tracks_of(mbid))
            track, by_original_artist = _best(title, originals[mbid]), True
        matches[song] = Match(track, by_original_artist) if track else None
    return matches


def _titled(tracks: list[Track]) -> list[tuple[Title, Track]]:
    return [(Title(track.title), track) for track in tracks]


def _best(wanted: Title, tracks: list[tuple[Title, Track]]) -> Track | None:
    found: dict[Likeness, list[tuple[Title, Track]]] = {}
    for title, track in tracks:
        if likeness := wanted.likeness(title):
            found.setdefault(likeness, []).append((title, track))
    if not found:
        return None
    closest = max(found)
    candidates = found[closest]
    if closest < Likeness.EXACT:
        # They all resemble the title, but do they resemble each other? If not, they are
        # different songs, such as "Song (Blue)" and "Song (Red)" for "Song".
        needed = min(closest + 1, Likeness.SPELLING)
        titles = list({title.text: title for title, _ in candidates}.values())
        for number, title in enumerate(titles):
            if any((title.likeness(other) or 0) < needed for other in titles[:number]):
                return None
    return min(candidates, key=_preference)[1]


def _preference(candidate: tuple[Title, Track]) -> tuple:
    title, track = candidate
    kind = max(track.album_kind, title.version)
    # The ID comes last, so that the choice is the same each time.
    return kind, track.released is None, track.released or "", title.is_version, track.id


class Likeness(IntEnum):
    """How much two titles are alike, if they can be the same song at all."""

    BRACKETS = 1  # The same if a bracketed part is left out, which only one of them has.
    ACCENTS = 2  # The same without accents.
    SPELLING = 3  # The same but for capitals, punctuation, guests and what version it is.
    EXACT = 4


COUNTED = r"(?:parts?|no|number|vol|volume|chapter|act|movement)"
NUMBER = r"(?:\d+|[ivx]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
# Bracketed parts that make it another song, such as "(Part 2)", "(II)" and "(Reprise)".
ANOTHER_SONG = re.compile(
    rf"{NUMBER}(?: {NUMBER})*$|{COUNTED} {NUMBER}"
    r"|.*\b(?:reprise|intro|outro|interlude|prelude|coda|continued)\b"
)
# Bracketed parts that only tell which version of the song it is, or who the guests are.
LIVE = re.compile(
    r"(?:(?:\d+|recorded|acoustic) )*live"
    r"(?: (?:at|in|from|on|version|sessions?|recording|acoustic|\d+)\b.*)?$"
)
UNUSUAL = re.compile(
    r"(?!(?:(?:\d+|original|album|single|digital|mono|stereo) )+mix$)"
    r".*\b(?:demo|remix|mix|instrumental|acoustic|karaoke|a cappella|rehearsal|outtake"
    r"|alternate|alternative|take \d+)\b"
)
USUAL = re.compile(
    r"(?:feat|ft|featuring)\b"
    r"|.*\b(?:remaster|remastered|version|edit|mix|mono|stereo|bonus|deluxe|explicit)\b"
)

BRACKETED = re.compile(r"[(\[{【]((?:[^()\[\]{}【】]|[(\[{【][^()\[\]{}【】]*[)\]}】])*)[)\]}】]")
GUESTS = re.compile(r"(?<=\S)\s+(?:feat\.|featuring\s)[^()\[\]{}【】]*")
PART = re.compile(r"\bpt(s?)(?:\b\.?|(?=\d))")
BETWEEN_DIGITS = re.compile("(?<=[0-9])[-.,:'/\u2010-\u2015]+(?=[0-9])")
INSIDE_WORDS = "'’‘ʼʻ."  # noqa: RUF001


class Title:
    """A title, taken apart for comparing it."""

    def __init__(self, text: str):
        self.text = unicodedata.normalize("NFC", text.strip())
        # Of a version that belongs on another kind of album, such as "Song (Live)", that kind.
        self.version = AlbumKind.STUDIO_ALBUM
        self.is_version = False
        plain = without_capitals(self.text.replace("\N{ACUTE ACCENT}", "'"))
        plain = GUESTS.sub(" ", PART.sub(r"part\1 ", plain))
        # Bracketed parts that may be left out: with them, without them, and they alone.
        full, short, extras, end = "", "", set(), 0
        outside_all = BRACKETED.sub("", plain).strip()
        if outside_all and not _words(outside_all):
            plain = ""  # Only signs, as in "!!! (Live)". The rest alone isn't the title.
        elif outside_all:  # Otherwise the brackets hold the title itself.
            for found in BRACKETED.finditer(plain):
                outside, inside = plain[end : found.start()], found[1]
                kept, may_go = self._judge(inside, plain[: found.start()], plain[found.end() :])
                full += outside + kept
                short += outside + (" " if may_go else kept)
                if may_go:
                    extras.add(without_accents(_words(inside)))
                end = found.end()
        self._full = _forms(full + plain[end:])
        self._full_plain = _forms(without_accents(full + plain[end:]))
        self._short_plain = _forms(without_accents(short + plain[end:]))
        self._extras = extras

    def _judge(self, inside: str, before: str, after: str) -> tuple[str, bool]:
        """What to keep of a bracketed part, and whether that may be left out as well."""
        words = without_accents(_words(inside))
        if ANOTHER_SONG.match(words):
            return f" {inside} ", False
        for pattern, version in (
            (LIVE, AlbumKind.LIVE),
            (UNUSUAL, AlbumKind.OTHER),
            (USUAL, AlbumKind.STUDIO_ALBUM),
        ):
            if pattern.match(words):
                self.version = max(self.version, version)
                self.is_version = True
                return " ", False
        if _is_letter(before[-1:]) or _is_letter(after[:1]):
            return inside, False  # A part of a word, as in "(Un)Happy".
        return f" {inside} ", True

    def likeness(self, other: Title) -> Likeness | None:
        if self.text == other.text:
            return Likeness.EXACT
        if self._full & other._full:
            return Likeness.SPELLING
        if self._full_plain & other._full_plain:
            return Likeness.ACCENTS
        if self._short_plain & other._short_plain:
            if self._extras == other._extras:
                return Likeness.ACCENTS  # They only have the brackets in different places.
            if not self._extras or not other._extras:
                return Likeness.BRACKETS
        return None


def _forms(text: str) -> set[str]:
    """The text without punctuation. A sign can stand between two words or inside one, and people
    differ on that ("Good-bye", "Goodbye", "Good bye"), so there are several ways to do it."""
    text = BETWEEN_DIGITS.sub(" ", text)  # "6.6" is never "66".
    usual = "".join("" if c in INSIDE_WORDS else c for c in text)
    joined = "".join("" if _is_sign(c) else c for c in text)
    # A title made only of signs has no form, so that it isn't like every other such title.
    return {form for form in (_words(usual), _words(text), _words(joined)) if form}


def _words(text: str) -> str:
    return " ".join("".join(" " if _is_sign(c) else c for c in text).split())


def _is_sign(character: str) -> bool:
    # Not every symbol: "1+1" isn't "11", and "★" can be a whole title.
    return character in "`~^|" or unicodedata.category(character)[0] == "P"


def _is_letter(character: str) -> bool:
    """Of a script with capitals. Only those reliably put spaces between words."""
    return character.lower() != character.upper()
