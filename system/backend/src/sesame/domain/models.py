"""Immutable data types shared by every port, adapter and service.

All models are frozen dataclasses built on the standard library only. Each one checks its own
invariants when it is created and raises `ModelError` if they do not hold, so code that receives
a model can trust it without checking again.
"""

import math
import sys
from array import array
from collections.abc import Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Final, Literal, get_args

Language = Literal["en", "it"]
"""User-facing language: English by default, Italian selectable."""

LANGUAGES: Final[tuple[Language, ...]] = get_args(Language)
"""Every supported language code, in declaration order."""

PROSODY_BASELINE_MODEL: Final = "egemaps"
"""Model name of the `Embedding` that holds a prosodic baseline.

The baseline is stored as an embedding so that the same cipher protects it as the voiceprints.
"""

# Samples are float32, as produced by the decoders and expected by the models.
_SAMPLE_TYPECODE: Final = "f"
_SAMPLE_BYTES: Final = array(_SAMPLE_TYPECODE).itemsize


class ModelError(ValueError):
    """Raised when a domain model is built with values that break its invariants."""


class Outcome(StrEnum):
    """Final decision of a verification, revealed only at the end."""

    ACCEPT = "accept"
    REJECT = "reject"
    ALARM = "alarm"


class TrueLabel(StrEnum):
    """Ground truth of a demo attempt, attached afterwards to measure error rates.

    The values are the ones allowed by the `true_label` column of the `attempts` table, so a
    label can be stored as its value without conversion.
    """

    GENUINE = "genuine"
    """The claimed person was really speaking."""

    IMPOSTOR = "impostor"
    """Another person spoke live, claiming the name."""

    REPLAY = "replay"
    """A recording of the claimed person was played back."""

    CLONE = "clone"
    """A synthetic voice imitated the claimed person."""


def _require_non_empty(value: str, name: str) -> None:
    """Reject a string that is empty or made only of whitespace.

    Args:
        value: The string to check.
        name: Field name used in the error message.

    Raises:
        ModelError: If `value` is blank.
    """
    if not value.strip():
        raise ModelError(f"{name} must not be empty")


def _require_bytes(value: bytes, name: str) -> None:
    """Reject an empty byte string.

    Args:
        value: The bytes to check.
        name: Field name used in the error message.

    Raises:
        ModelError: If `value` is empty.
    """
    if not value:
        raise ModelError(f"{name} must not be empty")


def _require_unit_interval(value: float, name: str) -> None:
    """Reject a value outside [0, 1], NaN included.

    Args:
        value: The number to check.
        name: Field name used in the error message.

    Raises:
        ModelError: If `value` is not in [0, 1].
    """
    # Written as a positive test so that NaN, which fails every comparison, is rejected.
    if not 0.0 <= value <= 1.0:
        raise ModelError(f"{name} must be in [0, 1], got {value}")


def _require_language(value: str, name: str) -> None:
    """Reject a language code that is not supported.

    Args:
        value: The language code to check.
        name: Field name used in the error message.

    Raises:
        ModelError: If `value` is not one of `LANGUAGES`.
    """
    # Literal types are not enforced at runtime, and values may come from storage or requests.
    if value not in LANGUAGES:
        raise ModelError(f"{name} must be one of {LANGUAGES}, got {value!r}")


def _require_finite(values: Iterable[float], name: str) -> None:
    """Reject a sequence that contains NaN or an infinity.

    Args:
        values: The numbers to check.
        name: Field name used in the error message.

    Raises:
        ModelError: If any value is not finite.
    """
    if not all(math.isfinite(value) for value in values):
        raise ModelError(f"{name} must contain only finite numbers")


