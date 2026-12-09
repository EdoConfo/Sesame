"""Fake audio adapters for tests: a WAV-only decoder and an energy-threshold detector.

FOR TESTS ONLY. The decoder reads nothing but uncompressed PCM WAV and resamples by linear
interpolation; the detector calls speech any stretch that is not near silence, so a tone or a
noise counts as speech. They exist so that services and API tests run offline, with no codec
library and no model; real uploads always go through the real adapters.
"""

import io
import math
import sys
import wave
from array import array
from collections.abc import Sequence

from sesame.domain.models import AudioClip
from sesame.ports.audio import AudioDecodeError

# WAV stores 8-bit samples as unsigned bytes centred on 128 and wider ones as signed integers.
_PCM8_OFFSET = 128
_PCM_TYPECODES = {1: "B", 2: "h", 4: "i"}
_PCM24_WIDTH_BYTES = 3
_BITS_PER_BYTE = 8

# Short frames follow the onsets of the synthetic test signals closely; real detectors use
# similar windows (Silero VAD works on 32 ms chunks at 16 kHz).
_FRAME_S = 0.01
# Frames quieter than -40 dBFS are treated as silence: digital silence and the rounding noise
# of 16-bit PCM stay far below it, while the test tones and noises are far above it.
_SILENCE_RMS = 0.01


class FakeAudioDecoder:
    """Decodes uncompressed PCM WAV files, mixing them down to mono and resampling them."""

    def decode(self, data: bytes, sample_rate_hz: int) -> AudioClip:
        """Decode a PCM WAV file into a mono clip.

        Args:
            data: Complete content of a WAV file with 8, 16, 24 or 32-bit integer samples.
            sample_rate_hz: Sampling rate of the returned clip, in Hz, strictly positive.

        Returns:
            The mono clip at `sample_rate_hz`, empty when the file holds no frames.

        Raises:
            AudioDecodeError: If `data` is not a PCM WAV file this decoder reads, or if
                `sample_rate_hz` is not positive.
        """
        if sample_rate_hz <= 0:
            raise AudioDecodeError(f"Sample rate must be positive, got {sample_rate_hz} Hz.")
        try:
            with wave.open(io.BytesIO(data), "rb") as reader:
                channels = reader.getnchannels()
                width = reader.getsampwidth()
                source_rate = reader.getframerate()
                frames = reader.readframes(reader.getnframes())
        except (wave.Error, EOFError) as error:
            raise AudioDecodeError(f"Not a readable PCM WAV file: {error}") from error
        if channels <= 0 or source_rate <= 0:
            raise AudioDecodeError("WAV header declares no channels or no sample rate.")
        # A truncated file may end in the middle of a frame: keep only the whole frames.
        whole = len(frames) - len(frames) % (channels * width)
        samples = _pcm_to_floats(frames[:whole], width)
        mono = _mix_down(samples, channels)
        return AudioClip.from_floats(_resample(mono, source_rate, sample_rate_hz), sample_rate_hz)


class FakeVoiceActivityDetector:
    """Calls speech every short frame whose energy is above a fixed silence level."""

    def __init__(self, margin_s: float) -> None:
        """Build the detector.

        Args:
            margin_s: Silence kept around each stretch of speech by `trim`, in seconds, not
                negative; normally the configured `audio.vad_margin_s`.

        Raises:
            ValueError: If `margin_s` is negative.
        """
        if margin_s < 0:
            raise ValueError(f"Margin must not be negative, got {margin_s} s.")
        self._margin_s: float = margin_s

    def speech_segments(self, clip: AudioClip) -> Sequence[tuple[float, float]]:
        """List the stretches of a clip louder than the silence level.

        Args:
            clip: Mono audio clip, possibly empty.

        Returns:
            The sorted, disjoint `(start, end)` times of each stretch, in seconds.
        """
        rate = clip.sample_rate_hz
        return [(start / rate, end / rate) for start, end in _loud_spans(clip)]

    def trim(self, clip: AudioClip) -> AudioClip:
        """Keep only the loud stretches of a clip, each widened by the margin.

        Args:
            clip: Mono audio clip, possibly empty.

        Returns:
            A clip at the same sample rate with the kept samples in their original order.
        """
        margin = round(self._margin_s * clip.sample_rate_hz)
        total = len(clip.samples) // _float_size()
        kept: list[tuple[int, int]] = []
        for start, end in _loud_spans(clip):
            start, end = max(0, start - margin), min(total, end + margin)
            # Widened stretches that touch or overlap are merged, so no sample is kept twice.
            if kept and start <= kept[-1][1]:
                kept[-1] = (kept[-1][0], max(kept[-1][1], end))
            else:
                kept.append((start, end))
        size = _float_size()
        samples = b"".join(clip.samples[start * size : end * size] for start, end in kept)
        return AudioClip(samples=samples, sample_rate_hz=clip.sample_rate_hz)


