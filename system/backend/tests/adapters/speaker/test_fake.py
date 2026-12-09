"""Tests for the fake speaker encoder: the contract suite plus its test-only behaviour."""

import math

import pytest

from sesame.adapters.speaker.fake import FAKE_ENCODER_NAME, FakeSpeakerEncoder
from sesame.domain.models import AudioClip
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, silence, tone
from tests.contracts.test_speaker_encoder import (
    CLIP_S,
    HIGH_TONE_HZ,
    MID_TONE_HZ,
    NOISE_SEED,
    SpeakerEncoderContract,
)

# Two different speakers should score well below one clip against itself.
DIFFERENT_SPEAKER_MAX_SCORE = 0.5
QUIET_AMPLITUDE = 0.05
# Rates of files a browser or a recorder commonly produces.
OTHER_RATES_HZ = [8000, 44100]


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


class TestFakeSpeakerEncoder(SpeakerEncoderContract):
    """The fake encoder passes the contract suite."""

    def make_adapter(self) -> SpeakerEncoder:
        """Build the fake encoder.

        Returns:
            The encoder.
        """
        return FakeSpeakerEncoder()


def test_name_is_the_fake_model() -> None:
    """Voiceprints of the fake are tagged with its own model name."""
    assert FakeSpeakerEncoder().name == FAKE_ENCODER_NAME


def test_same_clip_scores_one() -> None:
    """A voiceprint against itself reaches the maximum cosine similarity."""
    encoder = FakeSpeakerEncoder()
    voiceprint = encoder.embed(_clip(noise(CLIP_S, NOISE_SEED)))

    assert encoder.score(voiceprint, voiceprint) == pytest.approx(1.0)


def test_voiceprints_have_unit_length() -> None:
    """Each voiceprint is the square root of a distribution of power."""
    values = FakeSpeakerEncoder().embed(_clip(tone(MID_TONE_HZ, CLIP_S))).values

    assert all(0.0 <= value <= 1.0 for value in values)
    assert math.fsum(value * value for value in values) == pytest.approx(1.0)


def test_different_signals_score_low() -> None:
    """A middle tone and a high tone are told apart like two speakers."""
    encoder = FakeSpeakerEncoder()
    middle = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    high = encoder.embed(_clip(tone(HIGH_TONE_HZ, CLIP_S)))

    assert 0.0 <= encoder.score(middle, high) < DIFFERENT_SPEAKER_MAX_SCORE


def test_loudness_does_not_change_the_voiceprint() -> None:
    """A quieter take of the same signal scores as the same speaker."""
    encoder = FakeSpeakerEncoder()
    loud = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    quiet = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S, amplitude=QUIET_AMPLITUDE)))

    assert encoder.score(loud, quiet) == pytest.approx(1.0)


@pytest.mark.parametrize("rate", OTHER_RATES_HZ)
def test_sample_rate_does_not_change_the_voiceprint_much(rate: int) -> None:
    """The bands are fixed in hertz, so the same tone at another rate still matches."""
    encoder = FakeSpeakerEncoder()
    reference = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
    resampled = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S, rate), rate))

    assert encoder.score(reference, resampled) > DIFFERENT_SPEAKER_MAX_SCORE


def test_enroll_of_one_clip_equals_its_embedding() -> None:
    """Enrolling a single take gives the voiceprint of that take."""
    encoder = FakeSpeakerEncoder()
    clip = _clip(noise(CLIP_S, NOISE_SEED))

    assert encoder.enroll([clip]) == encoder.embed(clip)


def test_enroll_averages_the_takes() -> None:
    """The enrolled voiceprint is the component-wise mean of the takes."""
    encoder = FakeSpeakerEncoder()
    clips = [_clip(tone(MID_TONE_HZ, CLIP_S)), _clip(tone(HIGH_TONE_HZ, CLIP_S))]
    first, second = (encoder.embed(clip).values for clip in clips)

    enrolled = encoder.enroll(clips)

    assert enrolled.values == pytest.approx(
        [(a + b) / 2 for a, b in zip(first, second, strict=True)]
    )


def test_silent_clip_cannot_be_embedded() -> None:
    """Digital silence has no spectrum to describe."""
    with pytest.raises(SpeakerEncoderError, match="silent"):
        FakeSpeakerEncoder().embed(_clip(silence(CLIP_S)))
