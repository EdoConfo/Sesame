"""Deterministic synthetic audio for tests: tones, noise, silence and WAV encoding.

Tests must never use real voice recordings, so every clip they need is built here
from simple signals. Samples are mono ``float32`` arrays in ``[-1, 1]``.
"""

import io
import wave

import numpy as np
from numpy.typing import NDArray

Samples = NDArray[np.float32]

# The models of the system expect 16 kHz mono speech, so test clips use the same rate.
DEFAULT_SAMPLE_RATE_HZ = 16000
# Half of full scale: loud enough to be clearly non-silent, far from clipping.
DEFAULT_AMPLITUDE = 0.5
_PCM16_MAX = 32767
_PCM16_SAMPLE_WIDTH_BYTES = 2


class AudioFixtureError(ValueError):
    """Raised when a synthetic clip is requested with invalid parameters."""


def _sample_count(seconds: float, sample_rate: int) -> int:
    """Return the number of samples in a clip of the given duration.

    Args:
        seconds: Duration of the clip, in seconds, not negative.
        sample_rate: Sampling rate, in Hz, positive.

    Returns:
        The number of samples, rounded to the nearest integer.

    Raises:
        AudioFixtureError: If the duration is negative or the rate is not positive.
    """
    if seconds < 0:
        raise AudioFixtureError(f"Duration must not be negative, got {seconds} s.")
    if sample_rate <= 0:
        raise AudioFixtureError(f"Sample rate must be positive, got {sample_rate} Hz.")
    return round(seconds * sample_rate)


def tone(
    freq_hz: float,
    seconds: float,
    sample_rate: int = DEFAULT_SAMPLE_RATE_HZ,
    amplitude: float = DEFAULT_AMPLITUDE,
) -> Samples:
    """Generate a pure sine tone.

    Args:
        freq_hz: Frequency of the tone, in Hz, positive and below half the sample rate.
        seconds: Duration, in seconds, not negative.
        sample_rate: Sampling rate, in Hz.
        amplitude: Peak amplitude, in ``[0, 1]``.

    Returns:
        The tone as ``float32`` samples in ``[-amplitude, amplitude]``.

    Raises:
        AudioFixtureError: If a parameter is out of range.
    """
    count = _sample_count(seconds, sample_rate)
    if not 0 < freq_hz < sample_rate / 2:
        raise AudioFixtureError(
            f"Frequency must be between 0 and {sample_rate / 2} Hz, got {freq_hz} Hz."
        )
    _check_amplitude(amplitude)
    time = np.arange(count, dtype=np.float64) / sample_rate
    return (amplitude * np.sin(2 * np.pi * freq_hz * time)).astype(np.float32)


def noise(
    seconds: float,
    seed: int,
    sample_rate: int = DEFAULT_SAMPLE_RATE_HZ,
    amplitude: float = DEFAULT_AMPLITUDE,
) -> Samples:
    """Generate uniform white noise that is identical for the same seed.

    Args:
        seconds: Duration, in seconds, not negative.
        seed: Seed of the random generator; the same seed gives the same samples.
        sample_rate: Sampling rate, in Hz.
        amplitude: Peak amplitude, in ``[0, 1]``.

    Returns:
        The noise as ``float32`` samples in ``[-amplitude, amplitude]``.

    Raises:
        AudioFixtureError: If a parameter is out of range.
    """
    count = _sample_count(seconds, sample_rate)
    _check_amplitude(amplitude)
    # A local generator, never the global one, keeps the output independent of other tests.
    generator = np.random.default_rng(seed)
    return generator.uniform(-amplitude, amplitude, count).astype(np.float32)


def silence(seconds: float, sample_rate: int = DEFAULT_SAMPLE_RATE_HZ) -> Samples:
    """Generate digital silence.

    Args:
        seconds: Duration, in seconds, not negative.
        sample_rate: Sampling rate, in Hz.

    Returns:
        ``float32`` zeros.

    Raises:
        AudioFixtureError: If a parameter is out of range.
    """
    return np.zeros(_sample_count(seconds, sample_rate), dtype=np.float32)


def concat(*clips: Samples) -> Samples:
    """Join clips one after the other.

    Args:
        *clips: Clips at the same sample rate; none gives an empty clip.

    Returns:
        The clips joined in order, as ``float32`` samples.
    """
    if not clips:
        return np.zeros(0, dtype=np.float32)
    return np.concatenate(clips).astype(np.float32)


def to_wav_bytes(samples: Samples, sample_rate: int = DEFAULT_SAMPLE_RATE_HZ) -> bytes:
    """Encode samples as an in-memory mono 16-bit PCM WAV file.

    The result is kept in memory so that tests never write audio files to disk.

    Args:
        samples: Mono samples in ``[-1, 1]``; values outside are clipped.
        sample_rate: Sampling rate, in Hz, positive.

    Returns:
        The bytes of a complete WAV file.

    Raises:
        AudioFixtureError: If the rate is not positive or the samples are not mono.
    """
    if sample_rate <= 0:
        raise AudioFixtureError(f"Sample rate must be positive, got {sample_rate} Hz.")
    if samples.ndim != 1:
        raise AudioFixtureError(f"Samples must be mono (one dimension), got {samples.ndim}.")
    pcm = np.round(np.clip(samples, -1.0, 1.0) * _PCM16_MAX).astype("<i2")
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as writer:
        writer.setnchannels(1)
        writer.setsampwidth(_PCM16_SAMPLE_WIDTH_BYTES)
        writer.setframerate(sample_rate)
        writer.writeframes(pcm.tobytes())
    return buffer.getvalue()


def _check_amplitude(amplitude: float) -> None:
    """Check that an amplitude is in ``[0, 1]``.

    Args:
        amplitude: Peak amplitude to check.

    Raises:
        AudioFixtureError: If the amplitude is outside ``[0, 1]``.
    """
    if not 0 <= amplitude <= 1:
        raise AudioFixtureError(f"Amplitude must be in [0, 1], got {amplitude}.")
