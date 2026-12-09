"""Real audio decoder: libsndfile through soundfile, ffmpeg for WebM, soxr for resampling.

Browsers record in different containers: Chrome and Firefox upload WebM or Ogg with Opus, and
the recorder scripts write WAV or FLAC. libsndfile reads WAV, FLAC, Ogg (Vorbis and Opus) and
MP3 directly from memory, but not WebM, so WebM is handed to the `ffmpeg` program when it is
installed. Every format then goes through the same steps: down-mix to mono by averaging the
channels, then resample to the requested rate.

The third-party libraries are imported only when the decoder is built or used, so importing
this module costs nothing and the fakes keep working without them.
"""

import io
import shutil
import subprocess
from typing import TYPE_CHECKING, Any, cast

from sesame.domain.models import AudioClip
from sesame.ports.audio import AudioDecodeError

if TYPE_CHECKING:
    import numpy as np
    from numpy.typing import NDArray

FFMPEG_PROGRAM = "ffmpeg"

# Every WebM (Matroska) file starts with the EBML magic number, so it can be recognised before
# libsndfile fails on it.
_WEBM_MAGIC = b"\x1a\x45\xdf\xa3"

# The samples go through float32 everywhere, the format of `AudioClip`.
_SAMPLE_DTYPE = "float32"
_CLIP_DTYPE = "<f4"
_FFMPEG_FORMAT = "f32le"


class FfmpegMissingError(AudioDecodeError):
    """Raised when a WebM file must be decoded but the `ffmpeg` program is not installed."""


class SoundfileAudioDecoder:
    """Decodes uploaded audio files into mono clips at a requested rate.

    WAV, FLAC, Ogg and MP3 are read by libsndfile; WebM needs `ffmpeg` on the `PATH`.
    """

    def __init__(self, ffmpeg_path: str | None = None) -> None:
        """Load the decoding libraries and find `ffmpeg`.

        Args:
            ffmpeg_path: Path of the `ffmpeg` program; looked up on the `PATH` when omitted.
                When it cannot be found, every format but WebM still decodes.
        """
        # Imported here so that a missing library fails when the decoder is built, not in the
        # middle of a verification.
        import numpy  # noqa: F401  # pyright: ignore[reportUnusedImport]
        import soundfile  # noqa: F401  # pyright: ignore[reportUnusedImport, reportMissingTypeStubs]
        import soxr  # noqa: F401  # pyright: ignore[reportUnusedImport, reportMissingTypeStubs]

        self._ffmpeg: str | None = ffmpeg_path or shutil.which(FFMPEG_PROGRAM)

    def decode(self, data: bytes, sample_rate_hz: int) -> AudioClip:
        """Decode an audio file into mono PCM.

        Args:
            data: Complete content of a WAV, FLAC, Ogg, MP3 or WebM file.
            sample_rate_hz: Sampling rate of the returned clip, in Hz, strictly positive.

        Returns:
            The decoded mono clip at `sample_rate_hz`, empty when the file holds no frames.

        Raises:
            FfmpegMissingError: If `data` is a WebM file and `ffmpeg` is not installed.
            AudioDecodeError: If `data` is not a supported or valid audio file, or if
                `sample_rate_hz` is not positive.
        """
        if sample_rate_hz <= 0:
            raise AudioDecodeError(f"Sample rate must be positive, got {sample_rate_hz} Hz.")
        if data.startswith(_WEBM_MAGIC):
            samples = self._decode_with_ffmpeg(data, sample_rate_hz)
        else:
            samples = _decode_with_soundfile(data, sample_rate_hz)
        return _to_clip(samples, sample_rate_hz)

    def _decode_with_ffmpeg(self, data: bytes, sample_rate_hz: int) -> "NDArray[np.float32]":
        """Decode a file with `ffmpeg`, which also mixes it down and resamples it.

        Args:
            data: Complete content of the file.
            sample_rate_hz: Sampling rate of the result, in Hz.

        Returns:
            The mono samples at `sample_rate_hz`.

        Raises:
            FfmpegMissingError: If `ffmpeg` is not installed.
            AudioDecodeError: If `ffmpeg` cannot decode the file.
        """
        import numpy as np

        if self._ffmpeg is None:
            raise FfmpegMissingError(
                "WebM audio needs the ffmpeg program, which was not found on the PATH: "
                "install ffmpeg (see sesame/adapters/audio/README.md) or upload WAV, FLAC or Ogg."
            )
        # The file goes in through a pipe and raw samples come out of another, so nothing is
        # written to disk: the system keeps no recordings.
        command = [
            self._ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            "pipe:0",
            "-ac",
            "1",
            "-ar",
            str(sample_rate_hz),
            "-f",
            _FFMPEG_FORMAT,
            "pipe:1",
        ]
        try:
            result = subprocess.run(command, input=data, capture_output=True, check=False)
        except OSError as error:
            raise FfmpegMissingError(f"The ffmpeg program could not be run: {error}") from error
        if result.returncode != 0:
            raise AudioDecodeError("ffmpeg could not decode the WebM file.")
        whole = len(result.stdout) - len(result.stdout) % np.dtype(_CLIP_DTYPE).itemsize
        return np.frombuffer(result.stdout[:whole], dtype=_CLIP_DTYPE).astype(_SAMPLE_DTYPE)


def _decode_with_soundfile(data: bytes, sample_rate_hz: int) -> "NDArray[np.float32]":
    """Decode a file with libsndfile, then mix it down and resample it.

    Args:
        data: Complete content of the file.
        sample_rate_hz: Sampling rate of the result, in Hz.

    Returns:
        The mono samples at `sample_rate_hz`.

    Raises:
        AudioDecodeError: If libsndfile cannot read the file.
    """
    import numpy as np
    import soundfile  # pyright: ignore[reportMissingTypeStubs]
    import soxr  # pyright: ignore[reportMissingTypeStubs]

    try:
        # The library has no type information: its result is described here once.
        frames, source_rate = cast(
            "tuple[NDArray[np.float32], int]",
            cast(Any, soundfile).read(io.BytesIO(data), dtype=_SAMPLE_DTYPE, always_2d=True),
        )
    except (cast(type[Exception], cast(Any, soundfile).SoundFileError), RuntimeError) as error:
        raise AudioDecodeError(f"Not a supported audio file: {error}") from error
    # Averaging keeps a signal shared by every channel at its level.
    mono = frames.mean(axis=1, dtype=np.float32)
    if mono.size == 0 or source_rate == sample_rate_hz:
        return mono
    resampled = cast(
        "NDArray[np.float32]", cast(Any, soxr).resample(mono, source_rate, sample_rate_hz)
    )
    return resampled.astype(np.float32)


def _to_clip(samples: "NDArray[np.float32]", sample_rate_hz: int) -> AudioClip:
    """Pack decoded samples into a clip.

    Args:
        samples: Mono samples, nominally in [-1, 1].
        sample_rate_hz: Their sampling rate, in Hz.

    Returns:
        The clip.

    Raises:
        AudioDecodeError: If a sample is not finite, as in a corrupted float file.
    """
    import numpy as np

    if not bool(np.isfinite(samples).all()):
        raise AudioDecodeError("The file holds samples that are not finite numbers.")
    return AudioClip(samples=samples.astype(_CLIP_DTYPE).tobytes(), sample_rate_hz=sample_rate_hz)