@dataclass(frozen=True, slots=True)
class AudioClip:
    """A mono audio clip stored as raw PCM float32 samples.

    Samples are kept as little-endian bytes rather than a tuple of floats: a few seconds of
    16 kHz audio is tens of thousands of samples, and bytes are compact, hashable and passed to
    the decoders and models without conversion. Use `from_floats` and `to_floats` to convert.

    Attributes:
        samples: PCM float32 mono samples, little-endian, nominally in [-1, 1]. May be empty.
        sample_rate_hz: Sampling rate in hertz, strictly positive.
    """

    samples: bytes = field(repr=False)
    sample_rate_hz: int

    def __post_init__(self) -> None:
        """Check the sampling rate and that the bytes hold whole samples.

        Raises:
            ModelError: If the sampling rate is not positive or the length of `samples` is not
                a multiple of the size of a float32 sample.
        """
        if self.sample_rate_hz <= 0:
            raise ModelError(f"sample_rate_hz must be positive, got {self.sample_rate_hz}")
        if len(self.samples) % _SAMPLE_BYTES:
            raise ModelError(f"samples must hold whole float32 values ({_SAMPLE_BYTES} bytes each)")

    @classmethod
    def from_floats(cls, samples: Iterable[float], sample_rate_hz: int) -> "AudioClip":
        """Build a clip from floating point samples.

        Args:
            samples: Mono samples, nominally in [-1, 1].
            sample_rate_hz: Sampling rate in hertz, strictly positive.

        Returns:
            The clip, with the samples packed as little-endian float32.

        Raises:
            ModelError: If a sample is not finite or the sampling rate is not positive.
        """
        packed = array(_SAMPLE_TYPECODE, samples)
        _require_finite(packed, "samples")
        if sys.byteorder == "big":
            packed.byteswap()
        return cls(samples=packed.tobytes(), sample_rate_hz=sample_rate_hz)

    def to_floats(self) -> tuple[float, ...]:
        """Unpack the samples.

        Returns:
            The samples as floats, in time order.
        """
        unpacked = array(_SAMPLE_TYPECODE)
        unpacked.frombytes(self.samples)
        if sys.byteorder == "big":
            unpacked.byteswap()
        return tuple(unpacked)

    @property
    def duration_s(self) -> float:
        """Length of the clip, in seconds."""
        return len(self.samples) / _SAMPLE_BYTES / self.sample_rate_hz


@dataclass(frozen=True, slots=True)
class Embedding:
    """A fixed-length vector produced by a model, such as a voiceprint or a prosodic baseline.

    Attributes:
        values: The vector components, all finite, at least one.
        model: Name of the model that produced the vector; vectors of different models are not
            comparable.
    """

    values: tuple[float, ...] = field(repr=False)
    model: str

    def __post_init__(self) -> None:
        """Check that the vector is non-empty and finite and the model is named.

        Raises:
            ModelError: If `values` is empty or not finite, or `model` is blank.
        """
        if not self.values:
            raise ModelError("values must not be empty")
        _require_finite(self.values, "values")
        _require_non_empty(self.model, "model")

    @property
    def dim(self) -> int:
        """Number of components of the vector."""
        return len(self.values)


@dataclass(frozen=True, slots=True)
class Word:
    """One recognized word with its position in the clip.

    Attributes:
        text: The word as recognized, not blank.
        start_s: Start time from the beginning of the clip, in seconds, at least 0.
        end_s: End time from the beginning of the clip, in seconds, at least `start_s`.
    """

    text: str
    start_s: float
    end_s: float

    def __post_init__(self) -> None:
        """Check the text and the time span.

        Raises:
            ModelError: If `text` is blank, `start_s` is negative or `end_s` precedes it.
        """
        _require_non_empty(self.text, "text")
        if not self.start_s >= 0.0:
            raise ModelError(f"start_s must be at least 0, got {self.start_s}")
        if not self.start_s <= self.end_s:
            raise ModelError(f"end_s ({self.end_s}) must not precede start_s ({self.start_s})")


@dataclass(frozen=True, slots=True)
class Transcript:
    """The text recognized in a clip.

    Attributes:
        text: The full recognized text; empty when nothing was said.
        language: Language the clip was transcribed in.
        words: The recognized words with timings, in time order; may be empty when the
            recognizer gives no timings.
    """

    text: str
    language: Language
    words: tuple[Word, ...] = ()

    def __post_init__(self) -> None:
        """Check the language and the order of the words.

        Raises:
            ModelError: If `language` is not supported or the words are not in time order.
        """
        _require_language(self.language, "language")
        starts = [word.start_s for word in self.words]
        if starts != sorted(starts):
            raise ModelError("words must be in time order")


@dataclass(frozen=True, slots=True)
class SpoofScore:
    """Output of the anti-spoofing check for one clip.

    Attributes:
        bonafide_prob: Probability that the clip is a live human voice, in [0, 1].
    """

    bonafide_prob: float

    def __post_init__(self) -> None:
        """Check the probability range.

        Raises:
            ModelError: If `bonafide_prob` is not in [0, 1].
        """
        _require_unit_interval(self.bonafide_prob, "bonafide_prob")