def _float_size() -> int:
    """Return the size of one stored sample of an `AudioClip`.

    Returns:
        The size, in bytes, of a float32 sample.
    """
    return array("f").itemsize


def _pcm_to_floats(frames: bytes, width: int) -> list[float]:
    """Convert little-endian PCM integer samples to floats.

    Args:
        frames: Interleaved PCM samples, a whole number of samples long.
        width: Size of one sample, in bytes, from 1 to 4.

    Returns:
        The samples, scaled to [-1, 1).

    Raises:
        AudioDecodeError: If the sample width is not supported.
    """
    scale = float(1 << (width * _BITS_PER_BYTE - 1))
    if width == _PCM24_WIDTH_BYTES:
        return [
            int.from_bytes(frames[index : index + width], "little", signed=True) / scale
            for index in range(0, len(frames), width)
        ]
    typecode = _PCM_TYPECODES.get(width)
    if typecode is None or array(typecode).itemsize != width:
        raise AudioDecodeError(f"Unsupported sample width: {width} bytes.")
    values: array[int] = array(typecode)
    values.frombytes(frames)
    if sys.byteorder == "big":
        values.byteswap()
    if width == 1:
        return [(value - _PCM8_OFFSET) / scale for value in values]
    return [value / scale for value in values]


def _mix_down(samples: list[float], channels: int) -> list[float]:
    """Average interleaved channels into one.

    Args:
        samples: Interleaved samples, a whole number of frames long.
        channels: Number of channels, positive.

    Returns:
        One sample per frame.
    """
    if channels == 1:
        return samples
    return [
        math.fsum(samples[index : index + channels]) / channels
        for index in range(0, len(samples), channels)
    ]


def _resample(samples: list[float], source_rate: int, target_rate: int) -> list[float]:
    """Change the sampling rate by linear interpolation.

    Linear interpolation aliases high frequencies, which is acceptable for test signals but is
    why real adapters use a proper resampler.

    Args:
        samples: Mono samples at `source_rate`.
        source_rate: Rate of `samples`, in Hz, positive.
        target_rate: Rate wanted, in Hz, positive.

    Returns:
        The samples at `target_rate`, with the same duration rounded to a whole sample.
    """
    if source_rate == target_rate or not samples:
        return samples
    count = round(len(samples) * target_rate / source_rate)
    last = len(samples) - 1
    result: list[float] = []
    for index in range(count):
        position = min(index * source_rate / target_rate, float(last))
        left = int(position)
        right = min(left + 1, last)
        fraction = position - left
        result.append(samples[left] + (samples[right] - samples[left]) * fraction)
    return result


def _loud_spans(clip: AudioClip) -> list[tuple[int, int]]:
    """Find the stretches of frames louder than the silence level.

    Args:
        clip: Mono audio clip, possibly empty.

    Returns:
        The sorted, disjoint `(start, end)` sample indices of each stretch, end excluded.
    """
    samples = clip.to_floats()
    frame = max(1, round(_FRAME_S * clip.sample_rate_hz))
    spans: list[tuple[int, int]] = []
    for start in range(0, len(samples), frame):
        chunk = samples[start : start + frame]
        rms = math.sqrt(math.fsum(value * value for value in chunk) / len(chunk))
        if rms <= _SILENCE_RMS:
            continue
        end = start + len(chunk)
        if spans and spans[-1][1] == start:
            spans[-1] = (spans[-1][0], end)
        else:
            spans.append((start, end))
    return spans
