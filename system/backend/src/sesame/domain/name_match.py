"""Matching of a spoken name and surname to the enrolled names.

At the first step of a verification the user says their name and surname, and the recognizer
writes it down. The text is rarely identical to the name typed at enrollment: case, accents,
punctuation and one or two letters may differ (`"Dangelo"` for `"D'Angelo"`, `"Nicolo"` for
`"Niccolò"`). The spoken name is therefore matched to the closest enrolled name, within a
tolerance set by the caller.

The tolerance is a normalized distance in [0, 1], not a number of edits: the Levenshtein distance
divided by the length of the longer name. A fixed number of edits would be too lenient on short
names (`"ada"` and `"eva"` differ by two edits out of three letters) and too strict on long ones.

The words of the spoken name are also compared in reverse order, and the smaller of the two
distances counts. Italian speakers often say the surname first (`"Rossi Mario"`), and swapping
whole words costs so many single-letter edits that the name would never be within the
tolerance. Only the reversed order is tried, which covers the usual name and surname pair.

Names are normalized here rather than with `normalization.normalize_answer`: a name has no
language of its own, and the language rules of answers (dropping articles, reading number words
as digits) must not change a name.
"""

import math
import unicodedata
from collections.abc import Sequence
from typing import Final

# An apostrophe joins the parts of a name (`"D'Angelo"`, `"O'Brien"`), and recognizers often
# leave it out, so it is removed rather than turned into a space.
_APOSTROPHES: Final[frozenset[str]] = frozenset({"'", "’", "‘", "`"})


class NameMatchError(ValueError):
    """Raised when a name is matched with a tolerance outside [0, 1]."""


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


def _levenshtein(first: str, second: str) -> int:
    """Count the single-character insertions, deletions and substitutions between two strings.

    Dynamic programming over two rows of the edit matrix, as in Wagner and Fischer, 1974.

    Args:
        first: One string.
        second: The other string.

    Returns:
        The Levenshtein distance, from 0 to the length of the longer string.
    """
    if len(first) < len(second):
        first, second = second, first
    previous = list(range(len(second) + 1))
    for row, first_char in enumerate(first, start=1):
        current = [row]
        for column, second_char in enumerate(second, start=1):
            substitution = previous[column - 1] + (first_char != second_char)
            current.append(min(previous[column] + 1, current[column - 1] + 1, substitution))
        previous = current
    return previous[-1]


def _distance(first: str, second: str) -> float:
    """Return the normalized distance between two non-empty normalized names.

    Args:
        first: One normalized name, not empty.
        second: The other normalized name, not empty.

    Returns:
        The Levenshtein distance divided by the length of the longer name, in [0, 1].
    """
    return _levenshtein(first, second) / max(len(first), len(second))


def match_name(spoken: str, enrolled: Sequence[str], max_distance: float) -> str | None:
    """Find the enrolled name closest to a spoken name, within a tolerance.

    Both the spoken and the enrolled names are normalized with `normalize_name` before they are
    compared. The distance to an enrolled name is the smaller of its distance to the spoken name
    and its distance to the spoken words in reverse order, so `"Rossi Mario"` matches
    `"Mario Rossi"`. An enrolled name that normalizes to nothing never matches.

    Args:
        spoken: Name and surname as written by the recognizer.
        enrolled: Enrolled names, as typed at enrollment.
        max_distance: Largest normalized distance accepted, in [0, 1]: 0 accepts only names
            equal after normalization, 1 accepts any name.

    Returns:
        The enrolled name, as given in `enrolled`, whose normalized distance to the spoken name,
        in either word order, is the smallest and at most `max_distance`. `None` if no name is
        close enough, if the spoken name normalizes to nothing, or if two enrolled names are
        equally close, since guessing between them could let a user claim someone else's identity.

    Raises:
        NameMatchError: If `max_distance` is not a number in [0, 1].
    """
    # Every comparison with NaN is false, so NaN is rejected here too.
    if not 0 <= max_distance <= 1:
        raise NameMatchError(f"max_distance must be in [0, 1], got {max_distance}.")
    target = normalize_name(spoken)
    if not target:
        return None
    reversed_target = " ".join(reversed(target.split()))
    best: str | None = None
    best_distance = math.inf
    tied = False
    for name in enrolled:
        candidate = normalize_name(name)
        if not candidate:
            continue
        distance = min(_distance(target, candidate), _distance(reversed_target, candidate))
        if distance > max_distance:
            continue
        if distance < best_distance:
            best, best_distance, tied = name, distance, False
        elif distance == best_distance:
            tied = True
    return None if tied else best
