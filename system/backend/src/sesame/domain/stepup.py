"""Adaptive step-up: how many personal questions to ask after the name.

The identity score on the name tells how sure the system is about the speaker. Two thresholds
split it into three zones: at or above `t_high` the fewest questions are asked, below `t_low` the
most, and in between the count grows linearly as the score falls.
"""

import math


class StepUpError(ValueError):
    """Raised when the step-up policy is given an invalid score or configuration."""


def _check_policy(
    voice_score: float, t_low: float, t_high: float, min_asked: int, max_asked: int
) -> None:
    """Check that a score and a step-up configuration can be used together.

    Args:
        voice_score: Identity score on the name.
        t_low: Score below which `max_asked` questions are asked.
        t_high: Score at or above which `min_asked` questions are asked.
        min_asked: Fewest questions to ask.
        max_asked: Most questions to ask.

    Raises:
        StepUpError: If a value is not finite, `t_low > t_high`, `min_asked < 1` or
            `min_asked > max_asked`.
    """
    if not all(math.isfinite(value) for value in (voice_score, t_low, t_high)):
        raise StepUpError("the score and the thresholds must be finite numbers")
    if t_low > t_high:
        raise StepUpError(f"t_low ({t_low}) must not be greater than t_high ({t_high})")
    # The name is the easiest sample to record without the user knowing, so it never suffices alone.
    if min_asked < 1:
        raise StepUpError(f"min_asked ({min_asked}) must be at least 1")
    if min_asked > max_asked:
        raise StepUpError(
            f"min_asked ({min_asked}) must not be greater than max_asked ({max_asked})"
        )


def questions_to_ask(
    voice_score: float, t_low: float, t_high: float, min_asked: int, max_asked: int
) -> int:
    """Choose how many personal questions to ask from the identity score on the name.

    Between the thresholds the uncertainty `(t_high - score) / (t_high - t_low)`, in (0, 1], is
    mapped linearly onto the extra questions and rounded up, so any doubt asks for more than the
    minimum.

    Args:
        voice_score: Identity score on the name; any finite value, higher means more similar.
        t_low: Score below which `max_asked` questions are asked.
        t_high: Score at or above which `min_asked` questions are asked; at least `t_low`.
        min_asked: Fewest questions to ask; at least 1.
        max_asked: Most questions to ask; at least `min_asked`.

    Returns:
        The number of questions, in [`min_asked`, `max_asked`].

    Raises:
        StepUpError: If a value is not finite, `t_low > t_high`, `min_asked < 1` or
            `min_asked > max_asked`.
    """
    _check_policy(voice_score, t_low, t_high, min_asked, max_asked)
    if voice_score >= t_high:
        return min_asked
    # A very low score gets the same count as a doubtful one, so a sure rejection looks no
    # different from outside.
    if voice_score < t_low:
        return max_asked
    uncertainty = (t_high - voice_score) / (t_high - t_low)
    extra = math.ceil(uncertainty * (max_asked - min_asked))
    return min(max_asked, min_asked + extra)
