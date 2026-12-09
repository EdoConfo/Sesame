"""Tests for min-max and z-score normalization of module scores."""

import math

import pytest

from sesame.domain.scores import ScoreNormalizationError, minmax, zscore

NON_FINITE = [math.nan, math.inf, -math.inf]


class TestMinmax:
    """Min-max scaling clipped to [0, 1]."""

    def test_bounds_map_to_zero_and_one(self) -> None:
        """The development-set bounds map to the ends of the scale."""
        assert minmax(-2.0, -2.0, 6.0) == 0.0
        assert minmax(6.0, -2.0, 6.0) == 1.0

    def test_inner_score_is_scaled_linearly(self) -> None:
        """A score between the bounds is placed proportionally."""
        assert minmax(0.0, -2.0, 6.0) == pytest.approx(0.25)
        assert minmax(4.0, -2.0, 6.0) == pytest.approx(0.75)

    def test_scores_outside_bounds_are_clipped(self) -> None:
        """Live scores beyond the development-set range stay in [0, 1]."""
        assert minmax(-100.0, -2.0, 6.0) == 0.0
        assert minmax(100.0, -2.0, 6.0) == 1.0

    def test_order_is_preserved(self) -> None:
        """A higher raw score never gets a lower normalized score."""
        scores = [-3.0, -2.0, 0.5, 1.0, 5.9, 6.0, 7.0]
        normalized = [minmax(score, -2.0, 6.0) for score in scores]
        assert normalized == sorted(normalized)

    @pytest.mark.parametrize(("low", "high"), [(1.0, 1.0), (2.0, 1.0)])
    def test_empty_or_reversed_range_is_rejected(self, low: float, high: float) -> None:
        """A range with no width cannot be scaled."""
        with pytest.raises(ScoreNormalizationError, match="greater than low"):
            minmax(0.5, low, high)

    @pytest.mark.parametrize("score", [-1e308, 0.0, 1e308])
    def test_range_wider_than_a_float_is_rejected(self, score: float) -> None:
        """Finite bounds whose width overflows are rejected instead of giving a wrong score."""
        with pytest.raises(ScoreNormalizationError, match="too wide"):
            minmax(score, -1e308, 1e308)

    @pytest.mark.parametrize("bad", NON_FINITE)
    def test_non_finite_values_are_rejected(self, bad: float) -> None:
        """NaN and infinities are rejected in every argument."""
        with pytest.raises(ScoreNormalizationError, match="finite"):
            minmax(bad, 0.0, 1.0)
        with pytest.raises(ScoreNormalizationError, match="finite"):
            minmax(0.5, bad, 1.0)
        with pytest.raises(ScoreNormalizationError, match="finite"):
            minmax(0.5, 0.0, bad)


class TestZscore:
    """Z-score scaling followed by the logistic function."""

    def test_mean_maps_to_one_half(self) -> None:
        """A score equal to the development-set mean is in the middle of the scale."""
        assert zscore(3.0, 3.0, 2.0) == pytest.approx(0.5)

    def test_one_std_above_and_below_are_symmetric(self) -> None:
        """Scores one deviation away from the mean are symmetric around 0.5."""
        above = zscore(5.0, 3.0, 2.0)
        below = zscore(1.0, 3.0, 2.0)
        assert above == pytest.approx(1.0 / (1.0 + math.exp(-1.0)))
        assert above + below == pytest.approx(1.0)

    def test_order_is_preserved(self) -> None:
        """A higher raw score never gets a lower normalized score."""
        scores = [-50.0, -1.0, 0.0, 0.1, 2.0, 50.0]
        normalized = [zscore(score, 0.0, 1.0) for score in scores]
        assert normalized == sorted(normalized)

    @pytest.mark.parametrize("score", [-1e308, -1e6, 1e6, 1e308])
    def test_extreme_scores_stay_in_range_without_overflow(self, score: float) -> None:
        """Very far scores saturate to the ends of the scale instead of overflowing."""
        result = zscore(score, 0.0, 1e-3)
        assert 0.0 <= result <= 1.0
        assert result == pytest.approx(1.0 if score > 0 else 0.0)

    @pytest.mark.parametrize("std", [0.0, -0.0, -1.0])
    def test_zero_or_negative_std_is_rejected(self, std: float) -> None:
        """A standard deviation that is not positive cannot scale scores."""
        with pytest.raises(ScoreNormalizationError, match="std must be positive"):
            zscore(1.0, 0.0, std)

    @pytest.mark.parametrize("bad", NON_FINITE)
    def test_non_finite_values_are_rejected(self, bad: float) -> None:
        """NaN and infinities are rejected in every argument."""
        with pytest.raises(ScoreNormalizationError, match="finite"):
            zscore(bad, 0.0, 1.0)
        with pytest.raises(ScoreNormalizationError, match="finite"):
            zscore(0.5, bad, 1.0)
        with pytest.raises(ScoreNormalizationError, match="finite"):
            zscore(0.5, 0.0, bad)


def test_error_is_a_value_error() -> None:
    """Callers that catch `ValueError` also catch normalization errors."""
    assert issubclass(ScoreNormalizationError, ValueError)
