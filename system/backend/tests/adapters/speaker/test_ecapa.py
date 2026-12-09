"""Tests for the ECAPA-TDNN speaker encoder: the contract suite plus its own behaviour.

The tests that need the pre-trained weights are marked `model`; they read them from the models
folder of the settings (`SESAME_MODELS_DIR`) and run with `uv run pytest -m model`.
"""

import math
import subprocess
import sys
from functools import cache
from pathlib import Path

import pytest

from sesame.adapters.speaker.ecapa import (
    ECAPA_ENCODER_NAME,
    EcapaModelMissingError,
    EcapaSpeakerEncoder,
)
from sesame.config import PathSettings, load_settings
from sesame.domain.models import AudioClip
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, tone
from tests.contracts.test_speaker_encoder import (
    CLIP_S,
    HIGH_TONE_HZ,
    MID_TONE_HZ,
    NOISE_SEED,
    SpeakerEncoderContract,
)

# Size of the embedding of spkrec-ecapa-voxceleb (Desplanques et al., 2020, section 3).
ECAPA_DIM = 192
UNIT_LENGTH_TOLERANCE = 1e-6
# Rate browsers record at; the encoder resamples it to the model rate.
BROWSER_RATE_HZ = 48000
# Libraries that only the constructor may load.
HEAVY_MODULES = ("torch", "speechbrain")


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
def _encoder() -> EcapaSpeakerEncoder:
    """Load the encoder once for every model test, since loading takes seconds.

    Returns:
        The encoder built from the models folder of the settings.
    """
    return EcapaSpeakerEncoder(load_settings().paths)


def test_import_does_not_load_heavy_libraries() -> None:
    """Importing the module leaves PyTorch and SpeechBrain unloaded."""
    # A fresh interpreter, because the test session may already have loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.speaker.ecapa\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_missing_model_folder_raises(tmp_path: Path) -> None:
    """Without downloaded weights the encoder says how to get them."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(EcapaModelMissingError, match="download_models.py"):
        EcapaSpeakerEncoder(paths)


def test_missing_model_is_a_speaker_encoder_error(tmp_path: Path) -> None:
    """Callers that handle the port error also handle a missing model."""
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)

    with pytest.raises(SpeakerEncoderError):
        EcapaSpeakerEncoder(paths)


@pytest.mark.model
class TestEcapaSpeakerEncoder(SpeakerEncoderContract):
    """The ECAPA-TDNN encoder passes the contract suite."""

    def make_adapter(self) -> SpeakerEncoder:
        """Return the encoder loaded from the models folder.

        Returns:
            The encoder.
        """
        return _encoder()


@pytest.mark.model
def test_name_is_the_ecapa_model() -> None:
    """Voiceprints are tagged with the name of the ECAPA-TDNN model."""
    assert _encoder().name == ECAPA_ENCODER_NAME


@pytest.mark.model
def test_voiceprint_has_192_unit_length_components() -> None:
    """A 16 kHz mono clip gives a 192-dimensional voiceprint of unit length."""
    values = _encoder().embed(_clip(noise(CLIP_S, NOISE_SEED))).values

    assert len(values) == ECAPA_DIM
    assert math.fsum(value * value for value in values) == pytest.approx(
        1.0, abs=UNIT_LENGTH_TOLERANCE
    )


@pytest.mark.model
def test_same_clip_scores_one() -> None:
    """The cosine similarity of a voiceprint with itself is 1."""
    encoder = _encoder()
    voiceprint = encoder.embed(_clip(noise(CLIP_S, NOISE_SEED)))

    assert encoder.score(voiceprint, voiceprint) == pytest.approx(1.0)


@pytest.mark.model
def test_score_is_a_cosine_similarity() -> None:
    """Scores of different clips stay in [-1, 1]."""
    encoder = _encoder()
    first = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    second = encoder.embed(_clip(noise(CLIP_S, NOISE_SEED)))

    assert -1.0 <= encoder.score(first, second) <= 1.0


@pytest.mark.model
def test_enroll_averages_the_unit_length_voiceprints() -> None:
    """The enrolled voiceprint is the mean of the normalized voiceprints of the takes."""
    encoder = _encoder()
    clips = [_clip(tone(MID_TONE_HZ, CLIP_S)), _clip(tone(HIGH_TONE_HZ, CLIP_S))]
    first, second = (encoder.embed(clip).values for clip in clips)

    enrolled = encoder.enroll(clips)

    assert enrolled.values == pytest.approx(
        [(a + b) / 2 for a, b in zip(first, second, strict=True)]
    )


@pytest.mark.model
def test_other_rates_are_resampled() -> None:
    """A clip recorded at a browser rate gives a voiceprint of the same dimension."""
    encoder = _encoder()
    voiceprint = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S, BROWSER_RATE_HZ), BROWSER_RATE_HZ))

    assert voiceprint.dim == ECAPA_DIM
