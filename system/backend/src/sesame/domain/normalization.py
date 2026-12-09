"""Text normalization of spoken answers and digit sequences.

A hash matches only identical text, so answers are normalized the same way at enrollment and at
verification before they are hashed: small differences in what the recognizer writes (case,
accents, punctuation, articles, "seven" or "7") must not reject a genuine user. Digit sequences
are normalized the same way and then written as one run of digits.

Only English is supported for now.
"""

import unicodedata
from typing import Final

from sesame.domain.models import Language

_FILLER_WORDS: Final[frozenset[str]] = frozenset({"um", "uh", "the", "a"})

# Apostrophes are removed without a space so that "dog's" becomes "dogs", not "dog s".
_APOSTROPHES: Final[frozenset[str]] = frozenset({"'", "’", "‘", "`"})

_UNITS: Final[dict[str, int]] = {
    "one": 1,
    "two": 2,
    "three": 3,
    "four": 4,
    "five": 5,
    "six": 6,
    "seven": 7,
    "eight": 8,
    "nine": 9,
}

_TEENS: Final[dict[str, int]] = {
    "ten": 10,
    "eleven": 11,
    "twelve": 12,
    "thirteen": 13,
    "fourteen": 14,
    "fifteen": 15,
    "sixteen": 16,
    "seventeen": 17,
    "eighteen": 18,
    "nineteen": 19,
}

_TENS: Final[dict[str, int]] = {
    "twenty": 20,
    "thirty": 30,
    "forty": 40,
    "fifty": 50,
    "sixty": 60,
    "seventy": 70,
    "eighty": 80,
    "ninety": 90,
}

_ZERO: Final = "zero"
_HUNDRED: Final = "hundred"
_HUNDRED_VALUE: Final = 100

# "Oh" is read as zero only in digit sequences: in a free answer it is far more often the word.
# The recognizer sometimes writes a spoken zero as the letter "O", so a lone "o" counts too.
_SPOKEN_ZEROS: Final[frozenset[str]] = frozenset({"oh", "o"})

# British English reads "one hundred and five": the "and" joins the parts of one number.
_HUNDRED_JOINER: Final = "and"


def _require_english(language: Language) -> None:
    """Reject the languages whose normalization is not written yet.

    Args:
        language: Language of the text.

    Raises:
        NotImplementedError: If `language` is not English.
    """
    # TODO(#31): add the Italian rules.
    if language != "en":
        raise NotImplementedError(f"text normalization is not implemented for {language!r}")


