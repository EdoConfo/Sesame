"""Tests for score fusion and the final decision of a verification."""

import math
from dataclasses import replace

import pytest

from sesame.domain.decision import (
    DecisionError,
    Evidence,
    FusionWeights,
    coercion_signalled,
    decide,
    fuse,
)
from sesame.domain.models import Outcome

WEIGHTS = FusionWeights(voice=0.5, answers=0.3, digits=0.2)
T_FINAL = 0.5
T_VOICE = 0.4
# A `t_voice` no voice score falls below: it turns the voice check off, to test the fusion alone.
NO_VOICE_CHECK = 0.0
SPOOF_THRESHOLD = 0.5
STRESS_THRESHOLD = 0.7

# A genuine, calm user who answered everything correctly: accepted with the default settings.
GENUINE = Evidence(
    voice=0.8,
    answers_ok=2,
    answers_asked=2,
    digits_ok=True,
    spoof=0.1,
    stress=0.2,
)


def _decide(evidence: Evidence) -> Outcome:
    """Decide with the default weights and thresholds.

    Args:
        evidence: The evidence to decide on.

    Returns:
        The outcome of the verification.
    """
    return decide(evidence, WEIGHTS, T_FINAL, T_VOICE, SPOOF_THRESHOLD, STRESS_THRESHOLD)


class TestEvidence:
    """Checks made when the evidence is built."""

    @pytest.mark.parametrize("field", ["voice", "spoof", "stress"])
    @pytest.mark.parametrize("bad", [-0.01, 1.01, math.nan, math.inf])
    def test_scores_outside_unit_interval_are_rejected(self, field: str, bad: float) -> None:
        """Every score must already be normalized to [0, 1]."""
        with pytest.raises(DecisionError, match=field):
            replace(GENUINE, **{field: bad})

    @pytest.mark.parametrize("asked", [0, -1])
    def test_no_question_asked_is_rejected(self, asked: int) -> None:
        """At least one question is always asked."""
        with pytest.raises(DecisionError, match="answers_asked"):
            replace(GENUINE, answers_ok=0, answers_asked=asked)

    @pytest.mark.parametrize("ok", [-1, 3])
    def test_answers_ok_outside_asked_range_is_rejected(self, ok: int) -> None:
        """More correct answers than questions, or a negative count, is refused."""
        with pytest.raises(DecisionError, match="answers_ok"):
            replace(GENUINE, answers_ok=ok, answers_asked=2)

    def test_answers_ratio(self) -> None:
        """The ratio is the share of asked questions answered correctly."""
        assert replace(GENUINE, answers_ok=2, answers_asked=3).answers_ratio == pytest.approx(2 / 3)

    def test_error_is_a_value_error(self) -> None:
        """Callers can catch the decision error as a `ValueError`."""
        with pytest.raises(ValueError, match="voice"):
            replace(GENUINE, voice=2.0)


class TestFusionWeights:
    """Checks made when the weights are built."""

    def test_weights_from_configuration_are_accepted(self) -> None:
        """Weights that sum to 1 only up to rounding are accepted."""
        # These weights sum to 0.9999999999999999 in floating point, so only the tolerance
        # lets them through; the first assertion keeps the test from becoming trivial.
        assert 0.2 + 0.7 + 0.1 != 1.0
        weights = FusionWeights(voice=0.2, answers=0.7, digits=0.1)
        assert weights.voice + weights.answers + weights.digits == pytest.approx(1.0)

    @pytest.mark.parametrize(
        ("voice", "answers", "digits"),
        [(0.5, 0.3, 0.3), (0.5, 0.3, 0.1), (0.0, 0.0, 0.0)],
    )
    def test_weights_not_summing_to_one_are_rejected(
        self, voice: float, answers: float, digits: float
    ) -> None:
        """The fused score must stay on the [0, 1] scale of `t_final`."""
        with pytest.raises(DecisionError, match="sum to 1"):
            FusionWeights(voice=voice, answers=answers, digits=digits)

    @pytest.mark.parametrize(
        ("voice", "answers", "digits"),
        [(-0.5, 1.0, 0.5), (1.5, -0.5, 0.0), (math.nan, 0.5, 0.5)],
    )
    def test_weights_outside_unit_interval_are_rejected(
        self, voice: float, answers: float, digits: float
    ) -> None:
        """A negative, too large or NaN weight is refused."""
        with pytest.raises(DecisionError, match="weight"):
            FusionWeights(voice=voice, answers=answers, digits=digits)


