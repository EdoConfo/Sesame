"""Tests for the real audio decoder: the contract suite plus the formats browsers upload."""

import io
import shutil
import subprocess
import sys

import numpy as np
import pytest
import soundfile

from sesame.adapters.audio import decoder as decoder_module
from sesame.adapters.audio.decoder import FfmpegMissingError, SoundfileAudioDecoder
from sesame.ports.audio import AudioDecodeError, AudioDecoder
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, silence, to_wav_bytes, tone
from tests.contracts.test_audio import TONE_FREQ_HZ, TONE_S, AudioDecoderContract

# Rate browsers record at; Opus works internally at 48 kHz.
BROWSER_RATE_HZ = 48000
# Lossy codecs add a few milliseconds of padding or priming at the edges of the file.
LOSSY_DURATION_TOLERANCE_S = 0.05
EXACT_DURATION_TOLERANCE_S = 0.002
# Lossless codecs keep 16-bit samples up to their rounding.
LOSSLESS_TOLERANCE = 1e-3
WEBM_MAGIC = b"\x1a\x45\xdf\xa3"
MISSING_PROGRAM = "no-such-ffmpeg-program"

needs_ffmpeg = pytest.mark.skipif(
    shutil.which("ffmpeg") is None, reason="ffmpeg is not installed on this machine"
)


def _encode(samples: Samples, sample_rate: int, file_format: str, subtype: str) -> bytes:
    """Encode samples with libsndfile in the given format.

    Args:
        samples: Samples in [-1, 1], one column per channel or a single channel.
        sample_rate: Sampling rate, in Hz.
        file_format: libsndfile container name, such as `"FLAC"` or `"OGG"`.
        subtype: libsndfile codec name, such as `"PCM_16"` or `"VORBIS"`.

    Returns:
        The bytes of the complete file.
    """
    buffer = io.BytesIO()
    soundfile.write(buffer, samples, sample_rate, format=file_format, subtype=subtype)
    return buffer.getvalue()


def _webm_bytes(samples: Samples, sample_rate: int) -> bytes:
    """Encode samples as WebM with Opus, as Chrome and Firefox record them.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate: Sampling rate, in Hz.

    Returns:
        The bytes of the WebM file.
    """
    command = ["ffmpeg", "-loglevel", "error", "-i", "pipe:0", "-c:a", "libopus", "-f", "webm"]
    result = subprocess.run(
        [*command, "pipe:1"],
        input=to_wav_bytes(samples, sample_rate),
        capture_output=True,
        check=True,
    )
    return result.stdout


class TestSoundfileAudioDecoder(AudioDecoderContract):
    """The real decoder passes the contract suite; it needs no model weights."""

    def make_adapter(self) -> AudioDecoder:
        """Build the real decoder.

        Returns:
            The decoder.
        """
        return SoundfileAudioDecoder()


def test_flac_keeps_the_samples() -> None:
    """A FLAC file is lossless, so its samples come back up to 16-bit rounding."""
    samples = tone(TONE_FREQ_HZ, TONE_S)
    data = _encode(samples, DEFAULT_SAMPLE_RATE_HZ, "FLAC", "PCM_16")

    clip = SoundfileAudioDecoder().decode(data, DEFAULT_SAMPLE_RATE_HZ)

    assert np.allclose(clip.to_floats(), samples, atol=LOSSLESS_TOLERANCE)


@pytest.mark.parametrize("subtype", ["VORBIS", "OPUS"])
def test_ogg_from_the_browser_is_resampled(subtype: str) -> None:
    """Ogg with Vorbis or Opus at the browser rate comes out at the requested rate."""
    data = _encode(tone(TONE_FREQ_HZ, TONE_S, BROWSER_RATE_HZ), BROWSER_RATE_HZ, "OGG", subtype)

    clip = SoundfileAudioDecoder().decode(data, DEFAULT_SAMPLE_RATE_HZ)

    assert clip.sample_rate_hz == DEFAULT_SAMPLE_RATE_HZ
    assert clip.duration_s == pytest.approx(TONE_S, abs=LOSSY_DURATION_TOLERANCE_S)
    assert np.max(np.abs(clip.to_floats())) > 0


