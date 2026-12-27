"""Chooses the track in the library for each song. Nothing else decides what a match is.

A wrong song is worse than a missing one, so a title that could be several songs has no match.
"""

import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from enum import IntEnum
from itertools import combinations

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


def earliest(songs: Iterable[str], tracks: list[Track]) -> dict[str, Track | None]:
    """For each title of a song, the track on the best album: the kind and the date of the album
    decide before the spelling. Which tracks count as the song at all is the same as in `match`,
    and so is the choice if no title has it without leaving out a bracketed part."""
    titled = _titled(tracks)
    return {song: _earliest(Title(song), titled) for song in songs}


def _earliest(wanted: Title, tracks: list[tuple[Title, Track]]) -> Track | None:
    found = _found(wanted, tracks)
    best = _best(wanted, tracks)
    if not best or max(found) == Likeness.BRACKETS:
        return best
    same = found.get(Likeness.EXACT, []) + found.get(Likeness.CAPITALS, [])
    loose = [
        candidate
        for candidate in found.get(Likeness.LOOSE, [])
        if not candidate[0].clashes_with(wanted)
    ]
    if not same:
        same = found[Likeness.LOOSE]  # They don't clash, or there would be no best one.
    elif not _clash(loose):
        same += loose
    return min(
        same,
        key=lambda candidate: (
            *_preference(candidate)[:3],  # The kind of album and its date.
            -(wanted.likeness(candidate[0]) or 0),
            _preference(candidate),
        ),
    )[1]


def _found(
    wanted: Title, tracks: list[tuple[Title, Track]]
) -> dict[Likeness, list[tuple[Title, Track]]]:
    found: dict[Likeness, list[tuple[Title, Track]]] = {}
    for title, track in tracks:
        if likeness := wanted.likeness(title):
            found.setdefault(likeness, []).append((title, track))
    return found


def _best(wanted: Title, tracks: list[tuple[Title, Track]]) -> Track | None:
    found = _found(wanted, tracks)
    if not found:
        return None
    closest = max(found)
    if closest <= Likeness.LOOSE and _clash(found[closest]):
        return None

    def preference(candidate: tuple[Title, Track]) -> tuple:
        kind, *rest = _preference(candidate)
        return kind, not wanted.has_accents_of(candidate[0]), *rest

    return min(found[closest], key=preference)[1]


def _clash(candidates: list[tuple[Title, Track]]) -> bool:
    """Whether they can be different songs, although they all resemble the same title."""
    titles = list({title.text: title for title, _ in candidates}.values())
    return any(one.clashes_with(other) for one, other in combinations(titles, 2))


def _preference(candidate: tuple[Title, Track]) -> tuple:
    title, track = candidate
    kind = max(track.album_kind, title.version)
    # The ID comes last, so that the choice is the same each time.
    return kind, track.released is None, track.released or "", title.is_version, track.id


class Likeness(IntEnum):
    """How much two titles are alike, if they can be the same song at all."""

    BRACKETS = 1  # The same if a bracketed part is left out, which only one of them has.
    LOOSE = 2  # The same but for accents, punctuation, guests and what version it is.
    CAPITALS = 3  # The same but for capitals.
    EXACT = 4


# These rules are for the words of a bracketed part, or for a piece of it: in "(Live, Part 2)"
# the pieces are "live" and "part 2".

NUMBER = r"(?:\d+|[ivx]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
NUMBERS = re.compile(rf"{NUMBER}(?: {NUMBER})*$")
# A piece like this makes it another song.
ANOTHER_SONG = re.compile(
    rf"(?:no|number|vol|volume|act) {NUMBER}"
    r"|.*\b(?:parts?|chapter|movement|reprise|intro|outro|interlude|prelude|coda|continued)\b"
)
# One of these words makes it a version that belongs on another kind of album.
LIVE = re.compile(r"\b(?:live|unplugged|concert)\b")
UNUSUAL = re.compile(
    r"\b(?:demo|remix|instrumental|acoustic|karaoke|a cappella|rehearsal|outtake"
    r"|alternate|alternative|take \d+)\b"
    r"|^(?!(?:(?:\d+|original|album|single|digital|mono|stereo|live) )+mix$).*\bmix$"
)
# A part like this only tells which version of the song it is, or who the guests are.
VERSION = re.compile(
    r"(?:feat|ft|featuring)\b"
    r"|(?:(?:\d+|recorded) )*live(?: (?:at|in|from|on|\d+)\b.*)?$"
    r"|.*\b(?:remaster|remastered|version|edit|mix|mono|stereo|bonus|deluxe|explicit"
    r"|sessions?|recording|bootleg|unplugged|in concert)\b"
)

