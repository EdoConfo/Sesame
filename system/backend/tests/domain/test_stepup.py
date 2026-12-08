"""Tests for the step-up policy that sets how many personal questions to ask."""

import math

import pytest

from sesame.domain.stepup import StepUpError, questions_to_ask

T_LOW = 0.3
T_HIGH = 0.6
MIN_ASKED = 1
MAX_ASKED = 3


@pytest.mark.parametrize(
    ("voice_score", "expected"),
    [
        (1.0, 1),
        (0.6, 1),
        (0.59, 2),
        (0.46, 2),
        (0.44, 3),
        (0.31, 3),
        (0.3, 3),
        (0.29, 3),
        (-1.0, 3),
    ],
)
def test_boundaries_with_default_thresholds(voice_score: float, expected: int) -> None:
    """Each zone and the edges between them give the expected number of questions."""
    assert questions_to_ask(voice_score, T_LOW, T_HIGH, MIN_ASKED, MAX_ASKED) == expected


@pytest.mark.parametrize(
    ("voice_score", "expected"),
    [
        (1.0, 1),
        (0.99, 2),
        (0.95, 2),
        (0.75, 3),
        (0.55, 4),
        (0.35, 5),
        (0.2, 5),
        (0.1, 5),
    ],
)
def test_linear_interpolation_rounds_up(voice_score: float, expected: int) -> None:
    """Between the thresholds the count grows linearly as the score falls, rounded up."""
    assert questions_to_ask(voice_score, 0.2, 1.0, 1, 5) == expected


def test_count_never_decreases_as_the_score_falls() -> None:
    """A lower score never asks fewer questions than a higher one."""
    scores = [1.0 - step / 100 for step in range(101)]
    counts = [questions_to_ask(score, T_LOW, T_HIGH, MIN_ASKED, MAX_ASKED) for score in scores]
    assert counts == sorted(counts)
    assert counts[0] == MIN_ASKED
    assert counts[-1] == MAX_ASKED


@pytest.mark.parametrize("voice_score", [0.0, 0.5, 0.99])
def test_equal_counts_always_give_that_count(voice_score: float) -> None:
    """When the fewest and the most questions are equal, the score does not matter."""
    assert questions_to_ask(voice_score, T_LOW, T_HIGH, 2, 2) == 2


@pytest.mark.parametrize(("voice_score", "expected"), [(0.5, 1), (0.6, 1), (0.49, 3)])
def test_equal_thresholds_split_into_two_zones(voice_score: float, expected: int) -> None:
    """With `t_low == t_high` there is no middle zone, and nothing divides by zero."""
    assert questions_to_ask(voice_score, 0.5, 0.5, MIN_ASKED, MAX_ASKED) == expected


@pytest.mark.parametrize(
    ("t_low", "t_high", "min_asked", "max_asked"),
    [
        (0.7, 0.6, 1, 3),
        (0.3, 0.6, 4, 3),
        (0.3, 0.6, 0, 3),
        (0.3, 0.6, -1, 3),
        (math.nan, 0.6, 1, 3),
        (0.3, math.inf, 1, 3),
    ],
)
def test_invalid_configuration_raises(
    t_low: float, t_high: float, min_asked: int, max_asked: int
) -> None:
    """Swapped thresholds or counts, no question at all, or non-finite thresholds are refused."""
    with pytest.raises(StepUpError):
        questions_to_ask(0.5, t_low, t_high, min_asked, max_asked)


@pytest.mark.parametrize("voice_score", [math.nan, math.inf, -math.inf])
def test_non_finite_score_raises(voice_score: float) -> None:
    """A score that is not a finite number is refused rather than read as sure or unsure."""
    with pytest.raises(StepUpError):
        questions_to_ask(voice_score, T_LOW, T_HIGH, MIN_ASKED, MAX_ASKED)


def test_error_is_a_value_error() -> None:
    """Callers can catch the policy error as a `ValueError`."""
    with pytest.raises(ValueError, match="t_low"):
        questions_to_ask(0.5, 0.7, 0.6, MIN_ASKED, MAX_ASKED)