class TestFuse:
    """The weighted sum of the normalized scores."""

    def test_weighted_sum(self) -> None:
        """Each score contributes in proportion to its weight."""
        evidence = replace(GENUINE, voice=0.6, answers_ok=1, answers_asked=2)
        assert fuse(evidence, WEIGHTS) == pytest.approx(0.5 * 0.6 + 0.3 * 0.5 + 0.2 * 1.0)

    def test_wrong_digits_contribute_nothing(self) -> None:
        """Wrong digits count as a digit score of 0."""
        evidence = replace(GENUINE, voice=1.0, digits_ok=False)
        assert fuse(evidence, WEIGHTS) == pytest.approx(0.8)

    def test_perfect_and_worst_evidence_reach_the_ends(self) -> None:
        """The fused score spans exactly [0, 1]."""
        best = replace(GENUINE, voice=1.0)
        worst = replace(GENUINE, voice=0.0, answers_ok=0, digits_ok=False)
        assert fuse(best, WEIGHTS) == pytest.approx(1.0)
        assert fuse(worst, WEIGHTS) == 0.0

    def test_fused_score_never_exceeds_one(self) -> None:
        """Rounding in the weights cannot push the fused score past 1."""
        # These weights sum to 1.0000000000000002 in floating point, so with every score at 1
        # the raw weighted sum goes past 1 and only the clamp brings it back.
        assert 0.34 + 0.56 + 0.1 > 1.0
        weights = FusionWeights(voice=0.34, answers=0.56, digits=0.1)
        assert fuse(replace(GENUINE, voice=1.0, answers_ok=2, answers_asked=2), weights) == 1.0


class TestCoercionSignalled:
    """The signal a coerced user gives by answering every question wrongly."""

    @pytest.mark.parametrize(
        ("voice", "answers_ok", "expected"),
        [(T_VOICE, 0, True), (0.39, 0, False), (T_VOICE, 1, False), (1.0, 2, False)],
    )
    def test_needs_a_matching_voice_and_no_right_answer(
        self, voice: float, answers_ok: int, expected: bool
    ) -> None:
        """Only every answer wrong with a voice at or above `t_voice` is a signal."""
        evidence = replace(GENUINE, voice=voice, answers_ok=answers_ok)
        assert coercion_signalled(evidence, T_VOICE) is expected

    def test_invalid_threshold_is_rejected(self) -> None:
        """The voice threshold must be in [0, 1]."""
        with pytest.raises(DecisionError, match="t_voice"):
            coercion_signalled(GENUINE, 1.1)


