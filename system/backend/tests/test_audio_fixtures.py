"""Tests for the synthetic audio generator used by the other tests."""

import io
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest

from tests.audio_fixtures import (
    DEFAULT_SAMPLE_RATE_HZ,
    AudioFixtureError,
    concat,
    noise,
    silence,
    speech_like,
    to_wav_bytes,
    tone,
)

AUDIO_SUFFIXES: frozenset[str] = frozenset(
    {".wav", ".flac", ".mp3", ".m4a", ".ogg", ".webm", ".opus"}
)


def _read_wav(data: bytes) -> tuple[int, int, int, np.ndarray]:
    """Decode WAV bytes into channels, sample width, rate and int16 samples."""
    with wave.open(io.BytesIO(data), "rb") as reader:
        frames = reader.readframes(reader.getnframes())
        return (
            reader.getnchannels(),
            reader.getsampwidth(),
            reader.getframerate(),
            np.frombuffer(frames, dtype="<i2"),
        )


def test_tone_has_expected_length_and_frequency() -> None:
    """A tone has one sample per tick of the rate and its peak at the requested frequency."""
    clip = tone(440.0, 0.5)
    assert clip.dtype == np.float32
    assert clip.shape == (DEFAULT_SAMPLE_RATE_HZ // 2,)
    spectrum = np.abs(np.fft.rfft(clip))
    peak_hz = np.argmax(spectrum) * DEFAULT_SAMPLE_RATE_HZ / clip.size
    assert peak_hz == pytest.approx(440.0, abs=2.0)


def test_tone_respects_sample_rate_and_amplitude() -> None:
    """A tone at another rate has the matching length and never exceeds its amplitude."""
    clip = tone(1000.0, 0.25, sample_rate=8000, amplitude=0.2)
    assert clip.size == 2000
    assert np.max(np.abs(clip)) <= 0.2 + 1e-6


def test_noise_is_identical_for_the_same_seed() -> None:
    """The same seed always gives the same samples."""
    np.testing.assert_array_equal(noise(1.0, seed=7), noise(1.0, seed=7))


def test_noise_differs_for_different_seeds() -> None:
    """Different seeds give different samples."""
    assert not np.array_equal(noise(1.0, seed=1), noise(1.0, seed=2))


def test_noise_stays_within_amplitude() -> None:
    """Noise samples stay inside the requested amplitude and are not silent."""
    clip = noise(1.0, seed=3, amplitude=0.3)
    assert clip.dtype == np.float32
    assert clip.size == DEFAULT_SAMPLE_RATE_HZ
    assert np.max(np.abs(clip)) <= 0.3
    assert np.std(clip) > 0


def test_speech_like_is_identical_for_the_same_arguments() -> None:
    """The same arguments always give the same samples."""
    np.testing.assert_array_equal(speech_like(1.0), speech_like(1.0))


@pytest.mark.parametrize(
    ("seconds", "sample_rate"),
    [(1.0, DEFAULT_SAMPLE_RATE_HZ), (0.3, 8000), (0.25, 22050), (0.0, DEFAULT_SAMPLE_RATE_HZ)],
)
def test_speech_like_has_expected_length(seconds: float, sample_rate: int) -> None:
    """A speech-like clip has one sample per tick of the rate, and none for zero seconds."""
    clip = speech_like(seconds, sample_rate=sample_rate)
    assert clip.dtype == np.float32
    assert clip.size == round(seconds * sample_rate)


@pytest.mark.parametrize("amplitude", [0.2, 0.5, 1.0])
def test_speech_like_peak_equals_amplitude(amplitude: float) -> None:
    """The loudest sample of a speech-like clip reaches exactly the requested amplitude."""
    clip = speech_like(1.0, amplitude=amplitude)
    assert float(np.max(np.abs(clip))) == pytest.approx(amplitude, rel=1e-6)


def test_silence_is_all_zeros() -> None:
    """Silence is made only of zeros."""
    clip = silence(0.1)
    assert clip.dtype == np.float32
    assert clip.size == DEFAULT_SAMPLE_RATE_HZ // 10
    assert not np.any(clip)


def test_concat_joins_clips_in_order() -> None:
    """Concatenation keeps the order and the total length of the clips."""
    first = tone(440.0, 0.1)
    second = silence(0.2)
    joined = concat(first, second)
    assert joined.dtype == np.float32
    assert joined.size == first.size + second.size
    np.testing.assert_array_equal(joined[: first.size], first)
    assert not np.any(joined[first.size :])


def test_concat_of_nothing_is_empty() -> None:
    """Concatenating no clips gives an empty clip."""
    assert concat().size == 0


def test_to_wav_bytes_round_trip() -> None:
    """WAV bytes decode to mono 16-bit samples at the given rate, matching the input."""
    clip = tone(440.0, 0.2, sample_rate=22050)
    channels, width, rate, pcm = _read_wav(to_wav_bytes(clip, 22050))
    assert (channels, width, rate) == (1, 2, 22050)
    assert pcm.size == clip.size
    np.testing.assert_allclose(pcm / 32767, clip, atol=1 / 32767)


def test_to_wav_bytes_clips_out_of_range_samples() -> None:
    """Samples outside [-1, 1] are clipped instead of wrapping around."""
    clip = np.array([2.0, -2.0, 0.0], dtype=np.float32)
    _, _, _, pcm = _read_wav(to_wav_bytes(clip))
    assert pcm.tolist() == [32767, -32767, 0]


def test_to_wav_bytes_is_deterministic() -> None:
    """The same samples always give the same bytes."""
    assert to_wav_bytes(noise(0.1, seed=5)) == to_wav_bytes(noise(0.1, seed=5))


@pytest.mark.parametrize(
    "make",
    [
        lambda: tone(440.0, -1.0),
        lambda: tone(0.0, 1.0),
        lambda: tone(9000.0, 1.0),
        lambda: tone(440.0, 1.0, amplitude=1.5),
        lambda: noise(1.0, seed=0, sample_rate=0),
        lambda: silence(-0.5),
        lambda: speech_like(-1.0),
        lambda: speech_like(1.0, sample_rate=0),
        lambda: speech_like(1.0, sample_rate=-8000),
        lambda: speech_like(1.0, amplitude=-0.1),
        lambda: speech_like(1.0, amplitude=1.5),
        lambda: to_wav_bytes(silence(0.1), 0),
        lambda: to_wav_bytes(np.zeros((2, 10), dtype=np.float32)),
    ],
)
def test_invalid_parameters_are_rejected(make: Callable[[], object]) -> None:
    """Out-of-range durations, frequencies, amplitudes, rates and shapes raise an error."""
    with pytest.raises(AudioFixtureError):
        make()


def test_wav_fixtures(wav_bytes_tone: bytes, wav_bytes_silence: bytes) -> None:
    """The shared fixtures are one-second 16 kHz mono WAV clips, one loud and one silent."""
    for data in (wav_bytes_tone, wav_bytes_silence):
        channels, width, rate, pcm = _read_wav(data)
        assert (channels, width, rate) == (1, 2, DEFAULT_SAMPLE_RATE_HZ)
        assert pcm.size == DEFAULT_SAMPLE_RATE_HZ
    assert np.any(_read_wav(wav_bytes_tone)[3])
    assert not np.any(_read_wav(wav_bytes_silence)[3])


def test_generators_write_no_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wav_bytes_tone: bytes
) -> None:
    """Building clips and WAV bytes leaves the working directory without audio files."""
    monkeypatch.chdir(tmp_path)
    to_wav_bytes(concat(tone(440.0, 0.1), noise(0.1, seed=1), silence(0.1)))
    assert wav_bytes_tone
    assert not [path for path in tmp_path.rglob("*") if path.suffix in AUDIO_SUFFIXES]
