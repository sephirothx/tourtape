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
    """The same choice for titles of songs, but the date of the album comes before the accents."""
    titled = _titled(tracks)
    return {song: _best(Title(song), titled, date_first=True) for song in songs}


def _best(
    wanted: Title, tracks: list[tuple[Title, Track]], *, date_first: bool = False
) -> Track | None:
    """The kind of album decides between the tracks that can be this song."""

    def preference(candidate: tuple[Title, Track]) -> tuple:
        title, track = candidate
        kind = max(track.album_kind, title.version)
        other_accents = not wanted.has_accents_of(title)
        date = track.released is None, track.released or ""
        return (
            kind,
            *((date, other_accents) if date_first else (other_accents, date)),
            -(wanted.likeness(title) or 0),
            title.is_version,
            track.id,  # So that the choice is the same each time.
        )

    return min(_candidates(wanted, tracks), key=preference, default=(None, None))[1]


def _candidates(wanted: Title, tracks: list[tuple[Title, Track]]) -> list[tuple[Title, Track]]:
    """The tracks that can be this song. None if they can be different songs and no title tells
    which one is meant."""
    found: dict[Likeness, list[tuple[Title, Track]]] = {}
    for title, track in tracks:
        if likeness := wanted.likeness(title):
            found.setdefault(likeness, []).append((title, track))
    if not found:
        return []
    clear = found.get(Likeness.EXACT, []) + found.get(Likeness.SAME, [])
    if not clear:
        closest = found[max(found)]
        closest = [one for one in closest if not one[0].clashes_with(wanted)] or closest
        titles = _different(closest)
        clash = any(one.clashes_with(other) for one, other in combinations(titles, 2))
        return [] if clash else closest
    # Next to a clear title, only those count that can't be another song.
    loose = found.get(Likeness.LOOSE, [])
    others = [wanted, *_different(loose)]
    return clear + [
        (title, track)
        for title, track in loose
        if not any(title.clashes_with(other) for other in others if other.text != title.text)
    ]


def _different(candidates: list[tuple[Title, Track]]) -> list[Title]:
    return list({title.text: title for title, _ in candidates}.values())


class Likeness(IntEnum):
    """How much two titles are alike, if they can be the same song at all."""

    BRACKETS = 1  # The same if a bracketed part is left out, which only one of them has.
    LOOSE = 2  # The same but for accents, punctuation and ways to write "and" and parts.
    SAME = 3  # The same but for capitals, guests and what version it is.
    EXACT = 4


# These rules are for the words of a bracketed part, or for a piece of it: in "(Live, Part 2)"
# the pieces are "live" and "part 2".

NUMBER = r"(?:\d+|[ivx]+|one|two|three|four|five|six|seven|eight|nine|ten)\b"
NUMBERS = re.compile(rf"{NUMBER}(?: (?:and )?{NUMBER})*$")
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

# The same for what follows a dash, as in "Song - 2011 Remaster". It has to be a version as a whole,
# because a subtitle can follow a dash too: "Song - My Version of You", "Song - Live and Learn".
YEAR = r"(?: \d+)*"
KIND = r"(?:\d+(?:st|nd|rd|th)?|digital|digitally|original|album|single|radio|studio|extended|full"
KIND += r"|full length|short|long|early|alternate|alternative|bonus|deluxe|new|live|acoustic|demo"
KIND += r"|instrumental|unplugged|mono|stereo|remastered)"
WHOLE_VERSION = re.compile(
    rf"(?:{KIND} )*(?:remaster|remastered|remix|demo|acoustic|instrumental|unplugged|karaoke"
    rf"|a cappella|mono|stereo|bootleg|outtake|rehearsal|explicit|bonus track){YEAR}"
    rf"|(?:{KIND} )+(?:version|edit|mix|recording|session|bootleg){YEAR}"
    rf"|(?:(?:\d+|recorded|remastered|acoustic) )*live{YEAR}"
    r"|(?:live )?in concert|(?:(?:alternate|alternative) )?take \d+|(?:alternate|alternative) take"
)
# "Live in the Moment" or "Live on Love" is more likely a subtitle.
LIVE_SOMEWHERE = re.compile(
    r"live (?:(?:at|from) (?!last\b).+|in (?!the |a |my |your |me\b).+|on .*\d.*)"
)

