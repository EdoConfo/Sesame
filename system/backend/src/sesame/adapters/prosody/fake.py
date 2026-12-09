"""Fake stress detector for tests: loudness and zero-crossing rate compared with a baseline.

FOR TESTS ONLY. The features are the root mean square energy of the clip and its zero-crossing
rate, two crude stand-ins for loudness and pitch, and the score is how far they are from the
baseline. It exists so that services and API tests run offline, with no model and no
randomness; real voices always go through the real adapters.
"""

import math
from collections.abc import Mapping, Sequence

from sesame.domain.models import AudioClip, StressScore
from sesame.ports.prosody import StressDetectorError

FAKE_DETECTOR_NAME = "fake-energy-zcr"
RMS_ENERGY = "rms_energy"
ZERO_CROSSING_RATE = "zero_crossing_rate"
FEATURE_NAMES = (RMS_ENERGY, ZERO_CROSSING_RATE)
# Without a baseline there is nothing to depart from, so the clip is judged calm: tests that do
# not care about stress are never stopped by the silent alarm.
NO_BASELINE_SCORE = 0.0


class FakeStressDetector:
    """Describes a clip by its loudness and zero-crossing rate and compares them with a baseline.

    Attributes:
        name: Name of the fake detector, used in logs and evaluation results.
    """

    def __init__(self) -> None:
        """Build the detector."""
        self.name: str = FAKE_DETECTOR_NAME

    def features(self, clip: AudioClip) -> Mapping[str, float]:
        """Measure the energy and zero-crossing rate of a clip.

        Args:
            clip: Mono clip, at any sample rate.

        Returns:
            The root mean square of the samples under `RMS_ENERGY`, in [0, 1] for samples in
            [-1, 1], and the share of consecutive sample pairs that change sign under
            `ZERO_CROSSING_RATE`, in [0, 1].

        Raises:
            StressDetectorError: If the clip is empty or holds only digital silence.
        """
        samples = clip.to_floats()
        if not samples:
            raise StressDetectorError("Cannot measure the prosody of an empty clip.")
        if not any(samples):
            raise StressDetectorError("Cannot measure the prosody of a silent clip.")
        return {
            RMS_ENERGY: _rms(samples),
            ZERO_CROSSING_RATE: _zero_crossing_rate(samples),
        }

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Score how far the features of a clip are from the baseline.

        Args:
            clip: Mono clip, at any sample rate.
            baseline: Features of the user's calm clips, with exactly the names in
                `FEATURE_NAMES`, or ``None``.

        Returns:
            The mean relative difference between the clip's features and the baseline, in
            [0, 1]: 0 when they are equal. Without a baseline, `NO_BASELINE_SCORE`.

        Raises:
            StressDetectorError: If the clip is empty or silent, or the baseline has other
                names than `FEATURE_NAMES` or a value that is not finite.
        """
        features = self.features(clip)
        if baseline is None:
            return StressScore(value=NO_BASELINE_SCORE)
        _check_baseline(baseline)
        differences = [
            _relative_difference(features[name], baseline[name]) for name in FEATURE_NAMES
        ]
        # Clamped because the mean of values in [0, 1] can exceed 1 by a rounding error.
        return StressScore(value=min(math.fsum(differences) / len(differences), 1.0))


def _rms(samples: Sequence[float]) -> float:
    """Return the root mean square of a signal.

    Args:
        samples: Mono samples, at least one.

    Returns:
        The root mean square, not negative.
    """
    return math.sqrt(math.fsum(sample * sample for sample in samples) / len(samples))


def _zero_crossing_rate(samples: Sequence[float]) -> float:
    """Return the share of consecutive sample pairs whose signs differ.

    Args:
        samples: Mono samples, at least one.

    Returns:
        The rate, in [0, 1]; 0 for a single sample, which has no pair to compare.
    """
    if len(samples) < 2:
        return 0.0
    # Zero counts as positive, so a signal touching zero is not counted as crossing twice.
    crossings = sum(
        (previous >= 0.0) != (current >= 0.0)
        for previous, current in zip(samples, samples[1:], strict=False)
    )
    return crossings / (len(samples) - 1)


def _check_baseline(baseline: Mapping[str, float]) -> None:
    """Check that a baseline can be compared with the features of this detector.

    Args:
        baseline: Feature values by name.

    Raises:
        StressDetectorError: If the names differ from `FEATURE_NAMES` or a value is not finite.
    """
    if set(baseline) != set(FEATURE_NAMES):
        raise StressDetectorError(
            f"Baseline features {sorted(baseline)} differ from {sorted(FEATURE_NAMES)}."
        )
    if not all(math.isfinite(value) for value in baseline.values()):
        raise StressDetectorError("Baseline features must all be finite.")


def _relative_difference(value: float, reference: float) -> float:
    """Return how far a value is from a reference, relative to their sizes.

    Args:
        value: Feature of the clip being scored.
        reference: The same feature in the baseline.

    Returns:
        ``|value - reference| / (|value| + |reference|)``, in [0, 1] by the triangle
        inequality, so features on very different scales weigh the same; 0 when both are 0.
    """
    scale = abs(value) + abs(reference)
    if scale == 0.0:
        return 0.0
    return abs(value - reference) / scale
