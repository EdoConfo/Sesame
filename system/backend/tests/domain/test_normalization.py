"""Tests for the normalization of spoken answers, digit sequences and the phonetic form of names."""

import pytest

from sesame.domain.normalization import normalize_answer, normalize_digits, phonetic_name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Seven.", "7"),
        ("My dog's name is Rex!", "my dogs name is rex"),
        ("  ROME  ", "rome"),
        ("Café   Crème", "cafe creme"),
        ("My dog’s name", "my dogs name"),
        ("Um, the red house, uh", "red house"),
        ("A cat", "cat"),
        ("zero", "0"),
        ("nineteen", "19"),
        ("forty", "40"),
        ("ninety-nine", "99"),
        ("twenty one", "21"),
        ("hundred", "100"),
        ("a hundred", "100"),
        ("three hundred", "300"),
        ("three hundred twelve", "312"),
        ("one hundred five", "105"),
        ("one hundred and five", "105"),
        ("a hundred and fifty", "150"),
        ("hundred and more", "100 and more"),
        ("salt and pepper", "salt and pepper"),
        ("nineteen eighty-four", "19 84"),
        ("one two", "1 2"),
        ("Born in 1990.", "born in 1990"),
        ("Room seven, floor two", "room 7 floor 2"),
        ("oh my", "oh my"),
        ("theory about apples", "theory about apples"),
        ("", ""),
        ("?!", ""),
    ],
)
def test_normalize_answer(text: str, expected: str) -> None:
    """Answers lose case, accents, punctuation and fillers, and number words become digits."""
    assert normalize_answer(text, "en") == expected


def test_normalize_answer_is_idempotent() -> None:
    """Normalizing twice gives the same text, so enrollment and verification agree."""
    once = normalize_answer("The answer is Forty-Two, um, OK?", "en")
    assert normalize_answer(once, "en") == once == "answer is 42 ok"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("four two oh nine", "4209"),
        ("Four, two, oh, nine.", "4209"),
        ("4 2 0 9", "4209"),
        ("4-2-0-9", "4209"),
        ("four two zero nine", "4209"),
        ("4 2 O 9", "4209"),
        ("um four two uh nine", "429"),
        ("twenty one five", "215"),
        ("four two okay nine", "42 okay 9"),
        ("", ""),
    ],
)
def test_normalize_digits(text: str, expected: str) -> None:
    """Digit sequences become one run of digits, with oh read as zero."""
    assert normalize_digits(text, "en") == expected


def test_oh_is_zero_only_in_digits() -> None:
    """The word oh stays a word in answers and is zero only in digit sequences."""
    assert normalize_answer("seven oh", "en") == "7 oh"
    assert normalize_digits("seven oh", "en") == "70"


def test_letter_o_is_zero_only_in_digits() -> None:
    """A lone letter o stays a word in answers and is zero only in digit sequences."""
    assert normalize_answer("4 2 O 9", "en") == "4 2 o 9"
    assert normalize_digits("4 2 O 9", "en") == "4209"


ITALIAN_NUMBERS = [
    ("zero", 0),
    ("uno", 1),
    ("due", 2),
    ("tre", 3),
    ("quattro", 4),
    ("cinque", 5),
    ("sei", 6),
    ("sette", 7),
    ("otto", 8),
    ("nove", 9),
    ("dieci", 10),
    ("undici", 11),
    ("dodici", 12),
    ("tredici", 13),
    ("quattordici", 14),
    ("quindici", 15),
    ("sedici", 16),
    ("diciassette", 17),
    ("diciotto", 18),
    ("diciannove", 19),
    ("venti", 20),
    ("ventuno", 21),
    ("ventidue", 22),
    ("ventitré", 23),
    ("ventotto", 28),
    ("trenta", 30),
    ("trentuno", 31),
    ("trentotto", 38),
    ("quaranta", 40),
    ("quarantacinque", 45),
    ("cinquanta", 50),
    ("cinquantasei", 56),
    ("sessanta", 60),
    ("sessantasette", 67),
    ("settanta", 70),
    ("settantatré", 73),
    ("ottanta", 80),
    ("ottantuno", 81),
    ("novanta", 90),
    ("novantanove", 99),
    ("cento", 100),
]


@pytest.mark.parametrize(("text", "value"), ITALIAN_NUMBERS)
def test_italian_number_words(text: str, value: int) -> None:
    """Every Italian number word from zero to novantanove, and cento, becomes digits."""
    assert normalize_answer(text, "it") == str(value)


