"""Deterministic synthetic audio for tests.

Tones, speech-like sounds, noise, silence and WAV encoding.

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

# Speech-like signal: a voice source shaped by the resonances of the vocal tract, as in the
# source-filter model of speech production (Fant, 1960). Trained voice activity detectors reject
# pure tones and noise, so their contract checks need a signal with the structure of speech.
# Fundamental frequency of an adult male voice.
_SPEECH_F0_HZ = 120.0
# Slow intonation and faster vibrato keep the pitch moving, as in natural speech.
_SPEECH_INTONATION_DEPTH = 0.08
_SPEECH_INTONATION_HZ = 0.7
_SPEECH_VIBRATO_DEPTH = 0.02
_SPEECH_VIBRATO_HZ = 5.5
# Typical syllable rate of read speech; each syllable carries one vowel.
_SPEECH_SYLLABLES_PER_S = 4.0
# The vowel changes at every syllable: a single steady vowel is still rejected as a hum.
# First three formants of /a/, /i/, /u/, /e/, /o/ for adult male speakers, in Hz
# (Peterson and Barney, 1952).
_SPEECH_VOWEL_FORMANTS_HZ = (
    (730.0, 1090.0, 2440.0),
    (270.0, 2290.0, 3010.0),
    (300.0, 870.0, 2240.0),
    (530.0, 1840.0, 2480.0),
    (570.0, 840.0, 2410.0),
)
# Bandwidths of the three formants, in Hz.
_SPEECH_FORMANT_BANDWIDTHS_HZ = (90.0, 110.0, 170.0)
# The voice source loses about 12 dB per octave, so harmonic k has amplitude 1 / k**2.
_SPEECH_SOURCE_TILT = 2
# Loudness never drops to silence between syllables of the same word.
_SPEECH_ENVELOPE_FLOOR = 0.15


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


def speech_like(
    seconds: float,
    sample_rate: int = DEFAULT_SAMPLE_RATE_HZ,
    amplitude: float = DEFAULT_AMPLITUDE,
) -> Samples:
    """Generate a synthetic voiced sound with the structure of speech, from no recording.

    The signal is a sum of harmonics of a slowly moving fundamental (the voice source), each
    weighted by the resonances of a vowel (the vocal tract). The vowel changes at every
    syllable and the loudness rises and falls once per syllable. It contains no words, but
    trained voice activity detectors such as Silero VAD classify it as speech, unlike a pure
    tone or noise. The output depends only on the arguments.

    Args:
        seconds: Duration, in seconds, not negative.
        sample_rate: Sampling rate, in Hz.
        amplitude: Peak amplitude, in ``[0, 1]``.

    Returns:
        The sound as ``float32`` samples whose peak is ``amplitude``.

    Raises:
        AudioFixtureError: If a parameter is out of range.
    """
    count = _sample_count(seconds, sample_rate)
    _check_amplitude(amplitude)
    if count == 0:
        return np.zeros(0, dtype=np.float32)
    time = np.arange(count, dtype=np.float64) / sample_rate
    pitch_hz = _SPEECH_F0_HZ * (
        1
        + _SPEECH_INTONATION_DEPTH * np.sin(2 * np.pi * _SPEECH_INTONATION_HZ * time)
        + _SPEECH_VIBRATO_DEPTH * np.sin(2 * np.pi * _SPEECH_VIBRATO_HZ * time)
    )
    phase = 2 * np.pi * np.cumsum(pitch_hz) / sample_rate
    syllable_position = time * _SPEECH_SYLLABLES_PER_S
    vowel = np.floor(syllable_position).astype(np.int64) % len(_SPEECH_VOWEL_FORMANTS_HZ)
    formants = np.asarray(_SPEECH_VOWEL_FORMANTS_HZ)[vowel]
    nyquist_hz = sample_rate / 2
    signal = np.zeros(count, dtype=np.float64)
    harmonic = 1
    # Harmonics stop below the Nyquist frequency even at the highest pitch, to avoid aliasing.
    while harmonic * np.max(pitch_hz) < nyquist_hz:
        frequency = harmonic * pitch_hz
        gain = np.ones(count, dtype=np.float64) / harmonic**_SPEECH_SOURCE_TILT
        for column, bandwidth in enumerate(_SPEECH_FORMANT_BANDWIDTHS_HZ):
            gain *= _resonance(frequency, formants[:, column], bandwidth)
        signal += gain * np.sin(harmonic * phase)
        harmonic += 1
    envelope = _SPEECH_ENVELOPE_FLOOR + (1 - _SPEECH_ENVELOPE_FLOOR) * (
        np.sin(np.pi * (syllable_position % 1.0)) ** 2
    )
    signal *= envelope
    peak = float(np.max(np.abs(signal)))
    if peak > 0:
        signal *= amplitude / peak
    return signal.astype(np.float32)


def _resonance(
    frequency: NDArray[np.float64], centre: NDArray[np.float64], bandwidth: float
) -> NDArray[np.float64]:
    """Return the gain of a second-order resonance, one at zero frequency.

    Args:
        frequency: Frequencies at which to evaluate the gain, in Hz.
        centre: Centre frequency of the resonance at each point, in Hz.
        bandwidth: Bandwidth of the resonance, in Hz.

    Returns:
        The gain at each frequency.
    """
    return centre**2 / np.sqrt((centre**2 - frequency**2) ** 2 + (bandwidth * frequency) ** 2)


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
