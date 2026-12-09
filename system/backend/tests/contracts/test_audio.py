"""Contract suite for the audio ports.

Each class checks one port. An adapter runs the suite by subclassing the class in its own test
module and overriding `make_adapter`; the classes here are not collected on their own, since
they have no adapter to test. Every clip is synthetic and built with `tests.audio_fixtures`.
"""

import io
import wave

import numpy as np
import pytest

from sesame.domain.models import AudioClip
from sesame.ports.audio import AudioDecodeError, AudioDecoder, VoiceActivityDetector
from tests.audio_fixtures import (
    DEFAULT_SAMPLE_RATE_HZ,
    Samples,
    concat,
    noise,
    silence,
    speech_like,
    to_wav_bytes,
    tone,
)

# Decoders are checked on a tone in the middle of the speech band.
TONE_FREQ_HZ = 440.0
TONE_S = 1.0
# Detectors are checked on a speech-like sound: trained models reject a pure tone as non-speech.
SPEECH_S = 1.0
# Silence around the speech, longer than any trimming margin a detector is configured with.
PAUSE_S = 1.0
NOISE_SEED = 7

# Rates of files a browser or a recorder commonly produces, and rates a model may ask for.
SOURCE_RATES_HZ = [8000, 16000, 44100, 48000]
TARGET_RATES_HZ = [8000, 16000, 22050]

# A decoder may round the length to a whole sample at either rate.
DURATION_TOLERANCE_S = 0.002
# Detectors work on frames and smooth their decisions, so the stretch of speech they find may
# start or end a little before or after the tone.
SEGMENT_TOLERANCE_S = 0.25

INVALID_FILES = [b"", b"not an audio file", b"RIFF\x00\x00\x00\x00WAVE", bytes(range(256))]
NON_POSITIVE_RATES = [0, -16000]


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


def _stereo_wav_bytes(samples: Samples, sample_rate: int) -> bytes:
    """Encode the same samples on both channels of a 16-bit PCM WAV file.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate: Sampling rate, in Hz.

    Returns:
        The bytes of a complete two-channel WAV file.
    """
    mono = to_wav_bytes(samples, sample_rate)
    with wave.open(io.BytesIO(mono), "rb") as reader:
        frames = np.frombuffer(reader.readframes(reader.getnframes()), dtype="<i2")
        width = reader.getsampwidth()
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(2)
        writer.setsampwidth(width)
        writer.setframerate(sample_rate)
        writer.writeframes(np.repeat(frames, 2).astype("<i2").tobytes())
    return buffer.getvalue()


def _speech_between_pauses() -> AudioClip:
    """Build a clip with a speech-like sound between two pauses.

    Returns:
        Silence, then the speech-like sound, then silence again.
    """
    return _clip(concat(silence(PAUSE_S), speech_like(SPEECH_S), silence(PAUSE_S)))


class AudioDecoderContract:
    """Checks every `AudioDecoder` must pass."""

    def make_adapter(self) -> AudioDecoder:
        """Build the decoder under test; adapters override this method.

        Returns:
            The decoder.
        """
        raise NotImplementedError

    @pytest.mark.parametrize("source_rate", SOURCE_RATES_HZ)
    @pytest.mark.parametrize("target_rate", TARGET_RATES_HZ)
    def test_wav_decodes_to_the_requested_rate(self, source_rate: int, target_rate: int) -> None:
        """A mono WAV file comes out at the requested rate, with its duration kept."""
        data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S, source_rate), source_rate)

        clip = self.make_adapter().decode(data, target_rate)

        assert clip.sample_rate_hz == target_rate
        assert clip.duration_s == pytest.approx(TONE_S, abs=DURATION_TOLERANCE_S)

    def test_stereo_wav_is_mixed_down_to_mono(self) -> None:
        """A two-channel file gives one sample per frame, with the shared signal kept."""
        samples = tone(TONE_FREQ_HZ, TONE_S)
        data = _stereo_wav_bytes(samples, DEFAULT_SAMPLE_RATE_HZ)

        clip = self.make_adapter().decode(data, DEFAULT_SAMPLE_RATE_HZ)

        assert clip.duration_s == pytest.approx(TONE_S, abs=DURATION_TOLERANCE_S)
        decoded = np.array(clip.to_floats())
        assert np.max(np.abs(decoded)) == pytest.approx(np.max(np.abs(samples)), rel=0.05)

    def test_decoded_samples_follow_the_file(self) -> None:
        """At the file's own rate, the samples match it up to 16-bit rounding."""
        samples = noise(TONE_S, NOISE_SEED)

        clip = self.make_adapter().decode(to_wav_bytes(samples), DEFAULT_SAMPLE_RATE_HZ)

        assert np.allclose(clip.to_floats(), samples, atol=1e-3)

    def test_file_without_frames_gives_an_empty_clip(self) -> None:
        """A valid file with no audio gives an empty clip at the requested rate."""
        clip = self.make_adapter().decode(to_wav_bytes(silence(0.0)), DEFAULT_SAMPLE_RATE_HZ)

        assert clip.samples == b""
        assert clip.sample_rate_hz == DEFAULT_SAMPLE_RATE_HZ

    @pytest.mark.parametrize("data", INVALID_FILES)
    def test_invalid_bytes_raise(self, data: bytes) -> None:
        """Bytes that are not an audio file are rejected with `AudioDecodeError`."""
        with pytest.raises(AudioDecodeError):
            self.make_adapter().decode(data, DEFAULT_SAMPLE_RATE_HZ)

    @pytest.mark.parametrize("rate", NON_POSITIVE_RATES)
    def test_non_positive_rate_raises(self, rate: int) -> None:
        """A sample rate that is zero or negative is rejected with `AudioDecodeError`."""
        data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S))

        with pytest.raises(AudioDecodeError):
            self.make_adapter().decode(data, rate)