PIECES = re.compile(r"[,;:/]|\s[-\u2010-\u2015]\s")
BRACKETED = re.compile(r"[(\[{【]((?:[^()\[\]{}【】]|[(\[{【][^()\[\]{}【】]*[)\]}】])*)[)\]}】]")
GUESTS = re.compile(r"(?<=\S)\s+(?:feat\.|featuring\s)([^()\[\]{}【】]*)")
PART = re.compile(r"\bpt(s?)(?:\b\.?|(?=\d))")
BETWEEN_DIGITS = re.compile("(?<=[0-9])[-.,:'/\u2010-\u2015]+(?=[0-9])")
INSIDE_WORDS = "'’‘ʼʻ."  # noqa: RUF001


class Title:
    """A title, taken apart for comparing it."""

    def __init__(self, text: str):
        self.text = unicodedata.normalize("NFC", text.strip())
        self._small = without_capitals(self.text)
        # Of a version that belongs on another kind of album, such as "Song (Live)", that kind.
        self.version = AlbumKind.STUDIO_ALBUM
        self.is_version = False
        plain = without_capitals(self.text.replace("\N{ACUTE ACCENT}", "'"))
        plain = GUESTS.sub(_what_makes_another_song, PART.sub(r"part\1 ", plain))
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
        full, short = full + plain[end:], short + plain[end:]
        self._full = _forms(full)
        self._full_plain = _forms(without_accents(full))
        self._short = _forms(short)
        self._short_plain = _forms(without_accents(short))
        self._has_accents = without_accents(full) != full
        self._extras = extras

    def _judge(self, inside: str, before: str, after: str) -> tuple[str, bool]:
        """What to keep of a bracketed part, and whether that may be left out as well."""
        words = without_accents(_words(inside))
        if LIVE.search(words):
            self.version = max(self.version, AlbumKind.LIVE)
        if UNUSUAL.search(words):
            self.version = max(self.version, AlbumKind.OTHER)
        if VERSION.match(words) or UNUSUAL.search(words):
            self.is_version = True
            return _what_makes_another_song(inside), False
        if NUMBERS.match(words) or _what_makes_another_song(inside).strip():
            return f" {inside} ", False
        if _is_letter(before[-1:]) or _is_letter(after[:1]):
            return inside, False  # A part of a word, as in "(Un)Happy".
        return f" {inside} ", True

    def likeness(self, other: Title) -> Likeness | None:
        if self.text == other.text:
            return Likeness.EXACT
        if self._small == other._small:
            return Likeness.CAPITALS
        if self._full_plain & other._full_plain:
            return Likeness.LOOSE
        if self._short_plain & other._short_plain:
            if self._extras == other._extras:
                return Likeness.LOOSE  # They only have the brackets in different places.
            if not self._extras or not other._extras:
                return Likeness.BRACKETS
        return None

    def has_accents_of(self, other: Title) -> bool:
        """Of two titles that resemble each other: whether their accents are the same too."""
        return bool(self._full & other._full or self._short & other._short)

    def clashes_with(self, other: Title) -> bool:
        """Whether two titles that resemble a third one are different songs, such as
        "Song (Blue)" and "Song (Red)", or "Só" and "Sò". "So" can be either of those two."""
        if (self.likeness(other) or 0) < Likeness.LOOSE:
            return True
        return self._has_accents and other._has_accents and not self._full & other._full


def _what_makes_another_song(text: str | re.Match) -> str:
    """The pieces of a bracketed part, or of the names of guests, that always count."""
    pieces = PIECES.split(text if isinstance(text, str) else text[1])
    kept = [piece for piece in pieces if ANOTHER_SONG.match(without_accents(_words(piece)))]
    return "".join(f" {piece} " for piece in kept) or " "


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
