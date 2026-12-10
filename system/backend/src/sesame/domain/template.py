"""Gradual update of a stored voiceprint towards a new sample of the same voice.

A voice changes slowly over months, and a voiceprint taken once at enrollment drifts away from
it. After an access with a very high voice score, the stored voiceprint is moved a small step
towards the embedding of the new clip, so that it follows the voice without being taken over by
a single session (README, Security design, template update).
"""

import math

from sesame.domain.models import Embedding, ModelError


class TemplateError(ValueError):
    """Raised when two voiceprints cannot be combined or the update rate is invalid."""


def updated_template(old: Embedding, new: Embedding, rate: float) -> Embedding:
    """Move a voiceprint towards a new embedding by a weighted average, then L2 normalization.

    The result is `(1 - rate) * old + rate * new`, scaled to unit length. Normalizing keeps the
    length of the voiceprint stable over many updates, so cosine scoring sees only the change of
    direction.

    Args:
        old: The stored voiceprint.
        new: Embedding of the new clip, from the same model as `old`.
        rate: Share of `new` in the average, in [0, 1]; 0 keeps the direction of `old`.

    Returns:
        The updated voiceprint, unit length, with the model of `old`.

    Raises:
        TemplateError: If the two embeddings come from different models or have different
            lengths, if `rate` is outside [0, 1], or if the average is the zero vector.
    """
    if old.model != new.model:
        raise TemplateError(f"Cannot combine embeddings of models {old.model} and {new.model}.")
    if old.dim != new.dim:
        raise TemplateError(f"Cannot combine embeddings of lengths {old.dim} and {new.dim}.")
    # Written as a positive test so that NaN, which fails every comparison, is rejected.
    if not 0.0 <= rate <= 1.0:
        raise TemplateError(f"The update rate must be in [0, 1], got {rate}.")
    mixed = [(1.0 - rate) * a + rate * b for a, b in zip(old.values, new.values, strict=True)]
    norm = math.sqrt(math.fsum(value * value for value in mixed))
    if norm == 0.0:
        raise TemplateError("The updated voiceprint is the zero vector and has no direction.")
    try:
        return Embedding(values=tuple(value / norm for value in mixed), model=old.model)
    except ModelError as error:
        raise TemplateError("The updated voiceprint is not a valid embedding.") from error