def test_channels_are_averaged() -> None:
    """A tone on one channel and silence on the other gives the tone at half its level."""
    samples = tone(TONE_FREQ_HZ, TONE_S)
    stereo = np.stack([samples, silence(TONE_S)], axis=1)
    data = _encode(stereo, DEFAULT_SAMPLE_RATE_HZ, "FLAC", "PCM_16")

    clip = SoundfileAudioDecoder().decode(data, DEFAULT_SAMPLE_RATE_HZ)

    assert np.allclose(clip.to_floats(), samples / 2, atol=LOSSLESS_TOLERANCE)


def test_non_finite_samples_are_rejected() -> None:
    """A float file holding a NaN is rejected instead of giving an invalid clip."""
    samples = tone(TONE_FREQ_HZ, TONE_S)
    samples[10] = np.nan
    data = _encode(samples, DEFAULT_SAMPLE_RATE_HZ, "WAV", "FLOAT")

    with pytest.raises(AudioDecodeError, match="finite"):
        SoundfileAudioDecoder().decode(data, DEFAULT_SAMPLE_RATE_HZ)


def test_decoding_is_deterministic() -> None:
    """Decoding and resampling the same bytes twice gives the same clip."""
    data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S, BROWSER_RATE_HZ), BROWSER_RATE_HZ)
    decoder = SoundfileAudioDecoder()

    assert decoder.decode(data, DEFAULT_SAMPLE_RATE_HZ) == decoder.decode(
        data, DEFAULT_SAMPLE_RATE_HZ
    )


def test_webm_without_ffmpeg_raises_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    """WebM needs ffmpeg: without it the error says so and is still a decode error."""
    monkeypatch.setattr(decoder_module.shutil, "which", lambda _name: None)
    decoder = SoundfileAudioDecoder()

    with pytest.raises(FfmpegMissingError, match="ffmpeg") as caught:
        decoder.decode(WEBM_MAGIC + bytes(64), DEFAULT_SAMPLE_RATE_HZ)

    assert isinstance(caught.value, AudioDecodeError)


def test_ffmpeg_that_cannot_run_raises_a_clear_error() -> None:
    """A configured ffmpeg path that does not exist gives the same clear error."""
    decoder = SoundfileAudioDecoder(ffmpeg_path=MISSING_PROGRAM)

    with pytest.raises(FfmpegMissingError, match="ffmpeg"):
        decoder.decode(WEBM_MAGIC + bytes(64), DEFAULT_SAMPLE_RATE_HZ)


def test_formats_other_than_webm_do_not_need_ffmpeg() -> None:
    """Without ffmpeg every other format still decodes."""
    data = to_wav_bytes(tone(TONE_FREQ_HZ, TONE_S))

    clip = SoundfileAudioDecoder(ffmpeg_path=MISSING_PROGRAM).decode(data, DEFAULT_SAMPLE_RATE_HZ)

    assert clip.duration_s == pytest.approx(TONE_S, abs=EXACT_DURATION_TOLERANCE_S)


@needs_ffmpeg
def test_webm_from_the_browser_is_decoded() -> None:
    """WebM with Opus, as Chrome and Firefox record it, comes out mono at the requested rate."""
    data = _webm_bytes(tone(TONE_FREQ_HZ, TONE_S, BROWSER_RATE_HZ), BROWSER_RATE_HZ)
    assert data.startswith(WEBM_MAGIC)

    clip = SoundfileAudioDecoder().decode(data, DEFAULT_SAMPLE_RATE_HZ)

    assert clip.sample_rate_hz == DEFAULT_SAMPLE_RATE_HZ
    assert clip.duration_s == pytest.approx(TONE_S, abs=LOSSY_DURATION_TOLERANCE_S)
    assert np.max(np.abs(clip.to_floats())) > 0


@needs_ffmpeg
def test_corrupt_webm_is_rejected() -> None:
    """A WebM header followed by garbage is rejected with a decode error."""
    with pytest.raises(AudioDecodeError):
        SoundfileAudioDecoder().decode(WEBM_MAGIC + bytes(range(256)), DEFAULT_SAMPLE_RATE_HZ)


def test_importing_the_module_loads_no_audio_library() -> None:
    """The libraries are imported only when a decoder is built, never with the module."""
    code = (
        "import sys; import sesame.adapters.audio.decoder; "
        "print(sorted({'numpy', 'soundfile', 'soxr'} & set(sys.modules)))"
    )
    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=True
    )

    assert result.stdout.strip() == "[]"
