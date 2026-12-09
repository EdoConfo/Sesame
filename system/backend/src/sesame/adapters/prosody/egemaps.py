"""Real stress detector: openSMILE eGeMAPSv02 functionals compared with a calm baseline.

The features are the 88 functionals of the extended Geneva Minimalistic Acoustic Parameter Set
(Eyben et al., "The Geneva Minimalistic Acoustic Parameter Set (GeMAPS) for Voice Research and
Affective Computing", IEEE Transactions on Affective Computing, 2016), computed by openSMILE.
The stress score uses only five of them, the parameters that change most consistently when a
speaker is under stress: pitch, jitter, shimmer, loudness and speech rate. It is the mean
relative difference between the clip and the user's calm baseline on those five.

openSMILE ships its own binary and needs no downloaded model; it is imported only when the
detector is built, so importing this module costs nothing and the fakes keep working without it.
"""

import logging
import math
import warnings
from collections.abc import Mapping, Sequence
from typing import Any, cast

from sesame.domain.models import AudioClip, StressScore
from sesame.ports.prosody import StressDetectorError

logger = logging.getLogger(__name__)

EGEMAPS_DETECTOR_NAME = "egemaps-v02"

# eGeMAPS functionals the score compares with the baseline (Eyben et al., 2016, section 3).
# Pitch: mean F0 of the voiced frames, in semitones above 27.5 Hz (0 when nothing is voiced).
PITCH = "F0semitoneFrom27.5Hz_sma3nz_amean"
# Jitter: mean cycle-to-cycle variation of the pitch period, relative to the period.
JITTER = "jitterLocal_sma3nz_amean"
# Shimmer: mean cycle-to-cycle variation of the peak amplitude, in dB.
SHIMMER = "shimmerLocaldB_sma3nz_amean"
# Loudness: mean perceived loudness of all frames, on an auditory scale.
LOUDNESS = "loudness_sma3_amean"
# Speech rate: loudness peaks per second, the pseudo-syllable rate of eGeMAPS.
SPEECH_RATE = "loudnessPeaksPerSec"
SCORED_FEATURES = (PITCH, JITTER, SHIMMER, LOUDNESS, SPEECH_RATE)

# The pitch functional is in semitones above this reference (Eyben et al., 2016, section 3.1).
_PITCH_REFERENCE_HZ = 27.5
_SEMITONES_PER_OCTAVE = 12.0
# Without a baseline there is no calm voice of this user to compare with. Judging a clip against
# other people's voices would raise the alarm for every naturally high or loud voice, and stress
# is only a supporting signal, so the clip is judged calm.
NO_BASELINE_SCORE = 0.0


class EgemapsStressDetector:
    """Describes a clip by its eGeMAPS functionals and scores its departure from a baseline.

    Attributes:
        name: Name of the feature set, used in logs and evaluation results.
    """

    def __init__(self) -> None:
        """Build the openSMILE extractor for the eGeMAPSv02 functionals."""
        import opensmile  # pyright: ignore[reportMissingTypeStubs]

        self.name: str = EGEMAPS_DETECTOR_NAME
        self._smile: Any = opensmile.Smile(
            feature_set=opensmile.FeatureSet.eGeMAPSv02,
            feature_level=opensmile.FeatureLevel.Functionals,
        )
        self._feature_names: tuple[str, ...] = tuple(cast("list[str]", self._smile.feature_names))
        logger.info("Built the eGeMAPS stress detector.")

    def features(self, clip: AudioClip) -> Mapping[str, float]:
        """Compute the eGeMAPS functionals of a clip.

        Args:
            clip: Mono clip, at any sample rate; openSMILE analyses it at its own rate.

        Returns:
            The 88 eGeMAPSv02 functionals by their openSMILE names, all finite.

        Raises:
            StressDetectorError: If the clip is empty, holds only digital silence, or is too
                short for openSMILE to measure (about a tenth of a second).
        """
        samples = clip.to_floats()
        if not samples:
            raise StressDetectorError("Cannot measure the prosody of an empty clip.")
        if not any(samples):
            raise StressDetectorError("Cannot measure the prosody of a silent clip.")
        values = self._functionals(samples, clip.sample_rate_hz)
        if len(values) != len(self._feature_names) or not all(map(math.isfinite, values)):
            raise StressDetectorError("The clip is too short to measure its prosody.")
        return dict(zip(self._feature_names, values, strict=True))

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Score how far the pitch, jitter, shimmer, loudness and speech rate are from a baseline.

        Args:
            clip: Mono clip, at any sample rate.
            baseline: Per-feature mean of `features` over the user's calm clips, with exactly
                the names `features` returns, or ``None``.

        Returns:
            The mean over `SCORED_FEATURES` of the relative difference between the clip and the
            baseline, in [0, 1]: 0 when they are equal. Without a baseline, `NO_BASELINE_SCORE`.

        Raises:
            StressDetectorError: If the clip cannot be measured, or the baseline has other names
                than `features` returns or a value that is not finite.
        """
        features = self.features(clip)
        if baseline is None:
            return StressScore(value=NO_BASELINE_SCORE)
        self._check_baseline(baseline)
        differences = [
            _relative_difference(
                _comparable(name, features[name]), _comparable(name, baseline[name])
            )
            for name in SCORED_FEATURES
        ]
        # Clamped because the mean of values in [0, 1] can exceed 1 by a rounding error.
        return StressScore(value=min(math.fsum(differences) / len(differences), 1.0))

    def _functionals(self, samples: Sequence[float], sample_rate_hz: int) -> list[float]:
        """Run openSMILE on the samples of one clip.

        Args:
            samples: Mono samples, at least one.
            sample_rate_hz: Sampling rate of the samples, in Hz.

        Returns:
            The functionals in the order of the feature names; NaN where the clip is too short.
        """
        with warnings.catch_warnings():
            # openSMILE warns before filling a short clip with NaN, which `features` reports
            # as a `StressDetectorError` instead.
            warnings.simplefilter("ignore", UserWarning)
            frame = self._smile.process_signal(list(samples), sample_rate_hz)
        return [float(value) for value in cast("list[float]", frame.iloc[0].tolist())]

    def _check_baseline(self, baseline: Mapping[str, float]) -> None:
        """Check that a baseline can be compared with the features of this detector.

        Args:
            baseline: Feature values by name.

        Raises:
            StressDetectorError: If the names differ from the eGeMAPS functionals or a value is
                not finite.
        """
        if set(baseline) != set(self._feature_names):
            missing = sorted(set(self._feature_names) - set(baseline))
            unknown = sorted(set(baseline) - set(self._feature_names))
            raise StressDetectorError(
                f"Baseline features differ from eGeMAPS: missing {missing}, unknown {unknown}."
            )
        if not all(math.isfinite(value) for value in baseline.values()):
            raise StressDetectorError("Baseline features must all be finite.")


def _comparable(name: str, value: float) -> float:
    """Put a scored feature on a scale where relative differences are meaningful.

    Pitch is converted from semitones above 27.5 Hz to Hz: the semitone scale starts at an
    arbitrary reference, so a relative difference on it would depend on that reference, while
    on Hz it measures the ratio between the two pitches. A pitch of 0, which eGeMAPS uses when
    no frame is voiced, stays 0. The other features already start from a true zero.

    Args:
        name: Name of the feature, one of `SCORED_FEATURES`.
        value: Its value as eGeMAPS returns it.

    Returns:
        The value to compare.
    """
    if name != PITCH or value == 0.0:
        return value
    return _PITCH_REFERENCE_HZ * 2.0 ** (value / _SEMITONES_PER_OCTAVE)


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
