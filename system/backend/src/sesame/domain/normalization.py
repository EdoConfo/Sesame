"""Text normalization of spoken answers and digit sequences.

A hash matches only identical text, so answers are normalized the same way at enrollment and at
verification before they are hashed: small differences in what the recognizer writes (case,
accents, punctuation, articles, "seven" or "7") must not reject a genuine user. Digit sequences
are normalized the same way and then written as one run of digits.

English and Italian are supported. The steps are the same for both; only the words differ, and
each language keeps them in its own read-only `_Vocabulary`.

A number word is always read as a number, even where it means something else: the Italian
`"chi sei"` ("who are you") becomes `"chi 6"`, as the English `"one"` becomes `"1"`. This is
intended: enrollment and verification apply the same rule, so equal answers still give equal
text, while guessing which meaning was spoken would make the result depend on context.

Names are normalized elsewhere (`name_match.normalize_name`), but their phonetic form is built
here: `phonetic_name` reduces a normalized name to how it sounds, so that the keyed hash used to
find a profile is the same when the recognizer writes `"rosi"` for `"rossi"` or `"kiara"` for
`"chiara"`.
"""

import unicodedata
from collections.abc import Mapping
from dataclasses import dataclass
from itertools import groupby
from types import MappingProxyType
from typing import Final

from sesame.domain.models import Language


@dataclass(frozen=True, slots=True)
class _Vocabulary:
    """The words that normalization of one language needs.

    Attributes:
        filler_words: Words dropped from every answer, such as hesitations and articles.
        units: Number words from one to nine, by value.
        teens: Number words from ten to nineteen, by value.
        tens: Number words for twenty, thirty and so on up to ninety, by value.
        zero: The number word for zero.
        hundred: The number word for one hundred.
        hundred_joiner: Word that may join a hundred to the rest of the same number.
        spoken_zeros: Words read as zero only in digit sequences.
        apostrophe_splits: True when an apostrophe separates two words, as in elisions;
            False when it is part of one word and is simply removed.
        joined_tens: True when tens and units are written as one word, as in `ventuno`.
        joined_hundreds: True when a hundred and the rest of its number are written as one
            word, as in `trecentoquarantadue`.
    """

    filler_words: frozenset[str]
    units: Mapping[str, int]
    teens: Mapping[str, int]
    tens: Mapping[str, int]
    zero: str
    hundred: str
    hundred_joiner: str
    spoken_zeros: frozenset[str]
    apostrophe_splits: bool
    joined_tens: bool
    joined_hundreds: bool


_APOSTROPHES: Final[frozenset[str]] = frozenset({"'", "’", "‘", "`"})

_HUNDRED_VALUE: Final = 100