def test_italian_joined_tens_cover_twenty_to_ninety_nine() -> None:
    """Every value from 20 to 99 is read from its joined Italian word."""
    units = ["", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"]
    tens = [
        "venti",
        "trenta",
        "quaranta",
        "cinquanta",
        "sessanta",
        "settanta",
        "ottanta",
        "novanta",
    ]
    for ten_index, ten in enumerate(tens, start=2):
        for unit_index, unit in enumerate(units):
            # The final vowel of the tens drops before a unit that starts with a vowel.
            stem = ten[:-1] if unit[:1] in {"u", "o"} else ten
            expected = str(ten_index * 10 + unit_index)
            assert normalize_answer(stem + unit, "it") == expected


ITALIAN_UNITS = ["", "uno", "due", "tre", "quattro", "cinque", "sei", "sette", "otto", "nove"]
ITALIAN_TEENS = [
    "dieci",
    "undici",
    "dodici",
    "tredici",
    "quattordici",
    "quindici",
    "sedici",
    "diciassette",
    "diciotto",
    "diciannove",
]
ITALIAN_TENS = [
    "venti",
    "trenta",
    "quaranta",
    "cinquanta",
    "sessanta",
    "settanta",
    "ottanta",
    "novanta",
]


def _italian_below_hundred(value: int) -> str:
    """Write a value from 0 to 99 as one Italian word, empty for 0."""
    if value < 10:
        return ITALIAN_UNITS[value]
    if value < 20:
        return ITALIAN_TEENS[value - 10]
    tens, unit = ITALIAN_TENS[value // 10 - 2], ITALIAN_UNITS[value % 10]
    # The final vowel of the tens drops before a unit that starts with a vowel.
    return (tens[:-1] if unit[:1] in {"u", "o"} else tens) + unit


def test_italian_joined_hundreds_cover_one_hundred_to_nine_hundred_ninety_nine() -> None:
    """Every value from 100 to 999 is read from its joined Italian word."""
    for value in range(100, 1000):
        multiplier = ITALIAN_UNITS[value // 100] if value >= 200 else ""
        rest = _italian_below_hundred(value % 100)
        # The final vowel of cento drops before otto and ottanta.
        hundred = "cent" if rest.startswith("ott") else "cento"
        assert normalize_answer(multiplier + hundred + rest, "it") == str(value)


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("centotto", "108"),
        ("centootto", "108"),
        ("centottanta", "180"),
        ("centoottanta", "180"),
        ("centuno", "101"),
        ("centouno", "101"),
        ("duecentottantotto", "288"),
        ("novecentootto", "908"),
    ],
)
def test_italian_joined_hundreds_with_and_without_elision(text: str, expected: str) -> None:
    """The final vowel of cento may be dropped or kept before otto, ottanta and uno."""
    assert normalize_answer(text, "it") == expected


@pytest.mark.parametrize(
    ("words", "digits"),
    [
        ("duecento", "200"),
        ("centoventi", "120"),
        ("trecentoquarantadue", "342"),
        ("Abito al numero centoventi", "Abito al numero 120"),
    ],
)
def test_italian_joined_hundreds_match_digits(words: str, digits: str) -> None:
    """An answer typed in words matches the same answer transcribed in digits."""
    assert normalize_answer(words, "it") == normalize_answer(digits, "it")


@pytest.mark.parametrize(
    "text",
    ["centomila", "centrale", "centinaio", "centesimo", "cent", "duecentomila", "trecentesco"],
)
def test_words_starting_like_italian_hundreds_are_kept(text: str) -> None:
    """Words that only start like a hundred are not whole numbers and stay unchanged."""
    assert normalize_answer(text, "it") == text


def test_italian_joined_hundreds_in_digits() -> None:
    """A joined hundred in a digit sequence joins the run of digits."""
    assert normalize_digits("centoventi zero nove", "it") == "12009"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Sette!", "7"),
        ("tré", "3"),
        ("ventitre", "23"),
        ("ventiuno", "21"),
        ("venti uno", "21"),
        ("trenta-otto", "38"),
        ("cento due", "102"),
        ("cento e cinque", "105"),
        ("cento e lode", "100 e lode"),
        ("due cento", "200"),
        ("Ehm, allora, il cane", "cane"),
        ("lo zio e la zia", "zio e zia"),
        ("i gatti e gli uccelli, le rose", "gatti e uccelli rose"),
        ("un cane e una gatta", "cane e gatta"),
        ("L'anno scorso", "anno scorso"),
        ("un'amica", "amica"),
        ("Perché è così", "perche e cosi"),
        ("Via Roma sette", "via roma 7"),
        ("Nata nel 1990.", "nata nel 1990"),
        ("o", "o"),
        ("ventenne", "ventenne"),
        ("", ""),
        ("?!", ""),
    ],
)
def test_normalize_italian_answer(text: str, expected: str) -> None:
    """Italian answers lose case, accents, punctuation, fillers and articles."""
    assert normalize_answer(text, "it") == expected


