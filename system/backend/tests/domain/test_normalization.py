"""Tests for the English normalization of spoken answers and digit sequences."""

import pytest

from sesame.domain.normalization import normalize_answer, normalize_digits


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


def test_italian_answer_not_implemented() -> None:
    """Italian answers are rejected until their rules exist."""
    with pytest.raises(NotImplementedError):
        normalize_answer("Sette.", "it")


def test_italian_digits_not_implemented() -> None:
    """Italian digit sequences are rejected until their rules exist."""
    with pytest.raises(NotImplementedError):
        normalize_digits("quattro due", "it")
