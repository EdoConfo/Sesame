"""Tests for the fake audio adapters: the contract suite plus their test-only behaviour."""

import io
import wave

import numpy as np
import pytest

from sesame.adapters.audio.fake import FakeAudioDecoder, FakeVoiceActivityDetector
from sesame.config import load_settings
from sesame.domain.models import AudioClip
from sesame.ports.audio import AudioDecodeError, AudioDecoder, VoiceActivityDetector
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, concat, silence, to_wav_bytes, tone
from tests.contracts.test_audio import (
    PAUSE_S,
    TONE_FREQ_HZ,
    TONE_S,
    AudioDecoderContract,
    VoiceActivityDetectorContract,
)

# Sample widths of PCM WAV files the fake decoder reads, in bytes.
PCM_WIDTHS = [1, 2, 3, 4]
# A pause shorter than twice the configured margin, so the widened stretches overlap.
SHORT_PAUSE_S = 0.1


def _margin_s() -> float:
    """Return the configured trimming margin.

    Returns:
        The margin, in seconds.
    """
    return load_settings().audio.vad_margin_s


def _clip(samples: np.ndarray) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


def _wav_with_width(samples: np.ndarray, width: int) -> bytes:
    """Encode samples as a mono PCM WAV file with the given sample width.

    Args:
        samples: Mono samples in [-1, 1].
        width: Size of one sample, in bytes, from 1 to 4.

    Returns:
        The bytes of a complete WAV file.
    """
    bits = width * 8
    scale = (1 << (bits - 1)) - 1
    values = np.round(np.clip(samples, -1.0, 1.0) * scale).astype(np.int64)
    if width == 1:
        frames = (values + 128).astype(np.uint8).tobytes()
    else:
        frames = b"".join(int(value).to_bytes(width, "little", signed=True) for value in values)
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(width)
        writer.setframerate(DEFAULT_SAMPLE_RATE_HZ)
        writer.writeframes(frames)
    return buffer.getvalue()


class TestFakeAudioDecoder(AudioDecoderContract):
    """The fake decoder passes the contract suite."""

    def make_adapter(self) -> AudioDecoder:
        """Build the fake decoder.

        Returns:
            The decoder.
        """
        return FakeAudioDecoder()


class TestFakeVoiceActivityDetector(VoiceActivityDetectorContract):
    """The fake detector passes the contract suite."""

    def make_adapter(self) -> VoiceActivityDetector:
        """Build the fake detector with the configured margin.

        Returns:
            The detector.
        """
        return FakeVoiceActivityDetector(_margin_s())


@pytest.mark.parametrize("width", PCM_WIDTHS)
def test_decoder_reads_every_pcm_width(width: int) -> None:
    """Files with 8, 16, 24 and 32-bit samples decode to the same signal."""
    samples = tone(TONE_FREQ_HZ, TONE_S)

    clip = FakeAudioDecoder().decode(_wav_with_width(samples, width), DEFAULT_SAMPLE_RATE_HZ)

    # An 8-bit sample is only accurate to one step of 1/128.
    assert np.allclose(clip.to_floats(), samples, atol=1 / 64)


def test_decoder_is_deterministic() -> None:
    """Decoding the same bytes twice gives the same clip."""
    data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S))
    decoder = FakeAudioDecoder()

    assert decoder.decode(data, 8000) == decoder.decode(data, 8000)


def test_decoder_keeps_whole_frames_of_a_truncated_file() -> None:
    """A file cut in the middle of a sample still decodes its whole samples."""
    data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S))

    clip = FakeAudioDecoder().decode(data[:-1], DEFAULT_SAMPLE_RATE_HZ)

    assert clip.duration_s < TONE_S


def test_decoder_rejects_compressed_wav() -> None:
    """A WAV file that is not integer PCM is rejected, not misread."""
    data = bytearray(to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S)))
    # The format tag follows the "fmt " chunk header; 3 marks IEEE float samples.
    tag = data.index(b"fmt ") + 8
    data[tag : tag + 2] = (3).to_bytes(2, "little")

    with pytest.raises(AudioDecodeError):
        FakeAudioDecoder().decode(bytes(data), DEFAULT_SAMPLE_RATE_HZ)


def test_detector_finds_the_tone_exactly() -> None:
    """With frame-aligned boundaries the segment matches the tone to the sample."""
    clip = _clip(concat(silence(PAUSE_S), tone(TONE_FREQ_HZ, TONE_S), silence(PAUSE_S)))

    segments = FakeVoiceActivityDetector(_margin_s()).speech_segments(clip)

    assert list(segments) == [(PAUSE_S, PAUSE_S + TONE_S)]


def test_trim_keeps_the_margin_around_the_tone() -> None:
    """The trimmed clip is the tone plus the margin on each side."""
    margin = _margin_s()
    clip = _clip(concat(silence(PAUSE_S), tone(TONE_FREQ_HZ, TONE_S), silence(PAUSE_S)))

    trimmed = FakeVoiceActivityDetector(margin).trim(clip)

    assert trimmed.duration_s == pytest.approx(TONE_S + 2 * margin)


def test_trim_clips_the_margin_to_the_clip() -> None:
    """Speech at the edges of the clip gets no margin beyond them."""
    clip = _clip(tone(TONE_FREQ_HZ, TONE_S))

    assert FakeVoiceActivityDetector(_margin_s()).trim(clip) == clip


def test_trim_merges_stretches_whose_margins_overlap() -> None:
    """Two tones separated by a short pause are kept once, pause included."""
    clip = _clip(
        concat(
            silence(PAUSE_S),
            tone(TONE_FREQ_HZ, TONE_S),
            silence(SHORT_PAUSE_S),
            tone(TONE_FREQ_HZ, TONE_S),
            silence(PAUSE_S),
        )
    )
    detector = FakeVoiceActivityDetector(_margin_s())

    trimmed = detector.trim(clip)

    assert len(detector.speech_segments(clip)) == 2
    assert trimmed.duration_s == pytest.approx(2 * TONE_S + SHORT_PAUSE_S + 2 * _margin_s())


def test_negative_margin_is_rejected() -> None:
    """A negative margin is a configuration error."""
    with pytest.raises(ValueError, match="negative"):
        FakeVoiceActivityDetector(-_margin_s())
