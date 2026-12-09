"""Real transcriber: Whisper through mlx-whisper, on Apple Silicon Macs only.

The model is OpenAI Whisper (Radford et al., "Robust Speech Recognition via Large-Scale Weak
Supervision", 2022), converted for Apple's MLX framework and run by mlx-whisper on the GPU of
Apple Silicon. The model size comes from the `asr` settings; this engine is chosen per machine
with `asr.engine: mlx_whisper`, while faster-whisper stays the default everywhere else.

The weights are read from `paths.models_dir / "mlx-whisper-<asr.model>"`, where
`scripts/download_models.py` puts them; the adapter never downloads anything. mlx-whisper is
installed only on Apple Silicon, so it is imported only when the transcriber is built: this
module imports everywhere, and building the transcriber on another computer raises
`EngineUnavailableError`.

The text is returned as the model wrote it: normalization is up to the services.
"""

import importlib
import logging
import platform
import sys
from collections.abc import Iterable
from pathlib import Path
from typing import Any, cast

from sesame.config import AsrSettings, PathSettings
from sesame.domain.models import AudioClip, Language, Transcript, Word

logger = logging.getLogger(__name__)

# Folder prefix used by `scripts/download_models.py` for the mlx-whisper weights.
MODEL_FOLDER_PREFIX = "mlx-whisper-"
# Files mlx-whisper reads from the model folder; a folder without them was not downloaded
# completely. mlx-whisper accepts the weights in either format.
_CONFIG_FILE = "config.json"
_WEIGHTS_FILES = ("weights.npz", "weights.safetensors")
# The only platform mlx-whisper is installed on, as in the marker of `pyproject.toml`.
_APPLE_SILICON = ("darwin", "arm64")


class EngineUnavailableError(RuntimeError):
    """Raised when mlx-whisper is built on a computer that is not an Apple Silicon Mac."""


class MlxWhisperModelMissingError(FileNotFoundError):
    """Raised when the mlx-whisper weights are not in the models folder."""


class MlxWhisperSampleRateError(ValueError):
    """Raised when a clip is not at the sampling rate the model expects."""


def is_apple_silicon() -> bool:
    """Tell whether this computer is an Apple Silicon Mac, the only one with mlx-whisper.

    Returns:
        True on macOS with an arm64 processor.
    """
    return (sys.platform, platform.machine()) == _APPLE_SILICON


def model_folder(asr: AsrSettings, paths: PathSettings) -> Path:
    """Return the folder of the configured mlx-whisper model.

    Args:
        asr: Speech recognition settings; `model` names the Whisper size, e.g. `large-v3`.
        paths: Shared folders; the weights live in `models_dir`.

    Returns:
        `paths.models_dir / "mlx-whisper-<asr.model>"`.
    """
    return paths.models_dir / f"{MODEL_FOLDER_PREFIX}{asr.model}"


def _is_complete(folder: Path) -> bool:
    """Tell whether a model folder holds everything mlx-whisper reads.

    Args:
        folder: Model folder to check.

    Returns:
        True when the configuration and one of the weight files are present.
    """
    has_weights = any((folder / name).is_file() for name in _WEIGHTS_FILES)
    return (folder / _CONFIG_FILE).is_file() and has_weights