def test_normalize_italian_answer_is_idempotent() -> None:
    """Normalizing twice gives the same text, so enrollment and verification agree."""
    once = normalize_answer("Ehm, la risposta è Quarantadue, allora OK?", "it")
    assert normalize_answer(once, "it") == once == "risposta e 42 ok"


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("quattro due zero nove", "4209"),
        ("Quattro, due, zero, nove.", "4209"),
        ("4 2 0 9", "4209"),
        ("quattro-due-zero-nove", "4209"),
        ("ehm quattro due allora nove", "429"),
        ("tré sette", "37"),
        ("ventuno cinque", "215"),
        ("quattro due o nove", "42 o 9"),
        ("", ""),
    ],
)
def test_normalize_italian_digits(text: str, expected: str) -> None:
    """Italian digit sequences become one run of digits."""
    assert normalize_digits(text, "it") == expected


def test_number_words_are_always_numbers() -> None:
    """A number word becomes digits even when it means something else, as the docstring says."""
    assert normalize_answer("Chi sei?", "it") == "chi 6"
    assert normalize_answer("No one", "en") == "no 1"


def test_italian_words_are_not_english_numbers() -> None:
    """Each language reads only its own number words."""
    assert normalize_answer("seven", "it") == "seven"
    assert normalize_answer("sette", "en") == "sette"


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("rossi", "rosi"),
        ("filippo", "philippo"),
        ("chiara", "kiara"),
        ("mario rossi", "mario rosi"),
        ("luca", "luka"),
        ("quinto", "kuinto"),
        ("yuri", "iuri"),
        ("anna", "ana"),
        ("hannah", "ana"),
        ("stephen", "stefen"),
        ("jackson", "jakson"),
        ("bacci", "baci"),
        ("cecilia", "cecillia"),
        ("ghini", "ghinni"),
    ],
)
def test_phonetic_name_merges_transcription_variants(first: str, second: str) -> None:
    """Spellings of the same sound give the same phonetic form."""
    assert phonetic_name(first) == phonetic_name(second)


@pytest.mark.parametrize(
    ("first", "second"),
    [
        ("mario rossi", "maria rossi"),
        ("rossi", "russo"),
        ("giulia", "giulio"),
        ("francesco", "francesca"),
        ("mario rossi", "rossi mario"),
        ("luca bianchi", "luca bianco"),
        ("chiara", "sara"),
        ("paolo", "pablo"),
        ("celli", "chelli"),
        ("ceri", "cheri"),
        ("gini", "ghini"),
        ("lucia", "luchia"),
        ("francesca", "franchesca"),
        ("cesare", "kesare"),
    ],
)
def test_phonetic_name_keeps_different_names_apart(first: str, second: str) -> None:
    """Names that sound different keep different phonetic forms, word order included."""
    assert phonetic_name(first) != phonetic_name(second)


@pytest.mark.parametrize(
    ("normalized", "expected"),
    [
        ("filippo rossi", "filipo rosi"),
        ("philippo rosi", "filipo rosi"),
        ("chiara", "kiara"),
        ("jean luc picard", "jean luk pikard"),
        ("niccolo dangelo", "nikolo dangelo"),
        ("celli", "celi"),
        ("chelli", "keli"),
        ("gini", "gini"),
        ("ghini", "ghini"),
        ("ghana", "gana"),
        ("lucia", "lucia"),
        ("schiavo", "skiavo"),
        ("francesca", "franceska"),
        ("la rosa 77", "la rosa 7"),
        ("h mario", "mario"),
        ("h", ""),
        ("", ""),
    ],
)
def test_phonetic_name(normalized: str, expected: str) -> None:
    """Each word is reduced on its own, hard and soft sounds apart, and empty words dropped."""
    assert phonetic_name(normalized) == expected


def test_phonetic_name_is_idempotent() -> None:
    """A phonetic form is already its own phonetic form."""
    names = ("filippo rossi", "chiara ferrucci", "stephen hawking", "jackson", "ghini", "celli")
    for name in names:
        assert phonetic_name(phonetic_name(name)) == phonetic_name(name)
