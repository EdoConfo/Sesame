"""Score fusion and the final decision of a verification.

The decision is taken only once, at the end of a verification, from everything the session
collected: the voice score, the answers, the digits, the anti-spoofing check and the stress
check. Hard checks come first (wrong digits or a spoofed clip reject at once), then the voice
score is compared with `t_voice` on its own. A voice that matches with every answer wrong raises
the silent alarm; otherwise the fused identity score is compared with `t_final`, and a verification
that would be accepted can still raise the alarm if the speaker sounds stressed.

Wrong answers are how a user signals coercion: the real user acting freely is very unlikely to
miss every question, while under threat it is easy to do on purpose, since a wrong answer sounds
like any other.

The silent alarm is designed to be invisible to an attacker: `decide` returns `Outcome.ALARM`
and nothing else, exactly as it returns `Outcome.ACCEPT`, so the only difference between the two
is the outcome value itself. Callers must treat both outcomes the same way in everything the user
or a coercer can observe (response, wording, timing) and use `ALARM` only to raise the alarm.
"""

import math
from dataclasses import dataclass

from sesame.domain.models import Outcome


class DecisionError(ValueError):
    """Raised when the evidence, the weights or the thresholds of the decision are invalid."""


# Tolerance on the sum of the weights, so that weights read from a configuration file such as
# 0.5, 0.3 and 0.2 are accepted despite floating point rounding.
_WEIGHT_SUM_TOLERANCE = 1e-9


def _require_unit_interval(value: float, name: str) -> None:
    """Reject a value outside [0, 1], NaN included.

    Args:
        value: The number to check.
        name: Name used in the error message.

    Raises:
        DecisionError: If `value` is not in [0, 1].
    """
    # Written as a positive test so that NaN, which fails every comparison, is rejected.
    if not 0.0 <= value <= 1.0:
        raise DecisionError(f"{name} must be in [0, 1], got {value}")


@dataclass(frozen=True, slots=True)
class Evidence:
    """Everything a verification collected, already normalized, for the final decision.

    Attributes:
        voice: Normalized identity score of the voice over the session, in [0, 1]; higher
            means more similar to the enrolled user.
        answers_ok: Number of answers whose content matched, in [0, `answers_asked`].
        answers_asked: Number of the user's assigned questions asked, decoys excluded, at
            least 1.
        digits_ok: True when the spoken digits matched the challenge within its time limit.
        spoof: Probability that the session was spoofed (replay or synthetic voice), in
            [0, 1]; the caller passes the highest value over all clips, so a single spoofed
            clip is enough.
        stress: Stress score of the session against the calm baseline, in [0, 1]; 0 is calm.
    """

    voice: float
    answers_ok: int
    answers_asked: int
    digits_ok: bool
    spoof: float
    stress: float

    def __post_init__(self) -> None:
        """Check the ranges of the scores and the answer counts.

        Raises:
            DecisionError: If a score is not in [0, 1], no question was asked, or more answers
                matched than were asked.
        """
        _require_unit_interval(self.voice, "voice")
        _require_unit_interval(self.spoof, "spoof")
        _require_unit_interval(self.stress, "stress")
        # At least one question is always asked: the name alone is too easy to record.
        if self.answers_asked < 1:
            raise DecisionError(f"answers_asked must be at least 1, got {self.answers_asked}")
        if not 0 <= self.answers_ok <= self.answers_asked:
            raise DecisionError(
                f"answers_ok must be in [0, {self.answers_asked}], got {self.answers_ok}"
            )

    @property
    def answers_ratio(self) -> float:
        """Share of the asked questions answered correctly, in [0, 1]."""
        return self.answers_ok / self.answers_asked


@dataclass(frozen=True, slots=True)
class FusionWeights:
    """Weights of the normalized scores in the fused identity score.

    Attributes:
        voice: Weight of the voice score, at least 0.
        answers: Weight of the share of correct answers, at least 0.
        digits: Weight of the digit check (1 if correct, 0 if not), at least 0.
    """

    voice: float
    answers: float
    digits: float

    def __post_init__(self) -> None:
        """Check that every weight is in [0, 1] and that they sum to 1.

        Summing to 1 keeps the fused score in [0, 1], on the same scale as `t_final`.

        Raises:
            DecisionError: If a weight is not in [0, 1] or the weights do not sum to 1.
        """
        _require_unit_interval(self.voice, "voice weight")
        _require_unit_interval(self.answers, "answers weight")
        _require_unit_interval(self.digits, "digits weight")
        total = self.voice + self.answers + self.digits
        if not math.isclose(total, 1.0, rel_tol=0.0, abs_tol=_WEIGHT_SUM_TOLERANCE):
            raise DecisionError(f"weights must sum to 1, got {total}")


