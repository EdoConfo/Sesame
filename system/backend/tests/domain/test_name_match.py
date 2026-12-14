"""Tests for the normalization of names."""

import pytest

from sesame.domain.name_match import NameMatchError, normalize_name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Francesco Esposito", "francesco esposito"),
        ("  FRANCESCO   ESPOSITO  ", "francesco esposito"),
        ("Niccolò Pèrez", "niccolo perez"),
        ("D'Angelo", "dangelo"),
        ("D’Angelo", "dangelo"),
        ("O'Brien", "obrien"),
        ("Jean-Luc Picard", "jean luc picard"),
        ("Rossi, Mario.", "rossi mario"),
        ("Straße", "strasse"),
        ("", ""),
        ("?! -", ""),
    ],
)
def test_normalize_name(text: str, expected: str) -> None:
    """Case, accents and punctuation are removed and spaces collapsed."""
    assert normalize_name(text) == expected


def test_normalize_name_keeps_words_that_answers_drop() -> None:
    """Articles and number words are part of a name, unlike in answers."""
    assert normalize_name("La Rosa Sette") == "la rosa sette"


def test_name_match_error_is_a_value_error() -> None:
    """Callers that handle bad values in general also catch this error."""
    assert issubclass(NameMatchError, ValueError)
