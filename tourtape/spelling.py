"""How text is compared when capitals and accents don't matter."""

import re
import unicodedata

# Letters that Unicode doesn't take apart into a letter and an accent.
LETTERS = str.maketrans(
    {"ø": "o", "ł": "l", "đ": "d", "ð": "d", "þ": "th", "æ": "ae", "œ": "oe", "ħ": "h"}
    | {"\N{LATIN SMALL LETTER DOTLESS I}": "i"}
)
# Cyrillic letters, and how each one sounds in Latin ones. "-" is no sound.
CYRILLIC = "абвгґдеєжзиійклмнопрстуфхцчшщъыьэюя"
SOUNDS = "a b v g g d e ye zh z i i y k l m n o p r s t u f kh ts ch sh shch - y - e yu ya"
IN_LATIN = str.maketrans(dict(zip(CYRILLIC, SOUNDS.replace("-", "").split(" "), strict=True)))
# The accents of Latin, Greek and Cyrillic. In other scripts, such as Japanese or Thai, a mark can
# make another word. So can the one of й, which is a letter of its own.
ACCENTS = re.compile("[\u0300-\u0305\u0307-\u036f]|(?<!и)\u0306")


def without_capitals(text: str) -> str:
    """Also makes one of characters that only look different, such as full-width ones."""
    # Twice, because some signs turn into capitals.
    return unicodedata.normalize("NFKC", unicodedata.normalize("NFKC", text).casefold())


def without_accents(text: str) -> str:
    """For text without capitals. "ø" becomes "o" as well, and "æ" becomes "ae"."""
    letters = ACCENTS.sub("", unicodedata.normalize("NFD", text))
    return unicodedata.normalize("NFC", letters).translate(LETTERS)


def simple(text: str) -> str:
    """For searching, so that "bjork" finds Björk."""
    return " ".join(without_accents(without_capitals(text)).split())


def by_sound(text: str) -> str:
    """Cyrillic in Latin letters, and without punctuation. It is far too rough for a match."""
    latin = simple(text).translate(IN_LATIN)
    return " ".join("".join(c if c.isalnum() else " " for c in latin).split())
