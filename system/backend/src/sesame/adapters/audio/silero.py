"""Real voice activity detector: Silero VAD, a small neural model run with TorchScript.

Silero VAD (https://github.com/snakers4/silero-vad) scores short chunks of 16 kHz audio with
the probability that they contain speech, and its reference post-processing,
`get_speech_timestamps`, turns those probabilities into stretches of speech. This adapter uses
that post-processing with its default parameters, so the stretches are the ones the model's
authors tuned it for.

The weights are read from `silero-vad/silero_vad.jit` inside `paths.models_dir`, where
`scripts/download_models.py` puts them; the adapter never downloads anything. PyTorch, the
`silero-vad` package and `soxr` are imported only when the detector is built, so importing this
module costs nothing and the fakes keep working without them.
"""

import logging
import threading
from array import array
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from sesame.config import PathSettings
from sesame.domain.models import AudioClip

logger = logging.getLogger(__name__)

# Folder and file of the weights inside the models folder, as named by
# `scripts/download_models.py`.
SILERO_MODEL_FOLDER = "silero-vad"
SILERO_MODEL_FILE = "silero_vad.jit"

# Silero VAD is trained on 16 kHz audio; clips at other rates are resampled to it.
_MODEL_RATE_HZ = 16000
# The trimming margin comes from the settings, so the model adds no padding of its own.
_NO_MODEL_PADDING_MS = 0
# The system runs on CPU on every platform, so the same clip gives the same segments on every
# computer of the team.
_DEVICE = "cpu"


class SileroModelMissingError(FileNotFoundError):
    """Raised when the Silero VAD weights are not in the models folder."""


class SileroVoiceActivityDetector:
    """Finds speech with Silero VAD and trims the silence around it."""

    def __init__(self, paths: PathSettings, margin_s: float) -> None:
        """Load the model from the models folder.

        Args:
            paths: Shared folders; the weights are read from
                `models_dir / "silero-vad" / "silero_vad.jit"`.
            margin_s: Silence kept around each stretch of speech by `trim`, in seconds, not
                negative; normally the configured `audio.vad_margin_s`.

        Raises:
            ValueError: If `margin_s` is negative.
            SileroModelMissingError: If the weights file is missing.
        """
        if margin_s < 0:
            raise ValueError(f"Margin must not be negative, got {margin_s} s.")
        weights = paths.models_dir / SILERO_MODEL_FOLDER / SILERO_MODEL_FILE
        if not weights.is_file():
            raise SileroModelMissingError(
                f"Silero VAD weights not found at {weights}: download them with "
                "`uv run --project system/backend python scripts/download_models.py "
                "--only silero-vad`."
            )
        self._margin_s: float = margin_s
        self._model: Any = _load_model(weights)
        # The model keeps a recurrent state between chunks, and the development server handles
        # requests in worker threads: two clips scored at once would mix their states.
        self._lock: threading.Lock = threading.Lock()
        logger.info("Loaded the Silero voice activity detector.")

    def speech_segments(self, clip: AudioClip) -> Sequence[tuple[float, float]]:
        """List the stretches of speech in a clip.

        Args:
            clip: Mono audio clip at any sample rate, possibly empty.

        Returns:
            The sorted, disjoint `(start, end)` times of each stretch of speech, in seconds
            from the start of the clip, with `0 <= start < end <= clip.duration_s`; empty when
            the clip contains no speech.
        """
        samples = clip.to_floats()
        if not samples:
            return []
        spans = self._model_spans(_to_model_rate(samples, clip.sample_rate_hz))
        segments: list[tuple[float, float]] = []
        for start, end in spans:
            start_s = start / _MODEL_RATE_HZ
            # Resampling may round the length up by a sample: keep the end inside the clip.
            end_s = min(end / _MODEL_RATE_HZ, clip.duration_s)
            if start_s < end_s:
                segments.append((start_s, end_s))
        return segments

    def trim(self, clip: AudioClip) -> AudioClip:
        """Keep only the speech of a clip, each stretch widened by the margin.

        Args:
            clip: Mono audio clip at any sample rate, possibly empty.

        Returns:
            A clip at the same sample rate holding the widened stretches in their original
            order, merged where they overlap; empty when the clip contains no speech.
        """
        rate = clip.sample_rate_hz
        size = array("f").itemsize
        total = len(clip.samples) // size
        margin = round(self._margin_s * rate)
        kept: list[tuple[int, int]] = []
        for start_s, end_s in self.speech_segments(clip):
            start = max(0, round(start_s * rate) - margin)
            end = min(total, round(end_s * rate) + margin)
            # Widened stretches that touch or overlap are merged, so no sample is kept twice.
            if kept and start <= kept[-1][1]:
                kept[-1] = (kept[-1][0], max(kept[-1][1], end))
            elif start < end:
                kept.append((start, end))
        samples = b"".join(clip.samples[start * size : end * size] for start, end in kept)
        return AudioClip(samples=samples, sample_rate_hz=rate)

    def _model_spans(self, samples: Sequence[float]) -> list[tuple[int, int]]:
        """Run the model and its reference post-processing on 16 kHz samples.

        Args:
            samples: Mono samples at 16 kHz, at least one.

        Returns:
            The `(start, end)` sample indices of each stretch of speech, end excluded.
        """
        import torch
        from silero_vad import (  # pyright: ignore[reportMissingTypeStubs]
            get_speech_timestamps,  # pyright: ignore[reportUnknownVariableType]
        )

        audio = torch.tensor(samples, dtype=torch.float32)
        with self._lock, torch.inference_mode():
            # The reference function resets the model state before each clip, so the result
            # depends on this clip only.
            stamps = cast(
                "list[dict[str, int]]",
                get_speech_timestamps(
                    audio,
                    self._model,
                    sampling_rate=_MODEL_RATE_HZ,
                    speech_pad_ms=_NO_MODEL_PADDING_MS,
                ),
            )
        return [(int(stamp["start"]), int(stamp["end"])) for stamp in stamps]


def _load_model(weights: Path) -> Any:  # noqa: ANN401
    """Load the TorchScript model from a local file.

    Args:
        weights: Path of `silero_vad.jit`.

    Returns:
        The model, in evaluation mode on the CPU.
    """
    import torch
    from silero_vad.utils_vad import (  # pyright: ignore[reportMissingTypeStubs]
        init_jit_model,  # pyright: ignore[reportUnknownVariableType]
    )

    return cast("Any", init_jit_model(str(weights), device=torch.device(_DEVICE)))


def _to_model_rate(samples: Sequence[float], sample_rate_hz: int) -> Sequence[float]:
    """Resample mono samples to the rate of the model.

    Args:
        samples: Mono samples, at least one.
        sample_rate_hz: Rate of `samples`, in Hz.

    Returns:
        The samples at 16 kHz.
    """
    if sample_rate_hz == _MODEL_RATE_HZ:
        return samples
    import numpy as np
    import soxr  # pyright: ignore[reportMissingTypeStubs]

    # Cast because the NumPy 1.26 stubs, still used on Intel macOS, leave the
    # array returned by soxr partially unknown.
    resampled = cast(
        "Any",
        soxr.resample(  # pyright: ignore[reportUnknownMemberType]
            np.asarray(samples, dtype=np.float32), sample_rate_hz, _MODEL_RATE_HZ
        ),
    )
    values: list[float] = resampled.tolist()
    return values