@dataclass(frozen=True, slots=True)
class StressScore:
    """Output of the stress check for one clip.

    Attributes:
        value: How far the prosody departs from the calm baseline, in [0, 1]; 0 is calm.
    """

    value: float

    def __post_init__(self) -> None:
        """Check the score range.

        Raises:
            ModelError: If `value` is not in [0, 1].
        """
        _require_unit_interval(self.value, "value")


@dataclass(frozen=True, slots=True)
class Question:
    """A personal question of the pool, in every supported language.

    Attributes:
        id: Stable identifier of the question, not blank.
        text_en: The question in English, not blank.
        text_it: The question in Italian, not blank.
    """

    id: str
    text_en: str
    text_it: str

    def __post_init__(self) -> None:
        """Check that the identifier and both texts are present.

        Raises:
            ModelError: If any field is blank.
        """
        _require_non_empty(self.id, "id")
        _require_non_empty(self.text_en, "text_en")
        _require_non_empty(self.text_it, "text_it")


@dataclass(frozen=True, slots=True)
class StoredAnswer:
    """The stored form of one enrolled answer: never the answer itself.

    Attributes:
        question_id: Identifier of the question answered, not blank.
        answer_hash: scrypt hash of the normalized answer, not empty.
        salt: Salt used for `answer_hash`, not empty.
        embedding_ciphertext: Encrypted voice embedding of the spoken answer, or None when no
            voice check is made on it; not empty when present.
        is_duress: True for the duress answer, which accepts with a silent alarm.
    """

    question_id: str
    answer_hash: bytes = field(repr=False)
    salt: bytes = field(repr=False)
    embedding_ciphertext: bytes | None = field(repr=False)
    is_duress: bool

    def __post_init__(self) -> None:
        """Check that the identifier, hash, salt and ciphertext are present.

        Raises:
            ModelError: If any of them is empty.
        """
        _require_non_empty(self.question_id, "question_id")
        _require_bytes(self.answer_hash, "answer_hash")
        _require_bytes(self.salt, "salt")
        if self.embedding_ciphertext is not None:
            _require_bytes(self.embedding_ciphertext, "embedding_ciphertext")


@dataclass(frozen=True, slots=True)
class Profile:
    """An enrolled user, with no raw audio, no answer and no name in clear text.

    Attributes:
        id: Stable identifier of the profile, not blank.
        name_key: Keyed hash (HMAC) of the normalized claimed name, used to find the profile
            from a claim; not empty.
        name_ciphertext: Encrypted normalized claimed name, read only to list users in the
            admin panel; not empty.
        language: The user's preferred language.
        name_embedding_ciphertext: Encrypted name voiceprint, not empty.
        prosody_baseline_ciphertext: Encrypted prosodic baseline, an `Embedding` with model
            `PROSODY_BASELINE_MODEL`; not empty.
        embedding_model: Name of the model that produced the voice embeddings, not blank.
        answers: The enrolled answers, at least one, with at most one regular and one duress
            answer per question.
    """

    id: str
    name_key: bytes = field(repr=False)
    name_ciphertext: bytes = field(repr=False)
    language: Language
    name_embedding_ciphertext: bytes = field(repr=False)
    prosody_baseline_ciphertext: bytes = field(repr=False)
    embedding_model: str
    answers: tuple[StoredAnswer, ...] = field(repr=False)

    def __post_init__(self) -> None:
        """Check the identifier, the name key, the ciphertexts, the language and the answers.

        Raises:
            ModelError: If a field is blank or empty, the language is not supported, or two
                answers share the same question and kind.
        """
        _require_non_empty(self.id, "id")
        _require_bytes(self.name_key, "name_key")
        _require_bytes(self.name_ciphertext, "name_ciphertext")
        _require_language(self.language, "language")
        _require_bytes(self.name_embedding_ciphertext, "name_embedding_ciphertext")
        _require_bytes(self.prosody_baseline_ciphertext, "prosody_baseline_ciphertext")
        _require_non_empty(self.embedding_model, "embedding_model")
        if not self.answers:
            raise ModelError("answers must not be empty")
        keys = [(answer.question_id, answer.is_duress) for answer in self.answers]
        if len(set(keys)) != len(keys):
            raise ModelError("answers must not repeat the same question and kind")