_ENGLISH: Final = _Vocabulary(
    filler_words=frozenset({"um", "uh", "the", "a"}),
    units=MappingProxyType(
        {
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
    ),
    teens=MappingProxyType(
        {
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
    ),
    tens=MappingProxyType(
        {
            "twenty": 20,
            "thirty": 30,
            "forty": 40,
            "fifty": 50,
            "sixty": 60,
            "seventy": 70,
            "eighty": 80,
            "ninety": 90,
        }
    ),
    zero="zero",
    hundred="hundred",
    # British English reads "one hundred and five": the "and" joins the parts of one number.
    hundred_joiner="and",
    # "Oh" is read as zero only in digit sequences: in a free answer it is far more often the
    # word. The recognizer sometimes writes a spoken zero as the letter "O", so a lone "o" counts
    # too.
    spoken_zeros=frozenset({"oh", "o"}),
    # Apostrophes are removed without a space so that "dog's" becomes "dogs", not "dog s".
    apostrophe_splits=False,
    # English writes "twenty-one" or "twenty one", never one word.
    joined_tens=False,
    # English writes "two hundred", never one word.
    joined_hundreds=False,
)

_ITALIAN: Final = _Vocabulary(
    # "L" is the elided form of "lo" and "la", left alone once the apostrophe of "l'anno"
    # splits the words.
    filler_words=frozenset({"ehm", "allora", "il", "lo", "la", "l", "i", "gli", "le", "un", "una"}),
    units=MappingProxyType(
        {
            "uno": 1,
            "due": 2,
            "tre": 3,
            "quattro": 4,
            "cinque": 5,
            "sei": 6,
            "sette": 7,
            "otto": 8,
            "nove": 9,
        }
    ),
    teens=MappingProxyType(
        {
            "dieci": 10,
            "undici": 11,
            "dodici": 12,
            "tredici": 13,
            "quattordici": 14,
            "quindici": 15,
            "sedici": 16,
            "diciassette": 17,
            "diciotto": 18,
            "diciannove": 19,
        }
    ),
    tens=MappingProxyType(
        {
            "venti": 20,
            "trenta": 30,
            "quaranta": 40,
            "cinquanta": 50,
            "sessanta": 60,
            "settanta": 70,
            "ottanta": 80,
            "novanta": 90,
        }
    ),
    zero="zero",
    hundred="cento",
    # "Cento e cinque" is said as well as "centocinque".
    hundred_joiner="e",
    # Italian has no other word for a spoken zero, and "o" means "or".
    spoken_zeros=frozenset(),
    # An apostrophe marks an elision between two words: "l'anno" is "l" and "anno".
    apostrophe_splits=True,
    joined_tens=True,
    joined_hundreds=True,
)

_VOCABULARIES: Final[dict[Language, _Vocabulary]] = {"en": _ENGLISH, "it": _ITALIAN}


def _strip_accents(text: str) -> str:
    """Remove accents and other combining marks, keeping the base letters.

    Args:
        text: Any text.

    Returns:
        The text with every combining mark removed, e.g. `"café"` becomes `"cafe"`.
    """
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def _strip_punctuation(text: str, vocabulary: _Vocabulary) -> str:
    """Replace punctuation and symbols with spaces, and handle apostrophes.

    Hyphens become spaces, so `"ninety-nine"` is read as two number words.

    Args:
        text: Text without accents.
        vocabulary: Words and rules of the language of the text.

    Returns:
        The text made only of letters, digits and spaces.
    """
    kept: list[str] = []
    for char in text:
        if char in _APOSTROPHES:
            if vocabulary.apostrophe_splits:
                kept.append(" ")
            continue
        kept.append(char if char.isalnum() or char.isspace() else " ")
    return "".join(kept)


def _split_joined_tens(word: str, vocabulary: _Vocabulary) -> list[str]:
    """Split a tens word joined to a unit into its two number words.

    Italian writes `ventidue` as one word and drops the final vowel of the tens before a unit
    that starts with a vowel, as in `ventuno` and `trentotto`. Both forms are accepted for every
    unit, so a recognizer writing `ventiuno` is still understood.

    Args:
        word: A normalized word.
        vocabulary: Words and rules of the language of the word.

    Returns:
        The tens and unit words, e.g. `["venti", "otto"]` for `"ventotto"`, or `[word]` when it
        is not a joined number.
    """
    if not vocabulary.joined_tens:
        return [word]
    for tens in vocabulary.tens:
        for stem in (tens, tens[:-1]):
            unit = word.removeprefix(stem)
            if unit != word and unit in vocabulary.units:
                return [tens, unit]
    return [word]


def _split_below_hundred(word: str, vocabulary: _Vocabulary) -> list[str] | None:
    """Split a word that is a whole number from one to ninety-nine into its number words.

    Args:
        word: A normalized word.
        vocabulary: Words and rules of the language of the word.

    Returns:
        The number words, e.g. `["dieci"]` for `"dieci"` or `["venti", "otto"]` for
        `"ventotto"`, or `None` when the word is not such a number.
    """
    if word in vocabulary.units or word in vocabulary.teens or word in vocabulary.tens:
        return [word]
    parts = _split_joined_tens(word, vocabulary)
    return parts if len(parts) > 1 else None


def _split_joined_hundreds(word: str, vocabulary: _Vocabulary) -> list[str] | None:
    """Split a hundred joined to the rest of its number into separate number words.

    Italian writes `duecento`, `centoventi` and `trecentoquarantadue` as one word, while the
    recognizer often writes the same numbers in digits; splitting the word lets both give the
    same text. The final vowel of `cento` drops before `otto` and `ottanta`, as in `centotto`,
    and often before `uno`, as in `centuno`; both forms are accepted before any number, so a
    recognizer writing `centootto` is still understood. The word must be a whole number, so
    `centomila` and `centrale` are not split.

    Args:
        word: A normalized word.
        vocabulary: Words and rules of the language of the word.

    Returns:
        The number words, e.g. `["tre", "cento", "quaranta", "due"]` for
        `"trecentoquarantadue"`, or `None` when the word is not a joined hundred.
    """
    if not vocabulary.joined_hundreds:
        return None
    hundred = vocabulary.hundred
    for multiplier in ("", *vocabulary.units):
        if not word.startswith(multiplier):
            continue
        tail = word.removeprefix(multiplier)
        leading = [multiplier] if multiplier else []
        if tail == hundred:
            return [*leading, hundred]
        for stem in (hundred, hundred[:-1]):
            if not tail.startswith(stem) or tail == stem:
                continue
            rest = _split_below_hundred(tail.removeprefix(stem), vocabulary)
            if rest is not None:
                return [*leading, hundred, *rest]
    return None


def _split_joined_number(word: str, vocabulary: _Vocabulary) -> list[str]:
    """Split a number written as one word into its separate number words.

    Args:
        word: A normalized word.
        vocabulary: Words and rules of the language of the word.

    Returns:
        The number words, e.g. `["cento", "venti"]` for `"centoventi"` or `["venti", "otto"]`
        for `"ventotto"`, or `[word]` when it is not a joined number.
    """
    hundreds = _split_joined_hundreds(word, vocabulary)
    if hundreds is not None:
        return hundreds
    return _split_joined_tens(word, vocabulary)


def _words(text: str, vocabulary: _Vocabulary) -> list[str]:
    """Split text into normalized words, before number words are converted.

    Lower case, no accents, no punctuation, no filler words, joined hundreds and tens split;
    splitting on whitespace also collapses repeated spaces.

    Args:
        text: Raw text, as written by the recognizer or typed at enrollment.
        vocabulary: Words and rules of the language of the text.

    Returns:
        The remaining words, in order.
    """
    cleaned = _strip_punctuation(_strip_accents(text.casefold()), vocabulary)
    return [
        part
        for word in cleaned.split()
        if word not in vocabulary.filler_words
        for part in _split_joined_number(word, vocabulary)
    ]


def _below_hundred(words: list[str], start: int, vocabulary: _Vocabulary) -> tuple[int, int] | None:
    """Read a number from one to ninety-nine starting at a position.

    Args:
        words: Normalized words.
        start: Position of the first word to read.
        vocabulary: Words and rules of the language of the words.

    Returns:
        The value read and the position after its last word, or `None` if no number from one to
        ninety-nine starts at `start`.
    """
    if start >= len(words):
        return None
    word = words[start]
    if word in vocabulary.units:
        return vocabulary.units[word], start + 1
    if word in vocabulary.teens:
        return vocabulary.teens[word], start + 1
    if word in vocabulary.tens:
        following = start + 1
        if following < len(words) and words[following] in vocabulary.units:
            return vocabulary.tens[word] + vocabulary.units[words[following]], following + 1
        return vocabulary.tens[word], following
    return None


def _number(words: list[str], start: int, vocabulary: _Vocabulary) -> tuple[int, int] | None:
    """Read the longest number word group starting at a position.

    Groups cover zero to ninety-nine and hundreds such as `"hundred"` (100), `"two hundred"`
    (200), `"three hundred twelve"` (312) and `"one hundred and five"` (105). Two units in a row
    are two numbers, as when digits are read out one by one.

    Args:
        words: Normalized words.
        start: Position of the first word to read.
        vocabulary: Words and rules of the language of the words.

    Returns:
        The value read and the position after its last word, or `None` if no number word is at
        `start`.
    """
    if words[start] == vocabulary.zero:
        return 0, start + 1
    following = start + 1
    if words[start] == vocabulary.hundred:
        hundreds, after_hundred = 1, following
    elif (
        words[start] in vocabulary.units
        and following < len(words)
        and words[following] == vocabulary.hundred
    ):
        hundreds, after_hundred = vocabulary.units[words[start]], following + 1
    else:
        return _below_hundred(words, start, vocabulary)
    rest = _below_hundred(words, after_hundred, vocabulary)
    if (
        rest is None
        and after_hundred < len(words)
        and words[after_hundred] == vocabulary.hundred_joiner
    ):
        # Skip the joiner only when a number follows, so "a hundred and fifty" is one number but
        # "hundred and more" keeps its words.
        rest = _below_hundred(words, after_hundred + 1, vocabulary)
    if rest is None:
        return hundreds * _HUNDRED_VALUE, after_hundred
    remainder, after_rest = rest
    return hundreds * _HUNDRED_VALUE + remainder, after_rest


def _numbers_to_digits(words: list[str], vocabulary: _Vocabulary) -> list[str]:
    """Replace every number word group with its value written in digits.

    Args:
        words: Normalized words.
        vocabulary: Words and rules of the language of the words.

    Returns:
        The words with number word groups replaced, e.g. `["twenty", "one", "dogs"]` becomes
        `["21", "dogs"]`.
    """
    converted: list[str] = []
    position = 0
    while position < len(words):
        found = _number(words, position, vocabulary)
        if found is None:
            converted.append(words[position])
            position += 1
        else:
            value, position = found
            converted.append(str(value))
    return converted


def normalize_answer(text: str, language: Language) -> str:
    """Normalize a spoken answer so that equal answers give equal text.

    Lower case, accents, punctuation and filler words (in English `um`, `uh`, `the`, `a`; in
    Italian hesitations and articles) removed, spaces collapsed, number words turned into
    digits.

    Args:
        text: Answer as written by the recognizer or typed at enrollment.
        language: Language of the answer.

    Returns:
        The normalized answer, e.g. `"My dog's name is Rex!"` becomes `"my dogs name is rex"`,
        `"Seven."` becomes `"7"` and `"Sette!"` becomes `"7"`. Empty if nothing is left.
    """
    vocabulary = _VOCABULARIES[language]
    return " ".join(_numbers_to_digits(_words(text, vocabulary), vocabulary))


def normalize_digits(text: str, language: Language) -> str:
    """Normalize a spoken digit sequence into a run of digits.

    The rules of `normalize_answer` apply, and in English `oh` or a lone `o` is also read as
    zero. Consecutive numbers are joined without spaces; any other word is kept, so the result
    does not match the challenge.

    Args:
        text: Digit sequence as written by the recognizer.
        language: Language of the sequence.

    Returns:
        The normalized sequence, e.g. `"four two oh nine"` and `"quattro due zero nove"` become
        `"4209"`. Empty if nothing is left.
    """
    vocabulary = _VOCABULARIES[language]
    words = [
        vocabulary.zero if word in vocabulary.spoken_zeros else word
        for word in _words(text, vocabulary)
    ]
    groups: list[str] = []
    previous_is_number = False
    for word in _numbers_to_digits(words, vocabulary):
        is_number = word.isdecimal()
        if is_number and previous_is_number:
            groups[-1] += word
        else:
            groups.append(word)
        previous_is_number = is_number
    return " ".join(groups)


# Letters written differently for the same sound in English and Italian names: `q` is always
# /k/ (`"Quinto"`, `"Kuinto"`) and `y` is read as `i` (`"Yuri"`, `"Iuri"`). Neither depends on
# the letters around it, so both are mapped before the rules that do.
_SAME_SOUND_LETTERS: Final[Mapping[int, str]] = MappingProxyType(
    str.maketrans({"q": "k", "y": "i"})
)
# Vowels that make `c` and `g` soft in Italian (`"Celli"`, `"Gini"`), unless an `h` hardens them
# (`"Chelli"`, `"Ghini"`).
_SOFTENING_VOWELS: Final[frozenset[str]] = frozenset({"e", "i"})


def _collapse_runs(word: str) -> str:
    """Collapse every run of the same letter into one letter.

    Args:
        word: Any word.

    Returns:
        The word with runs collapsed, e.g. `"rossi"` becomes `"rosi"`.
    """
    # Double letters are only a longer sound, and recognizers often write them single.
    return "".join(letter for letter, _ in groupby(word))


def _hard_and_soft(word: str) -> str:
    """Write the hard and soft sounds of `c` and `g` so that the spelling no longer matters.

    In Italian `h` is never pronounced: it only hardens `c` and `g` before `e` and `i`. So a hard
    `c` (`ch`, or `c` before anything but `e` and `i`) is written `k`, like the `k` it is often
    transcribed as; a soft `c` stays `c`; `gh` before `e` or `i` stays `gh`, since a plain `g`
    there is soft; and every other `h` is dropped. `"Chiara"` and `"Kiara"` therefore give the
    same text, while `"Chelli"` and `"Celli"`, or `"Ghini"` and `"Gini"`, stay apart.

    Args:
        word: One word, with `ph`, `q` and `y` already mapped and runs collapsed.

    Returns:
        The word with hard `c` written as `k` and no `h` left except in `gh` before `e` or `i`.
    """
    kept: list[str] = []
    for index, letter in enumerate(word):
        previous = word[index - 1] if index > 0 else ""
        following = word[index + 1 : index + 2]
        if letter == "c":
            # `ch` is hard too: its `h` is dropped below, so only `e` and `i` make `c` soft.
            kept.append("c" if following in _SOFTENING_VOWELS else "k")
        elif letter != "h":
            kept.append(letter)
        elif previous == "g" and following in _SOFTENING_VOWELS:
            # Only the `h` of a hard `g` is kept: a plain `g` before `e` or `i` would be soft.
            kept.append(letter)
    return "".join(kept)


def _phonetic_word(word: str) -> str:
    """Reduce one word of a normalized name to its phonetic form.

    Args:
        word: One word of a name normalized by `name_match.normalize_name`.

    Returns:
        The word with `ph` written as `f`, `q` as `k` and `y` as `i`, hard `c` written as `k`,
        every `h` removed except in `gh` before `e` or `i`, and runs of the same letter
        collapsed into one.
    """
    # `ph` is replaced before any `h` is dropped, or it would become `p`.
    mapped = word.replace("ph", "f").translate(_SAME_SOUND_LETTERS)
    # Runs are collapsed before the hard and soft sounds are read, so that a double `c` takes
    # the sound of the letter after it (`"Niccolo"`, `"Bacci"`), and again after, since a hard
    # `c` next to a `k` gives a new run (`"Jackson"`).
    return _collapse_runs(_hard_and_soft(_collapse_runs(mapped)))


def phonetic_name(normalized: str) -> str:
    """Reduce a normalized name to a phonetic form that small transcription errors do not change.

    Each word is reduced on its own, so the order of the words is kept: `ph` becomes `f`, `q`
    becomes `k` and `y` becomes `i`; runs of the same letter are collapsed into one; a hard `c`
    (`ch`, or `c` before anything but `e` and `i`) becomes `k` while a soft `c` stays `c`; and
    `h` is removed except in `gh` before `e` or `i`, where it keeps the `g` hard. Different
    spellings of the same sound give the same text, while names that sound different, hard and
    soft `c` and `g` included, stay apart. The same rules apply to English and Italian names,
    since a name has no language of its own.

    Args:
        normalized: Name and surname normalized by `name_match.normalize_name`.

    Returns:
        The phonetic form, e.g. `"filippo rossi"` and `"philippo rosi"` both become
        `"filipo rosi"`, `"chiara"` and `"kiara"` both become `"kiara"`, and `"celli"` becomes
        `"celi"` while `"chelli"` becomes `"keli"`. Empty if no sound is left, as for an empty
        name or one made only of `h`.
    """
    words = (_phonetic_word(word) for word in normalized.split())
    # A word made only of `h` has no sound left, and must not leave an extra space.
    return " ".join(word for word in words if word)