def _strip_accents(text: str) -> str:
    """Remove accents and other combining marks, keeping the base letters.

    Args:
        text: Any text.

    Returns:
        The text with every combining mark removed, e.g. `"café"` becomes `"cafe"`.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _strip_punctuation(text: str) -> str:
    """Replace punctuation and symbols with spaces, and drop apostrophes.

    Hyphens become spaces, so `"ninety-nine"` is read as two number words.

    Args:
        text: Text without accents.

    Returns:
        The text made only of letters, digits and spaces.
    """
    kept: list[str] = []
    for char in text:
        if char in _APOSTROPHES:
            continue
        kept.append(char if char.isalnum() or char.isspace() else " ")
    return "".join(kept)


def _words(text: str, language: Language) -> list[str]:
    """Split text into normalized words, before number words are converted.

    Lower case, no accents, no punctuation, no filler words; splitting on whitespace also
    collapses repeated spaces.

    Args:
        text: Raw text, as written by the recognizer or typed at enrollment.
        language: Language of the text.

    Returns:
        The remaining words, in order.

    Raises:
        NotImplementedError: If `language` is not English.
    """
    _require_english(language)
    cleaned = _strip_punctuation(_strip_accents(text.casefold()))
    return [word for word in cleaned.split() if word not in _FILLER_WORDS]


def _below_hundred(words: list[str], start: int) -> tuple[int, int] | None:
    """Read a number from one to ninety-nine starting at a position.

    Args:
        words: Normalized words.
        start: Position of the first word to read.

    Returns:
        The value read and the position after its last word, or `None` if no number from one to
        ninety-nine starts at `start`.
    """
    if start >= len(words):
        return None
    word = words[start]
    if word in _UNITS:
        return _UNITS[word], start + 1
    if word in _TEENS:
        return _TEENS[word], start + 1
    if word in _TENS:
        following = start + 1
        if following < len(words) and words[following] in _UNITS:
            return _TENS[word] + _UNITS[words[following]], following + 1
        return _TENS[word], following
    return None


def _number(words: list[str], start: int) -> tuple[int, int] | None:
    """Read the longest number word group starting at a position.

    Groups cover `zero` to `ninety-nine` and hundreds such as `"hundred"` (100), `"two hundred"`
    (200), `"three hundred twelve"` (312) and `"one hundred and five"` (105). Two units in a row
    are two numbers, as when digits are read out one by one.

    Args:
        words: Normalized words.
        start: Position of the first word to read.

    Returns:
        The value read and the position after its last word, or `None` if no number word is at
        `start`.
    """
    if words[start] == _ZERO:
        return 0, start + 1
    following = start + 1
    if words[start] == _HUNDRED:
        hundreds, after_hundred = 1, following
    elif words[start] in _UNITS and following < len(words) and words[following] == _HUNDRED:
        hundreds, after_hundred = _UNITS[words[start]], following + 1
    else:
        return _below_hundred(words, start)
    rest = _below_hundred(words, after_hundred)
    if rest is None and after_hundred < len(words) and words[after_hundred] == _HUNDRED_JOINER:
        # Skip the "and" only when a number follows, so "a hundred and fifty" is one number but
        # "hundred and more" keeps its words.
        rest = _below_hundred(words, after_hundred + 1)
    if rest is None:
        return hundreds * _HUNDRED_VALUE, after_hundred
    remainder, after_rest = rest
    return hundreds * _HUNDRED_VALUE + remainder, after_rest


def _numbers_to_digits(words: list[str]) -> list[str]:
    """Replace every number word group with its value written in digits.

    Args:
        words: Normalized words.

    Returns:
        The words with number word groups replaced, e.g. `["twenty", "one", "dogs"]` becomes
        `["21", "dogs"]`.
    """
    converted: list[str] = []
    position = 0
    while position < len(words):
        found = _number(words, position)
        if found is None:
            converted.append(words[position])
            position += 1
        else:
            value, position = found
            converted.append(str(value))
    return converted


def normalize_answer(text: str, language: Language) -> str:
    """Normalize a spoken answer so that equal answers give equal text.

    Lower case, accents, punctuation and filler words (`um`, `uh`, `the`, `a`) removed, spaces
    collapsed, number words turned into digits.

    Args:
        text: Answer as written by the recognizer or typed at enrollment.
        language: Language of the answer.

    Returns:
        The normalized answer, e.g. `"My dog's name is Rex!"` becomes `"my dogs name is rex"` and
        `"Seven."` becomes `"7"`. Empty if nothing is left.

    Raises:
        NotImplementedError: If `language` is not English.
    """
    return " ".join(_numbers_to_digits(_words(text, language)))


def normalize_digits(text: str, language: Language) -> str:
    """Normalize a spoken digit sequence into a run of digits.

    The rules of `normalize_answer` apply, and `oh` or a lone `o` is also read as zero.
    Consecutive numbers are joined without spaces; any other word is kept, so the result does not
    match the challenge.

    Args:
        text: Digit sequence as written by the recognizer.
        language: Language of the sequence.

    Returns:
        The normalized sequence, e.g. `"four two oh nine"` becomes `"4209"`. Empty if nothing is
        left.

    Raises:
        NotImplementedError: If `language` is not English.
    """
    words = [_ZERO if word in _SPOKEN_ZEROS else word for word in _words(text, language)]
    groups: list[str] = []
    previous_is_number = False
    for word in _numbers_to_digits(words):
        is_number = word.isdecimal()
        if is_number and previous_is_number:
            groups[-1] += word
        else:
            groups.append(word)
        previous_is_number = is_number
    return " ".join(groups)
