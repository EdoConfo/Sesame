"""Real speaker encoder: ECAPA-TDNN from SpeechBrain, pre-trained on VoxCeleb.

The model is `speechbrain/spkrec-ecapa-voxceleb` (Desplanques et al., "ECAPA-TDNN: Emphasized
Channel Attention, Propagation and Aggregation in TDNN Based Speaker Verification",
Interspeech 2020). It maps 16 kHz mono speech to a 192-dimensional embedding, and two
embeddings are compared by cosine similarity, as in the recipe the model was trained with.

The weights are read from the `ecapa` folder inside `paths.models_dir`, where
`scripts/download_models.py` puts them; the adapter never downloads anything. SpeechBrain and
PyTorch are imported only when the encoder is built, so importing this module costs nothing
and the fakes keep working without them.
"""

import logging
import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any, cast

from sesame.config import PathSettings
from sesame.domain.models import AudioClip, Embedding
from sesame.ports.speaker import SpeakerEncoderError

logger = logging.getLogger(__name__)

ECAPA_ENCODER_NAME = "ecapa-tdnn-voxceleb"
# Folder of the model inside the models folder, the name used by `scripts/download_models.py`.
ECAPA_MODEL_FOLDER = "ecapa"

_HPARAMS_FILE = "hyperparams.yaml"
# The hyperparameters of the published model point the pre-trained files at the Hub
# repository; overriding this key makes SpeechBrain read them from the local folder instead.
_PRETRAINED_PATH_KEY = "pretrained_path"
# The system runs on CPU on every platform, so the same clip gives the same embedding on every
# computer of the team.
_DEVICE = "cpu"


class EcapaModelMissingError(SpeakerEncoderError):
    """Raised when the ECAPA-TDNN weights are not in the models folder."""