PIECES = re.compile(r"[,;:/]|\s[-\u2010-\u2015]\s")
BRACKETED = re.compile(r"[(\[{【]((?:[^()\[\]{}【】]|[(\[{【][^()\[\]{}【】]*[)\]}】])*)[)\]}】]")
GUESTS = re.compile(r"(?<=\S)\s+(?:feat\.|featuring\s)([^()\[\]{}【】]*)")
DASH = re.compile(r"\s+[-\u2010-\u2015]\s+")
PART = re.compile(r"\bpt(s?)(?:\b\.?|(?=\d))")
BETWEEN_DIGITS = re.compile("(?<=[0-9])[-.,:'/&\u2010-\u2015]+(?=[0-9])")
INSIDE_WORDS = "'’‘ʼʻ."  # noqa: RUF001
# The numbers of parts, which people write as "Part 2", "Part II" or "Part Two".
ROMAN = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx"
IN_WORDS = "one two three four five six seven eight nine ten eleven twelve"
DIGITS = {word: str(n) for words in (ROMAN, IN_WORDS) for n, word in enumerate(words.split(), 1)}
PART_NUMBER = rf"(?:\d+|{'|'.join(DIGITS)})(?![{INSIDE_WORDS}]?\w)"
PART_NUMBERS = re.compile(rf"\bparts?(?:\W+(?:and\W+)?{PART_NUMBER})+")
# These are other words without their apostrophe, such as "hell" and "were".
CONTRACTIONS = re.compile(r"\b(?:(?:he|she|we|i)['\u2019](?:ll|d)|we['\u2019]re)\b")


class Title:
    """A title, taken apart for comparing it."""

    def __init__(self, text: str):
        self.text = unicodedata.normalize("NFC", text.strip())
        self._small = without_capitals(self.text)
        # Of a version that belongs on another kind of album, such as "Song (Live)", that kind.
        self.version = AlbumKind.STUDIO_ALBUM
        self.is_version = False
        plain = without_capitals(self.text.replace("\N{ACUTE ACCENT}", "'"))
        plain = PART_NUMBERS.sub(_in_digits, PART.sub(r"part\1 ", plain))
        plain = GUESTS.sub(_what_makes_another_song, _with_versions_in_brackets(plain))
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
        self._same = " ".join(full.split())
        self._contractions = CONTRACTIONS.findall(full)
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
        if self._small == other._small or self._same == other._same != "":
            return Likeness.SAME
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
        "Song (Blue)" and "Song (Red)", "Hell" and "He'll", or "Só" and "Sò". "So" can be either
        of the last two."""
        if (self.likeness(other) or 0) < Likeness.LOOSE:
            return True
        if len(self._contractions) != len(other._contractions):
            return True
        return self._has_accents and other._has_accents and not self._full & other._full


def _in_digits(part: re.Match) -> str:
    return re.sub(r"\w+", lambda word: DIGITS.get(word[0], word[0]), part[0])


def _with_versions_in_brackets(text: str) -> str:
    """ "Song - Live" as "Song (Live)". Other text after a dash stays as it is."""
    changed, end = "", 0
    for brackets in [*BRACKETED.finditer(text), None]:
        outside = text[end : brackets.start() if brackets else None]
        for dash in DASH.finditer(outside):
            if _is_version(outside[dash.end() :]):
                outside = f"{outside[: dash.start()]} ({outside[dash.end() :]}) "
                break
        changed += outside + (brackets[0] if brackets else "")
        end = brackets.end() if brackets else end
    return changed


def _is_version(text: str) -> bool:
    """Whether this is nothing but what version of a song it is."""
    text = without_accents(GUESTS.sub(_what_makes_another_song, text))
    if _what_makes_another_song(text).strip():
        return False
    return all(
        LIVE_SOMEWHERE.fullmatch(_words(part))
        or all(WHOLE_VERSION.fullmatch(_words(piece)) for piece in PIECES.split(part))
        for part in DASH.split(text)
    )


def _what_makes_another_song(text: str | re.Match) -> str:
    """The pieces of a bracketed part, or of the names of guests, that always count."""
    pieces = PIECES.split(text if isinstance(text, str) else text[1])
    kept = [piece for piece in pieces if ANOTHER_SONG.match(without_accents(_words(piece)))]
    return "".join(f" {piece} " for piece in kept) or " "


def _forms(text: str) -> set[str]:
    """The text without punctuation. A sign can stand between two words or inside one, and people
    differ on that ("Good-bye", "Goodbye", "Good bye"), so there are several ways to do it."""
    if not _words(text):
        return set()  # Only signs. Otherwise it would be like every other such title.
    forms = set()
    # "&" is a sign that people leave out, or a way to write "and".
    for way in {text, text.replace("&", " and ")}:
        way = BETWEEN_DIGITS.sub(" ", way)  # "6.6" is never "66".
        usual = "".join("" if c in INSIDE_WORDS else c for c in way)
        joined = "".join("" if _is_sign(c) else c for c in way)
        forms |= {_words(usual), _words(way), _words(joined)}
    return forms


def _words(text: str) -> str:
    return " ".join("".join(" " if _is_sign(c) else c for c in text).split())


def _is_sign(character: str) -> bool:
    # Not every symbol: "1+1" isn't "11", and "★" can be a whole title.
    return character in "`~^|" or unicodedata.category(character)[0] == "P"


def _is_letter(character: str) -> bool:
    """Of a script with capitals. Only those reliably put spaces between words."""
    return character.lower() != character.upper()
