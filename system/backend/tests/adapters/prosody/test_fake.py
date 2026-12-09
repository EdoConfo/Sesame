"""Tests for the fake stress detector: the contract suite plus its test-only behaviour."""

import math

import pytest

from sesame.adapters.prosody.fake import (
    FAKE_DETECTOR_NAME,
    FEATURE_NAMES,
    NO_BASELINE_SCORE,
    RMS_ENERGY,
    ZERO_CROSSING_RATE,
    FakeStressDetector,
)
from sesame.domain.models import AudioClip
from sesame.ports.prosody import StressDetector, StressDetectorError
from tests.audio_fixtures import (
    DEFAULT_AMPLITUDE,
    DEFAULT_SAMPLE_RATE_HZ,
    Samples,
    noise,
    silence,
    tone,
)
from tests.contracts.test_stress_detector import NOISE_SEED, TONE_HZ, StressDetectorContract

CLIP_S = 1.0
# A quieter take of the same tone, as a speaker who lowers their voice.
QUIET_AMPLITUDE = 0.1
# A tone an octave above the reference, which crosses zero twice as often.
HIGH_TONE_HZ = 2 * TONE_HZ
# Tolerance on measured features of a sampled sine, whose last period is cut short.
FEATURE_TOLERANCE = 1e-3


def _clip(samples: Samples) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


class TestFakeStressDetector(StressDetectorContract):
    """The fake detector passes the contract suite."""

    def make_adapter(self) -> StressDetector:
        """Build the fake.

        Returns:
            The detector.
        """
        return FakeStressDetector()


def test_name_is_the_fake_model() -> None:
    """The fake reports its own name."""
    assert FakeStressDetector().name == FAKE_DETECTOR_NAME


def test_features_are_energy_and_zero_crossing_rate() -> None:
    """The fake returns exactly its two features."""
    features = FakeStressDetector().features(_clip(noise(CLIP_S, NOISE_SEED)))

    assert set(features) == set(FEATURE_NAMES)


def test_energy_of_a_tone_is_its_rms() -> None:
    """The energy of a sine is its amplitude divided by the square root of two."""
    features = FakeStressDetector().features(_clip(tone(TONE_HZ, CLIP_S)))

    assert math.isclose(
        features[RMS_ENERGY], DEFAULT_AMPLITUDE / math.sqrt(2), abs_tol=FEATURE_TOLERANCE
    )


def test_zero_crossing_rate_of_a_tone_is_twice_its_frequency() -> None:
    """A sine crosses zero twice per period."""
    features = FakeStressDetector().features(_clip(tone(TONE_HZ, CLIP_S)))

    expected = 2 * TONE_HZ / DEFAULT_SAMPLE_RATE_HZ
    assert math.isclose(features[ZERO_CROSSING_RATE], expected, abs_tol=FEATURE_TOLERANCE)


def test_noise_crosses_zero_more_often_than_a_tone() -> None:
    """White noise changes sign far more often than a tone in the speech band."""
    detector = FakeStressDetector()

    tone_rate = detector.features(_clip(tone(TONE_HZ, CLIP_S)))[ZERO_CROSSING_RATE]
    noise_rate = detector.features(_clip(noise(CLIP_S, NOISE_SEED)))[ZERO_CROSSING_RATE]

    assert noise_rate > tone_rate


def test_own_features_score_zero() -> None:
    """A clip equal to its baseline scores exactly calm."""
    detector = FakeStressDetector()
    clip = _clip(noise(CLIP_S, NOISE_SEED))

    assert detector.score(clip, detector.features(clip)).value == 0.0


def test_no_baseline_scores_calm() -> None:
    """Without a baseline the fake judges every clip calm."""
    score = FakeStressDetector().score(_clip(noise(CLIP_S, NOISE_SEED)), None)

    assert score.value == NO_BASELINE_SCORE


def test_score_grows_with_distance_from_the_baseline() -> None:
    """A clip further from the baseline scores higher than a closer one."""
    detector = FakeStressDetector()
    baseline = detector.features(_clip(tone(TONE_HZ, CLIP_S)))

    near = detector.score(_clip(tone(HIGH_TONE_HZ, CLIP_S)), baseline)
    far = detector.score(_clip(tone(HIGH_TONE_HZ, CLIP_S, amplitude=QUIET_AMPLITUDE)), baseline)

    assert 0.0 < near.value < far.value


def test_score_is_the_mean_relative_difference() -> None:
    """Each feature contributes its relative difference from the baseline, averaged."""
    detector = FakeStressDetector()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    features = detector.features(clip)
    # Doubling the energy gives a relative difference of 1/3 on that feature alone.
    baseline = {
        RMS_ENERGY: 2 * features[RMS_ENERGY],
        ZERO_CROSSING_RATE: features[ZERO_CROSSING_RATE],
    }

    assert math.isclose(detector.score(clip, baseline).value, (1 / 3) / len(FEATURE_NAMES))


def test_zero_baseline_and_zero_feature_do_not_differ() -> None:
    """A feature that is 0 in both the clip and the baseline adds nothing to the score."""
    detector = FakeStressDetector()
    clip = _clip(tone(TONE_HZ, 2 / DEFAULT_SAMPLE_RATE_HZ))
    features = detector.features(clip)

    assert features[ZERO_CROSSING_RATE] == 0.0
    assert detector.score(clip, features).value == 0.0


def test_single_sample_is_analysed() -> None:
    """The fake analyses any clip that is not empty or silent, with no crossing to count."""
    clip = _clip(noise(1 / DEFAULT_SAMPLE_RATE_HZ, NOISE_SEED))

    assert FakeStressDetector().features(clip)[ZERO_CROSSING_RATE] == 0.0


def test_silent_clip_is_rejected() -> None:
    """Digital silence holds no speech to measure."""
    detector = FakeStressDetector()
    clip = _clip(silence(CLIP_S))

    with pytest.raises(StressDetectorError):
        detector.features(clip)
    with pytest.raises(StressDetectorError):
        detector.score(clip, None)


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_baseline_with_a_non_finite_value_is_rejected(value: float) -> None:
    """A baseline value that is not a finite number cannot be compared."""
    detector = FakeStressDetector()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    baseline = {**detector.features(clip), RMS_ENERGY: value}

    with pytest.raises(StressDetectorError):
        detector.score(clip, baseline)