def fuse(evidence: Evidence, weights: FusionWeights) -> float:
    """Fuse the normalized scores of a verification into one identity score.

    Weighted sum rule, as in Ross and Jain, "Information fusion in biometrics", Pattern
    Recognition Letters 24(13), 2003, section 4: the inputs are already normalized to [0, 1],
    so they can be combined directly.

    Args:
        evidence: The normalized evidence of the verification.
        weights: The weight of each score; they sum to 1.

    Returns:
        The fused identity score, in [0, 1]; higher means more likely the enrolled user.
    """
    digits_score = 1.0 if evidence.digits_ok else 0.0
    fused = (
        weights.voice * evidence.voice
        + weights.answers * evidence.answers_ratio
        + weights.digits * digits_score
    )
    # Weights that sum to 1 only within the tolerance can push the sum just past 1.
    return min(1.0, max(0.0, fused))


def coercion_signalled(evidence: Evidence, t_voice: float) -> bool:
    """Tell whether the user signalled coercion by answering every question wrongly.

    The signal counts only with a matching voice: an impostor who knows no answer also gets every
    question wrong, and must be rejected.

    Args:
        evidence: The normalized evidence of the verification.
        t_voice: Voice score at or above which the voice matches, in [0, 1].

    Returns:
        True if the voice matches and no answer to the user's assigned questions was right.

    Raises:
        DecisionError: If `t_voice` is not in [0, 1].
    """
    _require_unit_interval(t_voice, "t_voice")
    return evidence.voice >= t_voice and evidence.answers_ok == 0


def decide(
    evidence: Evidence,
    weights: FusionWeights,
    t_final: float,
    t_voice: float,
    spoof_threshold: float,
    stress_threshold: float,
) -> Outcome:
    """Take the final decision of a verification.

    The rules are applied in order:

    1. wrong digits, or `spoof` above `spoof_threshold`: `REJECT`;
    2. voice score below `t_voice`: `REJECT`;
    3. every answer wrong (`coercion_signalled`): `ALARM`;
    4. fused identity score below `t_final`: `REJECT`;
    5. `stress` above `stress_threshold`: `ALARM`;
    6. otherwise: `ACCEPT`.

    `ALARM` means "accept with a silent alarm". It is returned alone, with no reason attached, so
    it is indistinguishable from `ACCEPT` except through the outcome value: the caller must show
    the user exactly what it shows for `ACCEPT` and only raise the alarm in the background.

    Rule 1 rejects wrong digits before the scores are fused, so the fused score is always
    computed with a correct digit check: the digit weight works as a fixed offset and the fused
    score is never below `weights.digits`. `t_final` must therefore be calibrated on fused scores
    of verifications whose digits were correct.

    Args:
        evidence: The normalized evidence of the verification.
        weights: The weight of each score in the fused identity score; they sum to 1.
        t_final: Fused identity score needed to accept, in [0, 1].
        t_voice: Voice score needed to accept, checked on its own before the fusion, in [0, 1].
        spoof_threshold: Spoof probability above which the verification is rejected, in [0, 1].
            The anti-spoofing setting is a bona fide probability below which a clip is spoofed,
            so the caller passes `1 - settings.antispoof.threshold`, just as `evidence.spoof` is
            `1 - bona fide probability`.
        stress_threshold: Stress score above which the silent alarm is raised, in [0, 1].

    Returns:
        The outcome of the verification.

    Raises:
        DecisionError: If a threshold is not in [0, 1].
    """
    _require_unit_interval(t_final, "t_final")
    _require_unit_interval(t_voice, "t_voice")
    _require_unit_interval(spoof_threshold, "spoof_threshold")
    _require_unit_interval(stress_threshold, "stress_threshold")
    # Digits are fresh and single use, so wrong digits mean a replay or an attacker who could not
    # answer in time: no score can make up for them, and likewise for a spoofed clip.
    if not evidence.digits_ok or evidence.spoof > spoof_threshold:
        return Outcome.REJECT
    # In the weighted sum right answers and digits can carry a weak voice, so someone who stole
    # the answers could pass with a voice that is only vaguely similar: the voice must also
    # match on its own (README, Threat model, knowledge theft).
    if evidence.voice < t_voice:
        return Outcome.REJECT
    # Checked before the fusion: with no right answer the fused score may fall below `t_final`,
    # and a coerced user must seem to get in rather than be rejected in front of the coercer.
    if coercion_signalled(evidence, t_voice):
        return Outcome.ALARM
    if fuse(evidence, weights) < t_final:
        return Outcome.REJECT
    # Stress is only a supporting signal, so it raises the alarm only for a verification that
    # would be accepted: someone who fails a check and sounds stressed must still be rejected.
    if evidence.stress > stress_threshold:
        return Outcome.ALARM
    return Outcome.ACCEPT