class MlxWhisperTranscriber:
    """Transcribes clips with Whisper on Apple Silicon, with word timestamps.

    Attributes:
        name: Identifier of the recognizer and its model, e.g. `mlx-whisper-large-v3`.
    """

    def __init__(self, asr: AsrSettings, paths: PathSettings) -> None:
        """Load the configured Whisper model from the models folder.

        Args:
            asr: Speech recognition settings; `model` names the Whisper size.
            paths: Shared folders; the weights are read from `models_dir`.

        Raises:
            EngineUnavailableError: If this computer is not an Apple Silicon Mac.
            MlxWhisperModelMissingError: If the model folder or its files are missing.
        """
        self.name: str = f"{MODEL_FOLDER_PREFIX}{asr.model}"
        if not is_apple_silicon():
            raise EngineUnavailableError(
                "mlx-whisper runs only on Apple Silicon Macs: set `asr.engine: faster_whisper` "
                "in the configuration of this computer."
            )
        folder = model_folder(asr, paths)
        if not _is_complete(folder):
            raise MlxWhisperModelMissingError(
                f"Whisper weights not found in {folder}: download them with "
                "`uv run --project system/backend python scripts/download_models.py "
                f"--only {self.name}`."
            )
        # Imported by name: mlx-whisper is not installed outside Apple Silicon, where a plain
        # import would also break type checking.
        mlx_core: Any = importlib.import_module("mlx.core")
        mlx_audio: Any = importlib.import_module("mlx_whisper.audio")
        mlx_transcribe: Any = importlib.import_module("mlx_whisper.transcribe")
        self._folder: str = str(folder)
        self._sample_rate_hz: int = int(mlx_audio.SAMPLE_RATE)
        self._transcribe: Any = mlx_transcribe.transcribe
        # mlx-whisper loads the weights on the first transcription and keeps them; loading them
        # here, with the half precision it decodes in, keeps the first verification fast and
        # makes a broken folder fail at start-up. The folder path exists, so mlx-whisper reads
        # it in place and never asks the Hub for it.
        mlx_transcribe.ModelHolder.get_model(self._folder, mlx_core.float16)
        logger.info("Loaded the %s transcriber.", self.name)

    def transcribe(self, clip: AudioClip, language: Language) -> Transcript:
        """Transcribe the speech in a clip.

        Args:
            clip: Mono audio at the rate Whisper works at (16 kHz, `audio.sample_rate_hz`).
            language: Language the user is expected to speak, passed to the model so that it
                does not guess it.

        Returns:
            The text as the model wrote it, without surrounding spaces, and its words with
            their timings in seconds. The language is the one passed in. The text is empty
            when no speech is found.

        Raises:
            MlxWhisperSampleRateError: If the clip is not at the model's sampling rate.
        """
        if clip.sample_rate_hz != self._sample_rate_hz:
            raise MlxWhisperSampleRateError(
                f"Clips must be at {self._sample_rate_hz} Hz for Whisper, "
                f"got {clip.sample_rate_hz} Hz."
            )
        if not clip.samples:
            return Transcript(text="", language=language)
        import numpy as np

        audio = np.frombuffer(clip.samples, dtype="<f4").astype(np.float32)
        # mlx-whisper has no voice activity filter, and on silence Whisper confidently writes
        # phrases such as "Thank you." that were never said. Whisper skips a window when its
        # no-speech probability is high, unless the decoded text has a high log-probability
        # (Radford et al., 2022, section 4.5); without a log-probability threshold the
        # no-speech probability decides alone, with the library's default limit. This also
        # turns off the temperature fallback on low log-probability, which only matters for
        # long recordings, not for the few seconds of an answer.
        result: dict[str, Any] = self._transcribe(
            audio,
            path_or_hf_repo=self._folder,
            language=language,
            word_timestamps=True,
            logprob_threshold=None,
            verbose=None,
        )
        segments = cast(list[dict[str, Any]], result.get("segments", []))
        text = str(result.get("text", "")).strip()
        raw_words: list[dict[str, Any]] = [
            word
            for segment in segments
            for word in cast(list[dict[str, Any]], segment.get("words") or [])
        ]
        return Transcript(text=text, language=language, words=_words(raw_words, clip.duration_s))


def _words(raw_words: Iterable[dict[str, Any]], duration_s: float) -> tuple[Word, ...]:
    """Turn the words of mlx-whisper into words with valid, ordered timings.

    Whisper writes words with their leading space and rounds timestamps to its 20 ms frame
    step, so a word may end just after the clip, and in rare cases a word starts slightly
    before the previous one. Timings are therefore clipped to the clip and kept in order, which
    `Transcript` requires.

    Args:
        raw_words: Words from the segments of mlx-whisper, each a dictionary with `word`,
            `start` and `end` in seconds.
        duration_s: Duration of the clip, in seconds.

    Returns:
        The non-blank words, stripped, in time order, with `0 <= start_s <= end_s <= duration_s`.
    """
    words: list[Word] = []
    previous_start = 0.0
    for raw in raw_words:
        text = str(raw["word"]).strip()
        if not text:
            continue
        start = min(max(float(raw["start"]), previous_start), duration_s)
        end = min(max(float(raw["end"]), start), duration_s)
        words.append(Word(text=text, start_s=start, end_s=end))
        previous_start = start
    return tuple(words)
