"""Real spoof detector: AASIST, pre-trained on ASVspoof 2019 LA.

The model is AASIST (Jung et al., "AASIST: Audio Anti-Spoofing using Integrated
Spectro-Temporal Graph Attention Networks", ICASSP 2022), with the reference code in
`aasist_model/` and the weights published with it. It reads raw 16 kHz waveforms in windows of
64600 samples (about 4 s) and returns two logits, spoof and bona fide.

The weights are read from `paths.models_dir / "aasist" / "AASIST.pth"`, where
`scripts/download_models.py` puts them; the adapter never downloads anything. PyTorch and the
model code are imported only when the detector is built, so importing this module costs nothing
and the fakes keep working without them.
"""

import json
import logging
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from sesame.config import AudioSettings, PathSettings
from sesame.domain.models import AudioClip, SpoofScore
from sesame.ports.antispoof import SpoofDetectorError

logger = logging.getLogger(__name__)

AASIST_DETECTOR_NAME = "aasist-asvspoof2019-la"
# Folder and file of the weights inside the models folder, as `scripts/download_models.py`
# names them.
AASIST_MODEL_FOLDER = "aasist"
AASIST_WEIGHTS_FILE = "AASIST.pth"
# ASVspoof 2019, the training data of the published weights, is sampled at 16 kHz.
AASIST_SAMPLE_RATE_HZ = 16000

# The architecture of the published weights, read from the reference configuration rather than
# copied, so that the two can never disagree.
_CONFIG_FILE = Path(__file__).parent / "aasist_model" / "AASIST.conf"
_MODEL_CONFIG_KEY = "model_config"
_WINDOW_KEY = "nb_samp"
# Order of the output logits in the reference training code: spoof first, bona fide second.
_BONAFIDE_INDEX = 1
# The system runs on CPU on every platform, so the same clip gets the same score on every
# computer of the team.
_DEVICE = "cpu"


class AasistModelMissingError(SpoofDetectorError):
    """Raised when the AASIST weights are not in the models folder."""


class AasistSpoofDetector:
    """Scores clips with AASIST, averaging the scores of the 4 s windows that cover them.

    Attributes:
        name: Name of the detector and its weights, used in logs and evaluation results.
    """

    def __init__(self, paths: PathSettings, audio: AudioSettings) -> None:
        """Load the pre-trained model from the models folder.

        Args:
            paths: Shared folders; the weights are read from `models_dir / "aasist"`.
            audio: Audio limits; clips shorter than `min_speech_s` are not scored.

        Raises:
            AasistModelMissingError: If the weights file is missing.
        """
        self.name: str = AASIST_DETECTOR_NAME
        weights = paths.models_dir / AASIST_MODEL_FOLDER / AASIST_WEIGHTS_FILE
        if not weights.is_file():
            raise AasistModelMissingError(
                f"AASIST weights not found at {weights}: download them with "
                "`uv run --project system/backend python scripts/download_models.py --only aasist`."
            )
        model_config = _read_model_config()
        self._window: int = int(model_config[_WINDOW_KEY])
        self._min_samples: int = math.ceil(audio.min_speech_s * AASIST_SAMPLE_RATE_HZ)
        self._model: Any = _load_model(model_config, weights)
        logger.info("Loaded the AASIST spoof detector.")

    def score(self, clip: AudioClip) -> SpoofScore:
        """Score one clip.

        Args:
            clip: Mono clip at 16 kHz, the rate the model was trained at.

        Returns:
            The mean bona fide probability of the windows of the clip, in [0, 1].

        Raises:
            SpoofDetectorError: If the clip is not at 16 kHz, is shorter than
                `audio.min_speech_s`, or the model cannot process it.
        """
        if clip.sample_rate_hz != AASIST_SAMPLE_RATE_HZ:
            raise SpoofDetectorError(
                f"AASIST scores clips at {AASIST_SAMPLE_RATE_HZ} Hz, "
                f"not at {clip.sample_rate_hz} Hz."
            )
        samples = clip.to_floats()
        if len(samples) < self._min_samples:
            raise SpoofDetectorError("The clip is too short to be checked for spoofing.")
        probs = self._bonafide_probs(split_windows(samples, self._window))
        mean = math.fsum(probs) / len(probs)
        # Rounding in the softmax can push a certain probability just past 1.
        return SpoofScore(bonafide_prob=max(0.0, min(1.0, mean)))

    def _bonafide_probs(self, windows: Sequence[Sequence[float]]) -> list[float]:
        """Run the model on a batch of windows.

        Args:
            windows: Windows of exactly the model length, at least one.

        Returns:
            The bona fide probability of each window, in the same order.

        Raises:
            SpoofDetectorError: If the model cannot process the windows.
        """
        import torch

        batch = torch.tensor(windows, dtype=torch.float32)
        try:
            with torch.inference_mode():
                _, logits = self._model(batch)
        except RuntimeError as error:
            raise SpoofDetectorError(
                f"The anti-spoofing model cannot process this clip: {error}"
            ) from error
        # The model is typed as Any, so its outputs are too.
        probs: Any = torch.softmax(logits, dim=1)[:, _BONAFIDE_INDEX]
        return cast("list[float]", probs.tolist())


def split_windows(samples: Sequence[float], window: int) -> list[list[float]]:
    """Cut samples into windows of the model length, never tiling the tail of a longer clip.

    A clip shorter than the model length is repeated until it fills one window, as the reference
    code does with short utterances (`pad` in `data_utils.py` of `clovaai/aasist`). A longer clip
    is cut into consecutive windows, and a short tail is covered by a last window taken from the
    end of the clip, overlapping the previous one: a tiled tail looks artificial to the model and
    lowers the score of long bona fide clips.

    Args:
        samples: Mono samples, at least one.
        window: Length of a window, in samples, at least one.

    Returns:
        The windows, in the order of the clip, each exactly `window` samples long.
    """
    if len(samples) < window:
        repeats = -(-window // len(samples))
        return [(list(samples) * repeats)[:window]]
    windows = [
        list(samples[start : start + window])
        for start in range(0, len(samples) - window + 1, window)
    ]
    if len(samples) % window:
        windows.append(list(samples[len(samples) - window :]))
    return windows


def _read_model_config() -> dict[str, Any]:
    """Read the architecture of the published model from the reference configuration.

    Returns:
        The `model_config` section of `aasist_model/AASIST.conf`.
    """
    config = json.loads(_CONFIG_FILE.read_text(encoding="utf-8"))
    return cast("dict[str, Any]", config[_MODEL_CONFIG_KEY])


def _load_model(model_config: dict[str, Any], weights: Path) -> Any:  # noqa: ANN401
    """Build the reference model and load the published weights into it.

    Args:
        model_config: Architecture of the model, as in the reference configuration.
        weights: File of the published weights.

    Returns:
        The AASIST model, in evaluation mode on the CPU.
    """
    import torch

    from sesame.adapters.antispoof.aasist_model.AASIST import Model

    model = cast("Any", Model(model_config))
    # Only tensors are read from the file, so it cannot run code when loaded.
    state = cast(
        "dict[str, Any]",
        torch.load(  # pyright: ignore[reportUnknownMemberType]
            weights, map_location=_DEVICE, weights_only=True
        ),
    )
    model.load_state_dict(state)
    model.eval()
    return model
