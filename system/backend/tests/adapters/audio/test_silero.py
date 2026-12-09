"""Tests for the Silero voice activity detector: the contract suite plus its own behaviour.

The tests that need the weights are marked `model`; they read them from the models folder of
the settings (`SESAME_MODELS_DIR`) and run with `uv run pytest -m model`.
"""

import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from sesame.adapters.audio.silero import (
    SileroModelMissingError,
    SileroVoiceActivityDetector,
)
from sesame.config import PathSettings, load_settings
from sesame.domain.models import AudioClip
from sesame.ports.audio import VoiceActivityDetector
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, silence, speech_like
from tests.contracts.test_audio import (
    PAUSE_S,
    SEGMENT_TOLERANCE_S,
    SPEECH_S,
    VoiceActivityDetectorContract,
)

# Libraries that only the constructor and the methods may load.
HEAVY_MODULES = ("torch", "silero_vad", "soxr")
# Rates of files a browser or a recorder commonly produces; the model works at 16 kHz.
OTHER_RATES_HZ = [8000, 44100, 48000]
# Shorter than one 32 ms chunk of the model.
TINY_CLIP_S = 0.01


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


def _speech_between_pauses(sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Build a clip with a speech-like sound between two pauses.

    Args:
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        Silence, then the speech-like sound, then silence again.
    """
    samples = concat(
        silence(PAUSE_S, sample_rate_hz),
        speech_like(SPEECH_S, sample_rate_hz),
        silence(PAUSE_S, sample_rate_hz),
    )
    return _clip(samples, sample_rate_hz)


def _margin_s() -> float:
    """Return the configured trimming margin.

    Returns:
        The margin, in seconds.
    """
    return load_settings().audio.vad_margin_s


@cache
def _detector() -> SileroVoiceActivityDetector:
    """Load the detector once for every model test.

    Returns:
        The detector built from the models folder of the settings, with the configured margin.
    """
    return SileroVoiceActivityDetector(load_settings().paths, _margin_s())


def test_import_does_not_load_heavy_libraries() -> None:
    """Importing the module leaves PyTorch, silero-vad and soxr unloaded."""
    # A fresh interpreter, because the test session may already have loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.audio.silero\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_missing_weights_raise(tmp_path: Path) -> None:
    """Without downloaded weights the detector says how to get them."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(SileroModelMissingError, match="download_models.py"):
        SileroVoiceActivityDetector(paths, _margin_s())


def test_negative_margin_is_rejected(tmp_path: Path) -> None:
    """A negative margin is a configuration error, reported before any model is loaded."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(ValueError, match="negative"):
        SileroVoiceActivityDetector(paths, -_margin_s())


@pytest.mark.model
class TestSileroVoiceActivityDetector(VoiceActivityDetectorContract):
    """The Silero detector passes the contract suite."""

    def make_adapter(self) -> VoiceActivityDetector:
        """Return the detector loaded from the models folder.

        Returns:
            The detector.
        """
        return _detector()


@pytest.mark.model
def test_trim_keeps_the_margin_around_speech() -> None:
    """The trimmed clip is the detected stretch plus the margin on each side."""
    clip = _speech_between_pauses()
    detector = _detector()
    ((start, end),) = detector.speech_segments(clip)

    trimmed = detector.trim(clip)

    assert trimmed.duration_s == pytest.approx(end - start + 2 * _margin_s(), abs=1e-3)


@pytest.mark.model
def test_trim_clips_the_margin_to_the_clip() -> None:
    """Speech that fills the clip gets no margin beyond its bounds."""
    clip = _clip(speech_like(SPEECH_S))

    trimmed = _detector().trim(clip)

    assert trimmed.duration_s <= clip.duration_s
    assert trimmed.duration_s >= SPEECH_S - SEGMENT_TOLERANCE_S


@pytest.mark.model
@pytest.mark.parametrize("rate", OTHER_RATES_HZ)
def test_other_rates_give_segments_in_seconds(rate: int) -> None:
    """Clips at other rates are resampled, and segments stay in seconds of the clip."""
    clip = _speech_between_pauses(rate)

    ((start, end),) = _detector().speech_segments(clip)
    trimmed = _detector().trim(clip)

    assert start == pytest.approx(PAUSE_S, abs=SEGMENT_TOLERANCE_S)
    assert end == pytest.approx(PAUSE_S + SPEECH_S, abs=SEGMENT_TOLERANCE_S)
    assert trimmed.sample_rate_hz == rate
    assert trimmed.duration_s < clip.duration_s


@pytest.mark.model
def test_same_clip_gives_the_same_segments() -> None:
    """The model state is reset for every clip, so repeated calls agree."""
    clip = _speech_between_pauses()
    detector = _detector()

    first = list(detector.speech_segments(clip))
    detector.speech_segments(_clip(speech_like(SPEECH_S)))

    assert list(detector.speech_segments(clip)) == first


@pytest.mark.model
def test_clip_shorter_than_one_chunk_is_handled() -> None:
    """A clip shorter than one model chunk gives sorted segments inside it and no error."""
    clip = _clip(speech_like(TINY_CLIP_S))

    segments = list(_detector().speech_segments(clip))

    for start, end in segments:
        assert 0 <= start < end <= clip.duration_s
    assert len(_detector().trim(clip).samples) <= len(clip.samples)
