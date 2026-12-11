"""Normalization of a spoken or typed name and surname.

At the first step of a verification the user says their name and surname, and the recognizer
writes it down. The text is rarely identical to the name typed at enrollment: case, accents and
punctuation may differ (`"Dangelo"` for `"D'Angelo"`, `"Niccolo"` for `"Niccolò"`). Both are
normalized here, and then reduced to a phonetic form by `normalization.phonetic_name`, before
the keyed hash used to find the profile is computed: the lookup stays exact, and no enrolled
name is ever decrypted to be compared.

Names are normalized here rather than with `normalization.normalize_answer`: a name has no
language of its own, and the language rules of answers (dropping articles, reading number words
as digits) must not change a name.
"""

import unicodedata
from typing import Final

# An apostrophe joins the parts of a name (`"D'Angelo"`, `"O'Brien"`), and recognizers often
# leave it out, so it is removed rather than turned into a space.
_APOSTROPHES: Final[frozenset[str]] = frozenset({"'", "’", "‘", "`"})


# TODO(#184): remove once the API error map no longer refers to it; nothing raises it.
class NameMatchError(ValueError):
    """Raised by the former tolerant name matching, kept only for the API error map."""


def _strip_accents(text: str) -> str:
    """Remove accents and other combining marks, keeping the base letters.

    Args:
        text: Any text.

    Returns:
        The text with every combining mark removed, e.g. `"Niccolò"` becomes `"Niccolo"`.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def normalize_name(text: str) -> str:
    """Normalize a name so that the same name written differently gives the same text.

    Lower case, accents removed, apostrophes removed, any other punctuation (such as the hyphen
    of `"Jean-Luc"`) turned into a space, and spaces collapsed.

    Args:
        text: Name and surname, as typed at enrollment or written by the recognizer.

    Returns:
        The normalized name, e.g. `"  D'Angelo,  Niccolò "` becomes `"dangelo niccolo"`. Empty
        if nothing is left.
    """
    kept: list[str] = []
    for char in _strip_accents(text).casefold():
        if char in _APOSTROPHES:
            continue
        kept.append(char if char.isalnum() else " ")
    return " ".join("".join(kept).split())
