"""Real transcriber: Whisper through faster-whisper (CTranslate2), on macOS and Windows.

The model is OpenAI Whisper (Radford et al., "Robust Speech Recognition via Large-Scale Weak
Supervision", 2022), converted for CTranslate2 and run by faster-whisper. The model size and
numeric precision come from the `asr` settings.

The weights are read from `paths.models_dir / "faster-whisper-<asr.model>"`, where
`scripts/download_models.py` puts them; the adapter never downloads anything. The device is
`"auto"`: CUDA when an NVIDIA card is available, otherwise the CPU, which is what Macs and most
team computers use. faster-whisper is imported only when the transcriber is built, so importing
this module costs nothing and the fakes keep working without it.

The text is returned as the model wrote it: normalization is up to the services.
"""

import logging
from collections.abc import Iterable
from pathlib import Path
from typing import Any, cast

from sesame.config import AsrSettings, PathSettings
from sesame.domain.models import AudioClip, Language, Transcript, Word

logger = logging.getLogger(__name__)

# Folder prefix used by `scripts/download_models.py` for the faster-whisper weights.
MODEL_FOLDER_PREFIX = "faster-whisper-"
# File holding the converted weights; a folder without it was not downloaded completely.
_WEIGHTS_FILE = "model.bin"
# CUDA when available, otherwise the CPU, as decided on the issue; no configuration key.
_DEVICE = "auto"


class FasterWhisperModelMissingError(FileNotFoundError):
    """Raised when the faster-whisper weights are not in the models folder."""


class FasterWhisperSampleRateError(ValueError):
    """Raised when a clip is not at the sampling rate the model expects."""


def model_folder(asr: AsrSettings, paths: PathSettings) -> Path:
    """Return the folder of the configured faster-whisper model.

    Args:
        asr: Speech recognition settings; `model` names the Whisper size, e.g. `large-v3`.
        paths: Shared folders; the weights live in `models_dir`.

    Returns:
        `paths.models_dir / "faster-whisper-<asr.model>"`.
    """
    return paths.models_dir / f"{MODEL_FOLDER_PREFIX}{asr.model}"


class FasterWhisperTranscriber:
    """Transcribes clips with Whisper, with word timestamps, in the language asked for.

    Attributes:
        name: Identifier of the recognizer and its model, e.g. `faster-whisper-large-v3`.
    """

    def __init__(self, asr: AsrSettings, paths: PathSettings) -> None:
        """Load the configured Whisper model from the models folder.

        Args:
            asr: Speech recognition settings: model size and compute type.
            paths: Shared folders; the weights are read from `models_dir`.

        Raises:
            FasterWhisperModelMissingError: If the model folder or its weights are missing.
        """
        self.name: str = f"{MODEL_FOLDER_PREFIX}{asr.model}"
        folder = model_folder(asr, paths)
        if not (folder / _WEIGHTS_FILE).is_file():
            raise FasterWhisperModelMissingError(
                f"Whisper weights not found in {folder}: download them with "
                "`uv run --project system/backend python scripts/download_models.py "
                f"--only {self.name}`."
            )
        from faster_whisper import WhisperModel  # pyright: ignore[reportMissingTypeStubs]

        # The folder path makes faster-whisper read the files in place; local_files_only also
        # forbids any request to the Hub, so a broken folder fails instead of downloading.
        self._model: Any = cast(Any, WhisperModel)(
            str(folder),
            device=_DEVICE,
            compute_type=asr.compute_type,
            local_files_only=True,
        )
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
            FasterWhisperSampleRateError: If the clip is not at the model's sampling rate.
        """
        expected_rate: int = self._model.feature_extractor.sampling_rate
        if clip.sample_rate_hz != expected_rate:
            raise FasterWhisperSampleRateError(
                f"Clips must be at {expected_rate} Hz for Whisper, got {clip.sample_rate_hz} Hz."
            )
        if not clip.samples:
            return Transcript(text="", language=language)
        import numpy as np

        audio = np.frombuffer(clip.samples, dtype="<f4").astype(np.float32)
        # The voice activity filter skips stretches without speech before decoding: on silence
        # and noise Whisper otherwise tends to write phrases that were never said. It uses the
        # Silero model bundled with faster-whisper, so it needs no download.
        segments, _info = self._model.transcribe(
            audio, language=language, word_timestamps=True, vad_filter=True
        )
        # The segments are generated lazily: decoding happens while they are read.
        segment_list = list(cast(Iterable[Any], segments))
        text = "".join(str(segment.text) for segment in segment_list).strip()
        raw_words: list[Any] = [
            word for segment in segment_list for word in cast(list[Any], segment.words or [])
        ]
        return Transcript(text=text, language=language, words=_words(raw_words, clip.duration_s))


def _words(raw_words: Iterable[Any], duration_s: float) -> tuple[Word, ...]:
    """Turn the words of faster-whisper into words with valid, ordered timings.

    Whisper writes words with their leading space and rounds timestamps to its 20 ms frame
    step, so a word may end just after the clip, and in rare cases a word starts slightly
    before the previous one. Timings are therefore clipped to the clip and kept in order, which
    `Transcript` requires.

    Args:
        raw_words: Words from the segments of faster-whisper, each with `word`, `start` and
            `end` in seconds.
        duration_s: Duration of the clip, in seconds.

    Returns:
        The non-blank words, stripped, in time order, with `0 <= start_s <= end_s <= duration_s`.
    """
    words: list[Word] = []
    previous_start = 0.0
    for raw in raw_words:
        text = str(raw.word).strip()
        if not text:
            continue
        start = min(max(float(raw.start), previous_start), duration_s)
        end = min(max(float(raw.end), start), duration_s)
        words.append(Word(text=text, start_s=start, end_s=end))
        previous_start = start
    return tuple(words)
