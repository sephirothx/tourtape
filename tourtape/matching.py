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
from tourtape.solos import is_solo, replace_included
from tourtape.spelling import without_accents, without_capitals
from tourtape.tours import SongId


@dataclass(frozen=True)
class Match:
    track: Track
    by_original_artist: bool  # And not by the artist who played the song.
    # Of one that the user chose (see song_choices.py), if not the artist who played the song.
    recorded_by: str | None = None


def match(
    songs: Iterable[SongId],
    own_tracks: list[Track],
    original_of: Callable[[SongId], str | None],
    tracks_of: Callable[[str], list[Track]],
    *,
    use_originals: bool,
    latest: bool,
) -> dict[SongId, Match | None]:
    """The match of each song, or None for a missing song.

    `own_tracks` are those of the artist who played the songs. `original_of` says which library
    artist recorded a song originally, if that is known, and `tracks_of` gets their tracks. Both
    are asked only for songs without an own match, and only with `use_originals`. With `latest`,
    the latest release wins, not the earliest.
    """
    own = _titled(own_tracks)
    originals: dict[str, list[tuple[Title, Track]]] = {}
    matches: dict[SongId, Match | None] = {}
    for song in songs:
        title = Title(song.title)
        tracks = own
        if song.is_solo:  # Matched only exactly (see solos.py).
            tracks = [(title, track) for track in own_tracks if track.title == song.title]
        track, by_original_artist = _best(title, tracks, latest=latest), False
        if not track and use_originals and (original := original_of(song)):
            if original not in originals:
                originals[original] = _titled(tracks_of(original))
            track, by_original_artist = _best(title, originals[original], latest=latest), True
        matches[song] = Match(track, by_original_artist) if track else None
    return matches


def _titled(tracks: list[Track]) -> list[tuple[Title, Track]]:
    """Without solos and jams: "Song (Drum Solo)" isn't "Song", but "Song (incl. Drum Solo)" is."""
    return [(Title(track.title), track) for track in tracks if not is_solo(track.title, cover=True)]


def earliest(songs: Iterable[str], tracks: list[Track]) -> dict[str, Track | None]:
    """For each title of a song, the track on the best album: the kind and the date of the album
    decide before the spelling. Which tracks count as the song at all is the same as in `match`.
    A title that leaves out a bracketed part counts only if there is no other."""
    titled = _titled(tracks)
    return {song: _best(Title(song), titled, album_first=True) for song in songs}


def earliest_solo(title: str, tracks: list[Track]) -> Track | None:
    """The track on the best album among those with exactly this title (see solos.py)."""
    wanted = Title(title)
    exact = [(wanted, track) for track in tracks if track.title == title]
    return _best(wanted, exact, album_first=True)


def is_about(song: str, title: str) -> bool:
    """Whether a track with this title can be the song."""
    return Title(song).likeness(Title(title)) is not None


def version_of(title: str, about: str) -> AlbumKind:
    """The kind of album that a recording belongs on, by its title and what else is known about
    it, such as "live, 2011-07-04: Sample Festival"."""
    return Title(f"{title} ({about})" if about else title).version


def _best(
    wanted: Title,
    tracks: list[tuple[Title, Track]],
    *,
    album_first: bool = False,
    latest: bool = False,
) -> Track | None:
    """The best album among the tracks with the closest title. With `album_first`, less close
    titles count next to a clear one, unless they can be another song. With `latest`, only the
    order of the dates turns around: an album without one still comes last."""
    found: dict[Likeness, list[tuple[Title, Track]]] = {}
    for title, track in tracks:
        if likeness := wanted.likeness(title):
            found.setdefault(likeness, []).append((title, track))
    if not found:
        return None
    candidates = found.pop(Likeness.EXACT, []) + found.pop(Likeness.SAME, [])
    if not candidates:
        closest = found[max(found)]
        candidates = _without_clash(wanted, closest) or closest
        if _clash(candidates):
            return None
    elif album_first:
        loose = _without_clash(wanted, found.get(Likeness.LOOSE, []))
        candidates += [] if _clash(loose) else loose

    dates = sorted({track.released or "" for _, track in candidates}, reverse=latest)

    def preference(candidate: tuple[Title, Track]) -> tuple:
        title, track = candidate
        return (
            max(track.album_kind, title.version),
            not album_first and not wanted.has_accents_of(title),
            track.released is None,
            dates.index(track.released or ""),
            -(wanted.likeness(title) or 0),
            title.is_version,
            track.id,  # So that the choice is the same each time.
        )

    return min(candidates, key=preference)[1]


def _without_clash(
    wanted: Title, candidates: list[tuple[Title, Track]]
) -> list[tuple[Title, Track]]:
    return [candidate for candidate in candidates if not candidate[0].clashes_with(wanted)]


def _clash(candidates: list[tuple[Title, Track]]) -> bool:
    """Whether they can be different songs, although they all resemble the same title."""
    titles = list({title.text: title for title, _ in candidates}.values())
    return any(one.clashes_with(other) for one, other in combinations(titles, 2))


