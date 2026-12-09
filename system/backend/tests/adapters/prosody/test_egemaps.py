"""Tests for the eGeMAPS stress detector: the contract suite plus its own behaviour.

openSMILE ships its own binary and needs no downloaded model, so these tests run by default.
"""

import math
import subprocess
import sys
from functools import cache

import pytest

from sesame.adapters.prosody.egemaps import (
    EGEMAPS_DETECTOR_NAME,
    LOUDNESS,
    NO_BASELINE_SCORE,
    PITCH,
    SCORED_FEATURES,
    EgemapsStressDetector,
)
from sesame.domain.models import AudioClip
from sesame.ports.prosody import StressDetector, StressDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, silence, tone
from tests.contracts.test_stress_detector import NOISE_SEED, TONE_HZ, StressDetectorContract

# Size of the eGeMAPSv02 functionals set (Eyben et al., 2016, section 4).
EGEMAPS_FEATURE_COUNT = 88
CLIP_S = 1.0
# A quieter take of the same tone, as a speaker who lowers their voice.
QUIET_AMPLITUDE = 0.05
# A tone a fifth above the reference, as a speaker whose pitch rises.
HIGH_TONE_HZ = 1.5 * TONE_HZ
# Rate browsers record at; openSMILE analyses it at its own rate.
BROWSER_RATE_HZ = 48000
# Tolerance on the measured pitch of a tone, in semitones.
PITCH_TOLERANCE_ST = 0.1
# Shorter than the frames openSMILE needs to measure anything.
TOO_SHORT_S = 0.05
# The eGeMAPS pitch scale: semitones above this reference (Eyben et al., 2016, section 3.1).
PITCH_REFERENCE_HZ = 27.5
SEMITONES_PER_OCTAVE = 12
# Library that only the constructor may load.
HEAVY_MODULES = ("opensmile",)


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


@cache
def _detector() -> EgemapsStressDetector:
    """Build the detector once for every test, since openSMILE takes a moment to start.

    Returns:
        The detector.
    """
    return EgemapsStressDetector()


def _semitones_above_reference(frequency_hz: float) -> float:
    """Convert a frequency to the pitch scale of eGeMAPS.

    Args:
        frequency_hz: Frequency, in Hz.

    Returns:
        Semitones above 27.5 Hz.
    """
    return SEMITONES_PER_OCTAVE * math.log2(frequency_hz / PITCH_REFERENCE_HZ)


class TestEgemapsStressDetector(StressDetectorContract):
    """The eGeMAPS detector passes the contract suite."""

    def make_adapter(self) -> StressDetector:
        """Build the eGeMAPS detector.

        Returns:
            The detector.
        """
        return _detector()


def test_import_does_not_load_opensmile() -> None:
    """Importing the module leaves openSMILE unloaded."""
    # A fresh interpreter, because the test session may already have loaded it.
    check = (
        "import sys\n"
        "import sesame.adapters.prosody.egemaps\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_name_is_the_feature_set() -> None:
    """The detector reports the name of its feature set."""
    assert _detector().name == EGEMAPS_DETECTOR_NAME


def test_features_are_the_egemaps_functionals() -> None:
    """Every eGeMAPS functional is returned, the scored ones included."""
    features = _detector().features(_clip(noise(CLIP_S, NOISE_SEED)))

    assert len(features) == EGEMAPS_FEATURE_COUNT
    assert set(SCORED_FEATURES) <= set(features)


def test_pitch_of_a_tone_is_its_frequency() -> None:
    """The pitch functional of a pure tone is the tone, in semitones above 27.5 Hz."""
    features = _detector().features(_clip(tone(TONE_HZ, CLIP_S)))

    assert math.isclose(
        features[PITCH], _semitones_above_reference(TONE_HZ), abs_tol=PITCH_TOLERANCE_ST
    )


def test_pitch_does_not_depend_on_the_sample_rate() -> None:
    """A tone recorded at the browser rate has the same pitch as at 16 kHz."""
    detector = _detector()

    low_rate = detector.features(_clip(tone(TONE_HZ, CLIP_S)))[PITCH]
    high_rate = detector.features(
        _clip(tone(TONE_HZ, CLIP_S, sample_rate=BROWSER_RATE_HZ), BROWSER_RATE_HZ)
    )[PITCH]

    assert math.isclose(low_rate, high_rate, abs_tol=PITCH_TOLERANCE_ST)


def test_quieter_tone_is_less_loud() -> None:
    """Lowering the amplitude lowers the loudness functional."""
    detector = _detector()

    loud = detector.features(_clip(tone(TONE_HZ, CLIP_S)))[LOUDNESS]
    quiet = detector.features(_clip(tone(TONE_HZ, CLIP_S, amplitude=QUIET_AMPLITUDE)))[LOUDNESS]

    assert quiet < loud


def test_own_features_score_zero() -> None:
    """A clip equal to its baseline scores exactly calm."""
    detector = _detector()
    clip = _clip(tone(TONE_HZ, CLIP_S))

    assert detector.score(clip, detector.features(clip)).value == 0.0


def test_no_baseline_scores_calm() -> None:
    """Without a baseline the clip is judged calm."""
    score = _detector().score(_clip(noise(CLIP_S, NOISE_SEED)), None)

    assert score.value == NO_BASELINE_SCORE


def test_score_grows_with_distance_from_the_baseline() -> None:
    """A higher tone departs from the baseline, and a higher and quieter one departs further."""
    detector = _detector()
    baseline = detector.features(_clip(tone(TONE_HZ, CLIP_S)))

    near = detector.score(_clip(tone(HIGH_TONE_HZ, CLIP_S)), baseline)
    far = detector.score(_clip(tone(HIGH_TONE_HZ, CLIP_S, amplitude=QUIET_AMPLITUDE)), baseline)

    assert 0.0 < near.value < far.value


def test_unscored_features_do_not_change_the_score() -> None:
    """Only pitch, jitter, shimmer, loudness and speech rate are compared with the baseline."""
    detector = _detector()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    features = detector.features(clip)
    baseline = {
        name: value if name in SCORED_FEATURES else value + 1.0 for name, value in features.items()
    }

    assert detector.score(clip, baseline).value == 0.0


def test_silent_clip_is_rejected() -> None:
    """Digital silence holds no speech to measure."""
    detector = _detector()
    clip = _clip(silence(CLIP_S))

    with pytest.raises(StressDetectorError):
        detector.features(clip)
    with pytest.raises(StressDetectorError):
        detector.score(clip, None)


def test_too_short_clip_is_rejected() -> None:
    """A clip shorter than the openSMILE frames cannot be measured."""
    with pytest.raises(StressDetectorError):
        _detector().features(_clip(tone(TONE_HZ, TOO_SHORT_S)))


@pytest.mark.parametrize("value", [math.nan, math.inf])
def test_baseline_with_a_non_finite_value_is_rejected(value: float) -> None:
    """A baseline value that is not a finite number cannot be compared."""
    detector = _detector()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    baseline = {**detector.features(clip), PITCH: value}

    with pytest.raises(StressDetectorError):
        detector.score(clip, baseline)
