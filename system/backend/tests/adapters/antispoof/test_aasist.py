"""Tests for the AASIST spoof detector: the contract suite plus its own behaviour.

The tests that need the pre-trained weights are marked `model`; they read them from the models
folder of the settings (`SESAME_MODELS_DIR`) and run with `uv run pytest -m model`.
"""

import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from sesame.adapters.antispoof.aasist import (
    AASIST_DETECTOR_NAME,
    AasistModelMissingError,
    AasistSpoofDetector,
    split_windows,
)
from sesame.config import PathSettings, load_settings
from sesame.domain.models import AudioClip
from sesame.ports.antispoof import SpoofDetector, SpoofDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, noise, tone
from tests.contracts.test_spoof_detector import NOISE_SEED, TONE_HZ, SpoofDetectorContract

# Libraries that only the constructor may load.
HEAVY_MODULES = ("torch", "numpy")
# Length of the model window in the reference configuration, in samples.
AASIST_WINDOW = 64600
WINDOW_S = AASIST_WINDOW / DEFAULT_SAMPLE_RATE_HZ
# A small window keeps the tests of the windowing readable.
SMALL_WINDOW = 4
# Rate browsers record at, which the detector must refuse rather than misjudge.
BROWSER_RATE_HZ = 48000
CLIP_S = 1.0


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
def _detector() -> AasistSpoofDetector:
    """Load the detector once for every model test.

    Returns:
        The detector built from the models folder of the settings.
    """
    settings = load_settings()
    return AasistSpoofDetector(settings.paths, settings.audio)


def test_import_does_not_load_heavy_libraries() -> None:
    """Importing the module leaves PyTorch and NumPy unloaded."""
    # A fresh interpreter, because the test session may already have loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.antispoof.aasist\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_missing_weights_raise(tmp_path: Path) -> None:
    """Without downloaded weights the detector says how to get them."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(AasistModelMissingError, match="download_models.py"):
        AasistSpoofDetector(paths, load_settings().audio)


def test_missing_weights_are_a_spoof_detector_error(tmp_path: Path) -> None:
    """Callers that handle the port error also handle missing weights."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(SpoofDetectorError):
        AasistSpoofDetector(paths, load_settings().audio)


def test_short_clip_is_tiled_into_one_window() -> None:
    """A clip shorter than the window is repeated until it fills it."""
    assert split_windows([1.0, 2.0, 3.0], SMALL_WINDOW) == [[1.0, 2.0, 3.0, 1.0]]


def test_exact_clip_is_one_window() -> None:
    """A clip of exactly the window length is kept as it is."""
    assert split_windows([1.0, 2.0, 3.0, 4.0], SMALL_WINDOW) == [[1.0, 2.0, 3.0, 4.0]]


def test_long_clip_is_cut_into_consecutive_windows() -> None:
    """A long clip is cut without overlap and its last partial window is tiled."""
    samples = [float(value) for value in range(1, 11)]

    assert split_windows(samples, SMALL_WINDOW) == [
        [1.0, 2.0, 3.0, 4.0],
        [5.0, 6.0, 7.0, 8.0],
        [9.0, 10.0, 9.0, 10.0],
    ]


@pytest.mark.model
class TestAasistSpoofDetector(SpoofDetectorContract):
    """The AASIST detector passes the contract suite."""

    def make_adapter(self) -> SpoofDetector:
        """Return the detector loaded from the models folder.

        Returns:
            The detector.
        """
        return _detector()


@pytest.mark.model
def test_name_is_the_aasist_model() -> None:
    """Scores are traced to the AASIST weights."""
    assert _detector().name == AASIST_DETECTOR_NAME


@pytest.mark.model
def test_clip_shorter_than_min_speech_is_rejected() -> None:
    """A clip shorter than `audio.min_speech_s` is not scored."""
    seconds = load_settings().audio.min_speech_s / 2

    with pytest.raises(SpoofDetectorError):
        _detector().score(_clip(tone(TONE_HZ, seconds)))


@pytest.mark.model
def test_other_rates_are_rejected() -> None:
    """A clip not at 16 kHz is rejected, since the detector never resamples."""
    clip = _clip(tone(TONE_HZ, CLIP_S, BROWSER_RATE_HZ), BROWSER_RATE_HZ)

    with pytest.raises(SpoofDetectorError):
        _detector().score(clip)


@pytest.mark.model
def test_long_clip_is_scored() -> None:
    """A clip longer than one window gets the mean probability of its windows."""
    detector = _detector()
    first = noise(WINDOW_S, NOISE_SEED)
    rest = tone(TONE_HZ, WINDOW_S / 2)

    whole = detector.score(_clip(concat(first, rest))).bonafide_prob
    parts = [detector.score(_clip(part)).bonafide_prob for part in (first, rest)]

    assert whole == pytest.approx(sum(parts) / len(parts))