class Likeness(IntEnum):
    """How much two titles are alike, if they can be the same song at all."""

    BRACKETS = 1  # The same if a bracketed part is left out, which only one of them has.
    LOOSE = 2  # The same but for accents, punctuation, guests and what version it is.
    # The same but for capitals, apostrophes, "(Remastered)", "&" for "and" and how the number of
    # a part is written. The kind of album decides between these and an exact title.
    SAME = 3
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

REMASTER = re.compile(r"(?:(?:\d+|digital|digitally) )*remaster(?:ed)?(?: version)?(?: \d+)?")
# What follows a dash has to be a version as a whole, as in "Song - 2011 Remaster", because a
# subtitle can follow a dash too: "Song - My Version of You", "Song - Live and Learn".
AFTER_DASH = re.compile(
    rf"{REMASTER.pattern}|live(?: \d+)?"
    r"|(?:(?:\d+|original|album|single|radio|studio|extended|full length|short|long|early|new"
    r"|alternate|alternative|live|acoustic|demo|instrumental|mono|stereo|digital) )+"
    r"(?:version|edit|mix)(?: \d+)?"
)

PIECES = re.compile(r"[,;:/]|\s[-\u2010-\u2015]\s")
BRACKETED = re.compile(r"[(\[{【]((?:[^()\[\]{}【】]|[(\[{【][^()\[\]{}【】]*[)\]}】])*)[)\]}】]")
GUESTS = re.compile(r"(?<=\S)\s+(?:feat\.|featuring\s)([^()\[\]{}【】]*)")
DASH = re.compile(r"\s+[-\u2010-\u2015]\s+")
PART = re.compile(r"\bpt(s?)(?:\b\.?|(?=\d))")
BETWEEN_DIGITS = re.compile("(?<=[0-9])[-.,:'/&\u2010-\u2015]+(?=[0-9])")
APOSTROPHES = "'’‘ʼʻ"  # noqa: RUF001
INSIDE_WORDS = f"{APOSTROPHES}."
# Not those in "6'6", which isn't "66".
LEFT_OUT = re.compile(rf"(?<![0-9])[{APOSTROPHES}]|[{APOSTROPHES}](?![0-9])")
# The numbers of parts, which people write as "Part 2", "Part II" or "Part Two".
ROMAN = "i ii iii iv v vi vii viii ix x xi xii xiii xiv xv xvi xvii xviii xix xx"
IN_WORDS = "one two three four five six seven eight nine ten eleven twelve"
DIGITS = {word: str(n) for words in (ROMAN, IN_WORDS) for n, word in enumerate(words.split(), 1)}
PART_NUMBER = rf"(?:\d+|{'|'.join(DIGITS)})(?![{INSIDE_WORDS}]?\w)"
PART_NUMBERS = re.compile(rf"\bparts?(?:\W+(?:and\W+)?{PART_NUMBER})+")
# These are other words without their apostrophe, such as "hell" and "were".
CONTRACTIONS = re.compile(
    rf"\b(?:(?:he|she|we|i)[{APOSTROPHES}](?:ll|d)|(?:we|who)[{APOSTROPHES}]re"
    rf"|(?:can|won)[{APOSTROPHES}]t)\b"
)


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
        plain = _with_versions_in_brackets(plain)
        self._contractions = len(CONTRACTIONS.findall(plain))
        self._same = _without_small_differences(plain) or self._small
        plain = replace_included(plain, _what_counts_next_to_a_solo)
        plain = GUESTS.sub(_what_makes_another_song, plain)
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
            return Likeness.SAME
        if self._same == other._same and self._contractions == other._contractions:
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
        if self._contractions != other._contractions:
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
            pieces = PIECES.split(outside[dash.end() :])
            if all(AFTER_DASH.fullmatch(_words(piece)) for piece in pieces):
                outside = f"{outside[: dash.start()]} ({outside[dash.end() :]}) "
                break
        changed += outside + (brackets[0] if brackets else "")
        end = brackets.end() if brackets else end
    return changed


def _without_small_differences(text: str) -> str:
    """The text without what never makes it another title. '' if only signs are left."""
    text = BRACKETED.sub(lambda part: " " if REMASTER.fullmatch(_words(part[1])) else part[0], text)
    if not _words(text):
        return ""
    text = " ".join(LEFT_OUT.sub("", text.replace("&", " and ")).split())
    return re.sub(r"(?<=[(\[{【]) ", "", text)


def _what_makes_another_song(text: str | re.Match) -> str:
    """The pieces of a bracketed part, or of the names of guests, that always count."""
    pieces = PIECES.split(text if isinstance(text, str) else text[1])
    kept = [piece for piece in pieces if ANOTHER_SONG.match(without_accents(_words(piece)))]
    return "".join(f" {piece} " for piece in kept) or " "


def _what_counts_next_to_a_solo(text: str) -> str:
    """Of "incl. Drum Solo, Live, Part 2", the last two pieces, in brackets."""
    kept = []
    for piece in PIECES.split(text):
        words = without_accents(_words(piece))
        if ANOTHER_SONG.match(words) or LIVE.search(words) or UNUSUAL.search(words):
            kept.append(piece)
    return f" ({', '.join(kept)}) " if kept else " "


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