class TestDecide:
    """The rules of the final decision, one branch at a time."""

    def test_genuine_calm_user_is_accepted(self) -> None:
        """All checks passed and no sign of coercion: accept."""
        assert _decide(GENUINE) is Outcome.ACCEPT

    def test_wrong_digits_reject(self) -> None:
        """Wrong digits reject even with a perfect voice and answers."""
        assert _decide(replace(GENUINE, voice=1.0, digits_ok=False)) is Outcome.REJECT

    def test_spoof_above_threshold_rejects(self) -> None:
        """A spoofed clip rejects even with a perfect voice and answers."""
        assert _decide(replace(GENUINE, voice=1.0, spoof=0.51)) is Outcome.REJECT

    def test_spoof_at_threshold_is_not_detected(self) -> None:
        """Only a spoof probability strictly above the threshold counts as detected."""
        assert _decide(replace(GENUINE, spoof=SPOOF_THRESHOLD)) is Outcome.ACCEPT

    def test_low_fused_score_rejects(self) -> None:
        """A fused score below `t_final` rejects."""
        evidence = replace(GENUINE, voice=T_VOICE, answers_ok=1, answers_asked=4)
        assert fuse(evidence, WEIGHTS) < T_FINAL
        assert _decide(evidence) is Outcome.REJECT

    def test_fused_score_at_t_final_is_accepted(self) -> None:
        """A fused score equal to `t_final` is enough."""
        evidence = replace(GENUINE, voice=0.0, answers_ok=1, answers_asked=1)
        assert fuse(evidence, WEIGHTS) == T_FINAL
        assert (
            decide(evidence, WEIGHTS, T_FINAL, NO_VOICE_CHECK, SPOOF_THRESHOLD, STRESS_THRESHOLD)
            is Outcome.ACCEPT
        )

    def test_weak_voice_rejects_with_every_answer_and_the_digits_right(self) -> None:
        """Stolen answers and right digits never make up for a voice below `t_voice`."""
        evidence = replace(GENUINE, voice=0.39)
        assert fuse(evidence, WEIGHTS) >= T_FINAL
        assert _decide(evidence) is Outcome.REJECT

    def test_voice_at_t_voice_is_accepted(self) -> None:
        """Only a voice score strictly below `t_voice` rejects."""
        assert _decide(replace(GENUINE, voice=T_VOICE)) is Outcome.ACCEPT

    def test_weak_voice_rejects_before_the_alarm(self) -> None:
        """A voice that does not match is rejected with every answer wrong, stressed or not."""
        evidence = replace(GENUINE, voice=0.39, answers_ok=0)
        assert _decide(evidence) is Outcome.REJECT
        assert _decide(replace(evidence, stress=1.0)) is Outcome.REJECT

    @pytest.mark.parametrize("asked", [2, 3])
    def test_matching_voice_with_every_answer_wrong_raises_alarm(self, asked: int) -> None:
        """Every answer wrong with a matching voice accepts with a silent alarm."""
        evidence = replace(GENUINE, answers_ok=0, answers_asked=asked)
        assert _decide(evidence) is Outcome.ALARM

    def test_every_answer_wrong_raises_alarm_below_t_final(self) -> None:
        """The alarm comes before the fused score, which wrong answers alone can sink."""
        evidence = replace(GENUINE, voice=T_VOICE, answers_ok=0)
        assert fuse(evidence, WEIGHTS) < T_FINAL
        assert _decide(evidence) is Outcome.ALARM

    @pytest.mark.parametrize(
        ("voice", "outcome"), [(0.8, Outcome.ACCEPT), (T_VOICE, Outcome.REJECT)]
    )
    def test_one_right_and_one_wrong_answer_is_decided_by_the_fused_score(
        self, voice: float, outcome: Outcome
    ) -> None:
        """One right answer rules out the coercion signal, whichever way the score falls."""
        # A higher threshold than the default one, so that the same answers fall on both sides.
        t_final = 0.6
        evidence = replace(GENUINE, voice=voice, answers_ok=1, answers_asked=2)
        assert (fuse(evidence, WEIGHTS) >= t_final) == (outcome is Outcome.ACCEPT)
        assert (
            decide(evidence, WEIGHTS, t_final, T_VOICE, SPOOF_THRESHOLD, STRESS_THRESHOLD)
            is outcome
        )

    def test_wrong_digits_reject_even_with_every_answer_wrong(self) -> None:
        """Wrong digits reject before the coercion signal is looked at."""
        assert _decide(replace(GENUINE, answers_ok=0, digits_ok=False)) is Outcome.REJECT

    def test_spoofed_clip_rejects_even_with_every_answer_wrong(self) -> None:
        """A spoofed clip rejects before the coercion signal is looked at."""
        assert _decide(replace(GENUINE, answers_ok=0, spoof=0.51)) is Outcome.REJECT

    def test_stress_above_threshold_raises_alarm(self) -> None:
        """Stress above the threshold accepts with a silent alarm."""
        assert _decide(replace(GENUINE, stress=0.71)) is Outcome.ALARM

    def test_stress_at_threshold_does_not_raise_alarm(self) -> None:
        """Only stress strictly above the threshold raises the alarm."""
        assert _decide(replace(GENUINE, stress=STRESS_THRESHOLD)) is Outcome.ACCEPT

    @pytest.mark.parametrize(
        "failing",
        [
            replace(GENUINE, digits_ok=False),
            replace(GENUINE, spoof=0.9),
            replace(GENUINE, voice=0.0, answers_ok=0),
            replace(GENUINE, voice=0.0),
            replace(GENUINE, voice=T_VOICE, answers_ok=1, answers_asked=4),
        ],
    )
    def test_rejection_wins_over_alarm(self, failing: Evidence) -> None:
        """Stress never lets in a verification that fails a check."""
        assert _decide(replace(failing, stress=1.0)) is Outcome.REJECT

    def test_alarm_is_only_the_outcome_value(self) -> None:
        """ALARM and ACCEPT are returned the same way, as a bare outcome."""
        accept = _decide(GENUINE)
        alarm = _decide(replace(GENUINE, answers_ok=0))
        assert type(accept) is type(alarm) is Outcome
        assert {accept, alarm} == {Outcome.ACCEPT, Outcome.ALARM}

    @pytest.mark.parametrize(
        ("t_final", "t_voice", "spoof_threshold", "stress_threshold"),
        [
            (-0.1, 0.4, 0.5, 0.7),
            (1.1, 0.4, 0.5, 0.7),
            (0.5, -0.1, 0.5, 0.7),
            (0.5, math.nan, 0.5, 0.7),
            (0.5, 1.1, 0.5, 0.7),
            (0.5, 0.4, math.nan, 0.7),
            (0.5, 0.4, 0.5, math.inf),
        ],
    )
    def test_invalid_thresholds_are_rejected(
        self, t_final: float, t_voice: float, spoof_threshold: float, stress_threshold: float
    ) -> None:
        """Thresholds must be in [0, 1], like the scores they are compared with."""
        with pytest.raises(DecisionError):
            decide(GENUINE, WEIGHTS, t_final, t_voice, spoof_threshold, stress_threshold)
