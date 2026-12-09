"""Tests for the normalization of names and the matching of a spoken name to enrolled ones."""

import math

import pytest

from sesame.domain.name_match import NameMatchError, match_name, normalize_name

# The configured tolerance, `verification.name_max_distance` in `config/default.yaml`.
DEFAULT_MAX_DISTANCE = 0.2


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


def test_exact_name_matches() -> None:
    """A name spoken as enrolled is matched, and returned as it was enrolled."""
    enrolled = ["Francesco Esposito", "Chiara Romano"]

    assert match_name("chiara romano", enrolled, DEFAULT_MAX_DISTANCE) == "Chiara Romano"


def test_accents_and_case_do_not_count_as_errors() -> None:
    """A name that differs only by case, accents and punctuation is at distance zero."""
    assert match_name("NICCOLO DANGELO", ["Niccolò D'Angelo"], 0.0) == "Niccolò D'Angelo"


def test_small_transcription_error_matches() -> None:
    """One wrong letter in a long name stays within the configured tolerance."""
    enrolled = ["Francesco Esposito", "Chiara Romano"]

    assert match_name("Francesco Espozito", enrolled, DEFAULT_MAX_DISTANCE) == "Francesco Esposito"


def test_different_name_does_not_match() -> None:
    """A name far from every enrolled one gives no match."""
    assert match_name("Giulia Bianchi", ["Francesco Esposito"], DEFAULT_MAX_DISTANCE) is None


def test_distance_is_normalized_by_the_longer_name() -> None:
    """Two edits out of three letters is too far, though a fixed count of two would accept it."""
    assert match_name("ada", ["eva"], DEFAULT_MAX_DISTANCE) is None
    assert match_name("ada", ["eva"], 2 / 3) == "eva"


@pytest.mark.parametrize(
    ("spoken", "enrolled", "edits", "longer"),
    [
        ("kitten", "sitting", 3, 7),
        ("flaw", "lawn", 2, 4),
        ("rossi", "rossini", 2, 7),
        ("ana", "anna", 1, 4),
        ("abc", "xyz", 3, 3),
    ],
)
def test_threshold_is_inclusive_at_the_exact_distance(
    spoken: str, enrolled: str, edits: int, longer: int
) -> None:
    """A name matches at exactly its distance and not below it, so the distance is exact."""
    distance = edits / longer

    assert match_name(spoken, [enrolled], distance) == enrolled
    assert match_name(spoken, [enrolled], math.nextafter(distance, 0.0)) is None


def test_closest_name_wins() -> None:
    """Among several names within the tolerance, the closest is returned."""
    enrolled = ["Mario Rossini", "Mario Rossi", "Maria Rossi"]

    assert match_name("Mario Rossi", enrolled, 0.5) == "Mario Rossi"


def test_order_of_enrolled_names_does_not_matter() -> None:
    """The result is the same whatever the order of the enrolled names."""
    enrolled = ["Maria Rossa", "Mario Rossini", "Mario Rosso"]

    assert match_name("Mario Rossi", enrolled, 0.5) == "Mario Rosso"
    assert match_name("Mario Rossi", list(reversed(enrolled)), 0.5) == "Mario Rosso"


def test_equally_close_names_give_no_match() -> None:
    """Two enrolled names at the same distance are not guessed between."""
    assert match_name("Mario Rossi", ["Maria Rossi", "Mario Rosso"], 0.5) is None


def test_tie_only_counts_between_the_closest_names() -> None:
    """Two names tied further away do not stop a closer one from matching."""
    enrolled = ["Maria Rossa", "Mara Rossi", "Mario Rossi", "Mari Rossi"]

    assert match_name("Mario Rossi", enrolled, 0.5) == "Mario Rossi"


def test_names_equal_after_normalization_are_a_tie() -> None:
    """Two enrolled names that normalize to the same text cannot be told apart."""
    assert match_name("Niccolo", ["Niccolò", "NICCOLO"], DEFAULT_MAX_DISTANCE) is None


def test_surname_first_matches() -> None:
    """A name said surname first matches the name enrolled as name and surname."""
    enrolled = ["Mario Rossi", "Chiara Romano"]

    assert match_name("Rossi Mario", enrolled, DEFAULT_MAX_DISTANCE) == "Mario Rossi"


def test_surname_first_with_transcription_error_matches() -> None:
    """The reversed order is compared with the same tolerance as the spoken order."""
    assert match_name("Rossi Marjo", ["Mario Rossi"], DEFAULT_MAX_DISTANCE) == "Mario Rossi"


def test_one_word_name_is_not_reversed_letter_by_letter() -> None:
    """Reversing a one-word name keeps it as it is, so its letters are never reversed."""
    assert match_name("Francesco", ["Francesco"], 0.0) == "Francesco"
    assert match_name("ocsecnarF", ["Francesco"], DEFAULT_MAX_DISTANCE) is None


def test_tie_created_by_the_reversed_order_gives_no_match() -> None:
    """Two enrolled names, one in each order, are equally close and not guessed between."""
    enrolled = ["Mario Rossi", "Rossi Mario"]

    assert match_name("Mario Rossi", enrolled, DEFAULT_MAX_DISTANCE) is None
    assert match_name("Rossi Mario", enrolled, DEFAULT_MAX_DISTANCE) is None


@pytest.mark.parametrize("spoken", ["", "   ", "?!"])
def test_empty_spoken_name_gives_no_match(spoken: str) -> None:
    """When the recognizer writes nothing usable, no name is claimed."""
    assert match_name(spoken, ["Francesco Esposito"], 1.0) is None


def test_empty_enrolled_name_never_matches() -> None:
    """An enrolled name with nothing left after normalization is skipped, even at tolerance 1."""
    assert match_name("Francesco", ["", "--"], 1.0) is None
    assert match_name("Francesco", ["", "Eva"], 1.0) == "Eva"


def test_no_enrolled_names_gives_no_match() -> None:
    """With nobody enrolled, nothing matches."""
    assert match_name("Francesco Esposito", [], DEFAULT_MAX_DISTANCE) is None


def test_tolerance_one_accepts_any_name() -> None:
    """At the largest tolerance any non-empty name is close enough."""
    assert match_name("abc", ["xyz"], 1.0) == "xyz"


@pytest.mark.parametrize("max_distance", [-0.1, 1.5, math.nan, math.inf, -math.inf])
def test_tolerance_outside_the_unit_range_raises(max_distance: float) -> None:
    """A tolerance that is not a distance in [0, 1] is rejected."""
    with pytest.raises(NameMatchError):
        match_name("Francesco", ["Francesco"], max_distance)


def test_name_match_error_is_a_value_error() -> None:
    """Callers that handle bad values in general also catch this error."""
    assert issubclass(NameMatchError, ValueError)
