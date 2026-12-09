"""Score normalization that brings the scores of different modules to a common [0, 1] scale.

Speaker verification, anti-spoofing and prosody produce scores on different ranges and with
different distributions, so they cannot be fused as they are. Both techniques here follow
Jain, Nandakumar and Ross, "Score normalization in multimodal biometric systems", Pattern
Recognition 38(12), 2005, section 3. Their parameters (bounds, mean and standard deviation) are
estimated on the development set and passed in by the caller; this module estimates nothing.
"""

import math


class ScoreNormalizationError(ValueError):
    """Raised when a score or its normalization parameters are not usable."""


def _require_finite(value: float, name: str) -> None:
    """Reject NaN and infinite values.

    Args:
        value: The number to check.
        name: Name used in the error message.

    Raises:
        ScoreNormalizationError: If `value` is NaN or infinite.
    """
    if not math.isfinite(value):
        raise ScoreNormalizationError(f"{name} must be a finite number, got {value}")


def _logistic(value: float) -> float:
    """Map any real number to (0, 1) with the logistic function, without overflow.

    Args:
        value: Any finite real number.

    Returns:
        `1 / (1 + exp(-value))`, in [0, 1] (the ends are reached only through rounding).
    """
    # Only ever exponentiate a non-positive number: exp of a large positive one overflows.
    if value >= 0:
        return 1.0 / (1.0 + math.exp(-value))
    exp_value = math.exp(value)
    return exp_value / (1.0 + exp_value)


def minmax(score: float, low: float, high: float) -> float:
    """Normalize a score with min-max scaling, clipped to [0, 1].

    Min-max as in Jain, Nandakumar and Ross, 2005, section 3.1. The bounds are those observed on
    the development set, so a live score can fall outside them: clipping keeps the result in the
    range the fusion expects.

    Args:
        score: Raw score of a module, in the module's own units.
        low: Lowest score observed on the development set; maps to 0.
        high: Highest score observed on the development set; maps to 1.

    Returns:
        The normalized score, in [0, 1].

    Raises:
        ScoreNormalizationError: If a value is NaN or infinite, `high` is not above `low`, or the
            range is too wide to be represented as a float.
    """
    _require_finite(score, "score")
    _require_finite(low, "low")
    _require_finite(high, "high")
    if high <= low:
        raise ScoreNormalizationError(f"high ({high}) must be greater than low ({low})")
    width = high - low
    # Two finite bounds can still be too far apart: an infinite width would make every score
    # scale to 0 or NaN without any error, so it is rejected like the other unusable ranges.
    if not math.isfinite(width):
        raise ScoreNormalizationError(f"range from {low} to {high} is too wide to be represented")
    scaled = (score - low) / width
    return min(1.0, max(0.0, scaled))


def zscore(score: float, mean: float, std: float) -> float:
    """Normalize a score with z-score scaling, then map it to [0, 1] with the logistic function.

    Z-score as in Jain, Nandakumar and Ross, 2005, section 3.2. A z-score is unbounded, so the
    logistic function squeezes it into [0, 1]: the development-set mean maps to 0.5 and the
    order of scores is preserved.

    Args:
        score: Raw score of a module, in the module's own units.
        mean: Mean of the scores on the development set.
        std: Standard deviation of the scores on the development set; must be positive.

    Returns:
        The normalized score, in [0, 1].

    Raises:
        ScoreNormalizationError: If a value is NaN or infinite, or `std` is not positive.
    """
    _require_finite(score, "score")
    _require_finite(mean, "mean")
    _require_finite(std, "std")
    if std <= 0:
        raise ScoreNormalizationError(f"std must be positive, got {std}")
    return _logistic((score - mean) / std)