class EcapaSpeakerEncoder:
    """Computes ECAPA-TDNN voiceprints and compares them by cosine similarity.

    Every voiceprint is scaled to unit length, so the cosine similarity of two of them is their
    dot product, in [-1, 1].

    Attributes:
        name: Name of the model, stored in every voiceprint it produces.
    """

    def __init__(self, paths: PathSettings) -> None:
        """Load the pre-trained model from the models folder.

        Args:
            paths: Shared folders; the weights are read from `models_dir / "ecapa"`.

        Raises:
            EcapaModelMissingError: If the model folder or its hyperparameters file is missing.
        """
        self.name: str = ECAPA_ENCODER_NAME
        folder = paths.models_dir / ECAPA_MODEL_FOLDER
        if not (folder / _HPARAMS_FILE).is_file():
            raise EcapaModelMissingError(
                f"ECAPA-TDNN weights not found in {folder}: download them with "
                "`uv run --project system/backend python scripts/download_models.py --only ecapa`."
            )
        self._model: Any = _load_model(folder)
        logger.info("Loaded the ECAPA-TDNN speaker encoder.")

    def embed(self, clip: AudioClip) -> Embedding:
        """Compute the voiceprint of a single clip.

        Args:
            clip: Mono clip, at any sample rate; it is resampled to the model rate (16 kHz).

        Returns:
            The voiceprint, with `model` equal to `name`, 192 components and unit length.

        Raises:
            SpeakerEncoderError: If the clip is empty or too short for the model, or the model
                returns a vector that cannot be scaled to unit length.
        """
        samples = clip.to_floats()
        if not samples:
            raise SpeakerEncoderError("Cannot compute a voiceprint of an empty clip.")
        values = _l2_normalize(self._encode(samples, clip.sample_rate_hz))
        return Embedding(values=values, model=self.name)

    def score(self, enrolled: Embedding, probe: Embedding) -> float:
        """Compare two voiceprints by cosine similarity.

        Args:
            enrolled: Voiceprint stored at enrollment, from `enroll` or `embed`.
            probe: Voiceprint of the clip being verified, from `embed`.

        Returns:
            The cosine similarity, in [-1, 1].

        Raises:
            SpeakerEncoderError: If either voiceprint was not produced by this model, their
                dimensions differ, or one of them has zero length.
        """
        for embedding in (enrolled, probe):
            if embedding.model != self.name:
                raise SpeakerEncoderError(
                    f"Voiceprint of model {embedding.model!r} cannot be scored by {self.name!r}."
                )
        if enrolled.dim != probe.dim:
            raise SpeakerEncoderError(
                f"Voiceprints have different dimensions: {enrolled.dim} and {probe.dim}."
            )
        norms = _norm(enrolled.values) * _norm(probe.values)
        if norms <= 0.0:
            raise SpeakerEncoderError("Cannot score a voiceprint of zero length.")
        dot = math.fsum(a * b for a, b in zip(enrolled.values, probe.values, strict=True))
        # Rounding can push the cosine of two identical vectors just past 1.
        return max(-1.0, min(1.0, dot / norms))

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Average the unit-length voiceprints of several takes.

        Each take is scaled to unit length before averaging, so a loud or long take does not
        weigh more than the others in the enrolled voiceprint.

        Args:
            clips: At least one clip of the same speaker, at any sample rate.

        Returns:
            The component-wise mean of the voiceprints of the takes, with `model` equal to
            `name` and 192 components.

        Raises:
            SpeakerEncoderError: If `clips` is empty or any clip cannot be embedded.
        """
        if not clips:
            raise SpeakerEncoderError("Enrollment needs at least one clip.")
        voiceprints = [self.embed(clip).values for clip in clips]
        mean = tuple(
            math.fsum(column) / len(voiceprints) for column in zip(*voiceprints, strict=True)
        )
        return Embedding(values=mean, model=self.name)

    def _encode(self, samples: Sequence[float], sample_rate_hz: int) -> list[float]:
        """Run the model on the samples of one clip.

        Args:
            samples: Mono samples, at least one.
            sample_rate_hz: Sampling rate of the samples, in Hz.

        Returns:
            The raw embedding computed by the model.

        Raises:
            SpeakerEncoderError: If the model cannot process the clip, usually because it holds
                too few samples to compute a single feature frame.
        """
        import torch

        waveform = torch.tensor(samples, dtype=torch.float32)
        try:
            with torch.inference_mode():
                # The normalizer resamples to the rate the model was trained at.
                signal = self._model.audio_normalizer(waveform, sample_rate_hz)
                embedding = self._model.encode_batch(signal.unsqueeze(0))
        except RuntimeError as error:
            raise SpeakerEncoderError(
                f"The speaker model cannot process this clip: {error}"
            ) from error
        values: list[float] = embedding.flatten().tolist()
        return values


def _load_model(folder: Path) -> Any:  # noqa: ANN401
    """Load the SpeechBrain encoder from a local folder, without network or symlinks.

    Args:
        folder: Folder holding `hyperparams.yaml` and the checkpoints of the model.

    Returns:
        The SpeechBrain `EncoderClassifier`, in evaluation mode on the CPU.
    """
    from speechbrain.inference.speaker import (  # pyright: ignore[reportMissingTypeStubs]
        EncoderClassifier,
    )
    from speechbrain.utils.fetching import (  # pyright: ignore[reportMissingTypeStubs]
        LocalStrategy,
    )

    source = folder.as_posix()
    # Without a save folder and with NO_LINK, SpeechBrain reads the files in place: it writes
    # nothing and creates no symbolic links, which Windows refuses without developer mode.
    return cast(
        "Any",
        EncoderClassifier.from_hparams(  # pyright: ignore[reportUnknownMemberType]
            source=source,
            hparams_file=_HPARAMS_FILE,
            overrides={_PRETRAINED_PATH_KEY: source},
            savedir=None,
            local_strategy=LocalStrategy.NO_LINK,
            run_opts={"device": _DEVICE},
        ),
    )


def _l2_normalize(values: Sequence[float]) -> tuple[float, ...]:
    """Scale a vector to unit length.

    Args:
        values: Components of the vector.

    Returns:
        The vector divided by its Euclidean length.

    Raises:
        SpeakerEncoderError: If the vector has zero length or a component is not finite.
    """
    if not all(math.isfinite(value) for value in values):
        raise SpeakerEncoderError("The speaker model returned a voiceprint that is not finite.")
    length = _norm(values)
    if length <= 0.0:
        raise SpeakerEncoderError("The speaker model returned a voiceprint of zero length.")
    return tuple(value / length for value in values)


def _norm(values: Sequence[float]) -> float:
    """Return the Euclidean length of a vector.

    Args:
        values: Components of the vector.

    Returns:
        The length, not negative.
    """
    return math.sqrt(math.fsum(value * value for value in values))