class VoiceActivityDetectorContract:
    """Checks every `VoiceActivityDetector` must pass."""

    def make_adapter(self) -> VoiceActivityDetector:
        """Build the detector under test; adapters override this method.

        Returns:
            The detector.
        """
        raise NotImplementedError

    def test_silence_has_no_segments(self) -> None:
        """A silent clip contains no speech."""
        assert list(self.make_adapter().speech_segments(_clip(silence(PAUSE_S)))) == []

    def test_empty_clip_has_no_segments(self) -> None:
        """An empty clip contains no speech."""
        assert list(self.make_adapter().speech_segments(_clip(silence(0.0)))) == []

    def test_speech_between_pauses_gives_one_segment_inside_the_clip(self) -> None:
        """One stretch is found, inside the clip and around the speech."""
        clip = _speech_between_pauses()

        segments = list(self.make_adapter().speech_segments(clip))

        assert len(segments) == 1
        start, end = segments[0]
        assert 0 <= start < end <= clip.duration_s
        assert start == pytest.approx(PAUSE_S, abs=SEGMENT_TOLERANCE_S)
        assert end == pytest.approx(PAUSE_S + SPEECH_S, abs=SEGMENT_TOLERANCE_S)

    def test_segments_are_sorted_and_disjoint(self) -> None:
        """Two bursts of speech separated by a long pause give sorted, disjoint segments."""
        clip = _clip(
            concat(
                silence(PAUSE_S),
                speech_like(SPEECH_S),
                silence(PAUSE_S),
                speech_like(SPEECH_S),
                silence(PAUSE_S),
            )
        )

        segments = list(self.make_adapter().speech_segments(clip))

        assert segments
        for start, end in segments:
            assert 0 <= start < end <= clip.duration_s
        for (_, previous_end), (next_start, _) in zip(segments, segments[1:], strict=False):
            assert previous_end <= next_start

    @pytest.mark.parametrize(
        "samples",
        [
            silence(PAUSE_S),
            silence(0.0),
            speech_like(SPEECH_S),
            concat(silence(PAUSE_S), speech_like(SPEECH_S), silence(PAUSE_S)),
            noise(SPEECH_S, NOISE_SEED),
        ],
        ids=["silence", "empty", "speech", "speech-between-pauses", "noise"],
    )
    def test_trim_never_makes_a_clip_longer(self, samples: Samples) -> None:
        """Trimming keeps the sample rate and never adds samples."""
        clip = _clip(samples)

        trimmed = self.make_adapter().trim(clip)

        assert trimmed.sample_rate_hz == clip.sample_rate_hz
        assert len(trimmed.samples) <= len(clip.samples)

    def test_trim_of_silence_is_empty(self) -> None:
        """A clip with no speech trims to no samples."""
        assert self.make_adapter().trim(_clip(silence(PAUSE_S))).samples == b""

    def test_trim_removes_the_pauses_around_speech(self) -> None:
        """Long pauses around speech are cut, and the speech is kept."""
        clip = _speech_between_pauses()

        trimmed = self.make_adapter().trim(clip)

        assert SPEECH_S - SEGMENT_TOLERANCE_S <= trimmed.duration_s < clip.duration_s
