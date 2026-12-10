"""Tests for the gradual update of a stored voiceprint."""

import math

import pytest

from sesame.domain.models import Embedding
from sesame.domain.template import TemplateError, updated_template

MODEL = "ecapa"


def _unit(*values: float) -> Embedding:
    """Build a unit-length embedding of `MODEL` pointing like `values`.

    Args:
        values: The direction of the embedding, not all zero.

    Returns:
        The embedding, scaled to unit length.
    """
    norm = math.sqrt(math.fsum(value * value for value in values))
    return Embedding(values=tuple(value / norm for value in values), model=MODEL)


def _length(embedding: Embedding) -> float:
    """Return the Euclidean length of an embedding."""
    return math.sqrt(math.fsum(value * value for value in embedding.values))


def test_rate_zero_keeps_the_template_unchanged() -> None:
    """With no weight on the new sample, a unit voiceprint comes back as it was."""
    old = _unit(0.6, 0.8, 0.0)
    updated = updated_template(old, _unit(0.0, 0.0, 1.0), 0.0)
    assert updated.values == pytest.approx(old.values)
    assert updated.model == MODEL


def test_rate_one_takes_the_new_direction() -> None:
    """With all the weight on the new sample, the voiceprint becomes its direction."""
    new = Embedding(values=(0.0, 3.0, 4.0), model=MODEL)
    updated = updated_template(_unit(1.0, 0.0, 0.0), new, 1.0)
    assert updated.values == pytest.approx((0.0, 0.6, 0.8))


def test_update_is_a_weighted_average_then_normalized() -> None:
    """The result is the weighted average of the two vectors, scaled to unit length."""
    old = Embedding(values=(1.0, 0.0), model=MODEL)
    new = Embedding(values=(0.0, 1.0), model=MODEL)
    updated = updated_template(old, new, 0.25)
    norm = math.hypot(0.75, 0.25)
    assert updated.values == pytest.approx((0.75 / norm, 0.25 / norm))
    assert _length(updated) == pytest.approx(1.0)


def test_small_rate_moves_the_template_slightly() -> None:
    """A small rate moves the voiceprint towards the new sample, but stays near the old one."""
    old = _unit(1.0, 0.0, 0.0)
    new = _unit(0.0, 1.0, 0.0)
    updated = updated_template(old, new, 0.1)

    def cosine(a: Embedding, b: Embedding) -> float:
        return math.fsum(x * y for x, y in zip(a.values, b.values, strict=True))

    assert cosine(updated, new) > cosine(old, new)
    assert cosine(updated, old) > cosine(updated, new)


def test_unnormalized_inputs_give_a_unit_template() -> None:
    """Embeddings of any length give a unit voiceprint, so repeated updates stay stable."""
    old = Embedding(values=(2.0, 2.0), model=MODEL)
    new = Embedding(values=(5.0, -1.0), model=MODEL)
    assert _length(updated_template(old, new, 0.3)) == pytest.approx(1.0)


def test_different_models_are_refused() -> None:
    """Embeddings of different models live in different spaces and cannot be averaged."""
    old = _unit(1.0, 0.0)
    new = Embedding(values=(1.0, 0.0), model="gmm-ubm")
    with pytest.raises(TemplateError):
        updated_template(old, new, 0.1)


def test_different_lengths_are_refused() -> None:
    """Embeddings of different lengths cannot be averaged."""
    with pytest.raises(TemplateError):
        updated_template(_unit(1.0, 0.0), _unit(1.0, 0.0, 0.0), 0.1)


@pytest.mark.parametrize("rate", [-0.1, 1.1, math.nan, math.inf])
def test_rate_outside_the_unit_interval_is_refused(rate: float) -> None:
    """The rate is a share, so it must lie in [0, 1]."""
    with pytest.raises(TemplateError):
        updated_template(_unit(1.0, 0.0), _unit(0.0, 1.0), rate)


def test_opposite_vectors_averaging_to_zero_are_refused() -> None:
    """An average with no direction cannot be normalized into a voiceprint."""
    with pytest.raises(TemplateError):
        updated_template(_unit(1.0, 0.0), _unit(-1.0, 0.0), 0.5)


def test_template_error_is_a_value_error() -> None:
    """Callers that catch value errors also catch a refused update."""
    assert issubclass(TemplateError, ValueError)
