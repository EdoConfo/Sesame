"""Contract of the speaker encoder, which turns speech into voiceprints and compares them.

The same contract covers both families of speaker models used by the system: neural encoders
such as ECAPA-TDNN, whose voiceprint is a fixed-length embedding compared by cosine similarity,
and the GMM-UBM baseline, whose voiceprint is a speaker model flattened into a vector and
compared by log-likelihood ratio. Services depend only on this protocol, so the two can be
swapped through the configuration and evaluated on the same data.
"""

from collections.abc import Sequence
from typing import Protocol

from sesame.domain.models import AudioClip, Embedding


class SpeakerEncoderError(ValueError):
    """Raised when an encoder cannot embed, enroll or compare the input it was given."""


class SpeakerEncoder(Protocol):
    """Computes voiceprints from speech and scores how likely two of them share a speaker.

    Implementations must be deterministic for a given model: the same clip always gives the same
    embedding, and the same pair of embeddings always gives the same score.

    Attributes:
        name: Name of the model, never blank. It is stored as the `model` of every embedding the
            encoder produces, so that voiceprints of different models are never compared.
    """

    name: str

    def embed(self, clip: AudioClip) -> Embedding:
        """Compute the voiceprint of a single clip.

        Args:
            clip: Speech of one speaker, mono.

        Returns:
            The voiceprint, with `model` equal to `name` and a dimension fixed by the model.

        Raises:
            SpeakerEncoderError: If the clip holds too little audio to compute a voiceprint.
        """
        ...

    def score(self, enrolled: Embedding, probe: Embedding) -> float:
        """Score how likely two voiceprints come from the same speaker.

        Higher means more likely the same speaker. The scale depends on the model (cosine
        similarity in [-1, 1] for neural encoders, an unbounded log-likelihood ratio for
        GMM-UBM), so thresholds are set per model and the score is never read as a probability.

        Args:
            enrolled: Voiceprint stored at enrollment, from `enroll` or `embed`.
            probe: Voiceprint of the clip being verified, from `embed`.

        Returns:
            The similarity score, a finite number.

        Raises:
            SpeakerEncoderError: If either voiceprint was not produced by this model or their
                dimensions differ.
        """
        ...

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Build the enrolled voiceprint of a speaker from several takes.

        Several takes are combined because a voiceprint from a single clip is too unstable to
        serve as the reference for every later verification.

        Args:
            clips: At least one clip, all of the same speaker, mono.

        Returns:
            The enrolled voiceprint, with `model` equal to `name` and the same dimension as the
            voiceprints returned by `embed`.

        Raises:
            SpeakerEncoderError: If `clips` is empty or any clip holds too little audio to
                compute a voiceprint.
        """
        ...
