"""Tests for the shared domain models and their validation rules."""

import dataclasses
import math

import pytest

from sesame.domain.models import (
    LANGUAGES,
    PROSODY_BASELINE_MODEL,
    AudioClip,
    Embedding,
    ModelError,
    Outcome,
    Profile,
    Question,
    SpoofScore,
    StoredAnswer,
    StressScore,
    Transcript,
    TrueLabel,
    Word,
)

BAD_UNIT_VALUES: tuple[float, ...] = (-0.01, 1.01, math.nan, math.inf)
BLANK_STRINGS: tuple[str, ...] = ("", "   ")


VALID_ANSWER = StoredAnswer(
    question_id="q01",
    answer_hash=b"hash",
    salt=b"salt",
    embedding_ciphertext=b"cipher",
    is_duress=False,
)

VALID_PROFILE = Profile(
    id="p1",
    name_key=b"name-key",
    name_ciphertext=b"name-secret",
    language="en",
    name_embedding_ciphertext=b"name",
    prosody_baseline_ciphertext=b"prosody",
    embedding_model="ecapa",
    answers=(VALID_ANSWER,),
)


def make_answer(**overrides: object) -> StoredAnswer:
    """Copy the valid stored answer with the given fields replaced, validating again."""
    return dataclasses.replace(VALID_ANSWER, **overrides)


def make_profile(**overrides: object) -> Profile:
    """Copy the valid profile with the given fields replaced, validating again."""
    return dataclasses.replace(VALID_PROFILE, **overrides)


class TestAudioClip:
    """AudioClip packs samples as float32 bytes and checks rate and length."""

    def test_round_trip_through_floats(self) -> None:
        """Values exactly representable in float32 come back unchanged."""
        samples = (0.0, 0.5, -0.25, 1.0, -1.0)
        clip = AudioClip.from_floats(samples, 16_000)
        assert clip.to_floats() == samples

    def test_samples_are_little_endian_float32(self) -> None:
        """The byte layout is fixed so clips are portable between machines."""
        clip = AudioClip.from_floats([1.0], 16_000)
        assert clip.samples == b"\x00\x00\x80\x3f"

    def test_duration_in_seconds(self) -> None:
        """Duration is the number of samples over the sampling rate."""
        clip = AudioClip.from_floats([0.0] * 8_000, 16_000)
        assert clip.duration_s == pytest.approx(0.5)

    def test_empty_clip_is_allowed(self) -> None:
        """An empty clip is valid and lasts zero seconds."""
        clip = AudioClip(b"", 16_000)
        assert clip.duration_s == 0.0
        assert clip.to_floats() == ()

    @pytest.mark.parametrize("rate", [0, -16_000])
    def test_rejects_non_positive_rate(self, rate: int) -> None:
        """The sampling rate must be strictly positive."""
        with pytest.raises(ModelError, match="sample_rate_hz"):
            AudioClip(b"", rate)

    def test_rejects_partial_sample(self) -> None:
        """The bytes must hold a whole number of float32 samples."""
        with pytest.raises(ModelError, match="whole float32"):
            AudioClip(b"\x00\x00\x00", 16_000)

    @pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
    def test_from_floats_rejects_non_finite(self, bad: float) -> None:
        """NaN and infinities are not valid samples."""
        with pytest.raises(ModelError, match="finite"):
            AudioClip.from_floats([0.0, bad], 16_000)

    def test_is_frozen(self) -> None:
        """Clips cannot be changed after creation."""
        clip = AudioClip(b"", 16_000)
        with pytest.raises(dataclasses.FrozenInstanceError):
            clip.sample_rate_hz = 8_000  # type: ignore[misc]


class TestEmbedding:
    """Embedding holds a non-empty finite vector and the model name."""

    def test_dim_is_number_of_values(self) -> None:
        """The dimension is the length of the vector."""
        assert Embedding((0.1, 0.2, 0.3), "ecapa").dim == 3

    def test_rejects_empty_values(self) -> None:
        """A vector needs at least one component."""
        with pytest.raises(ModelError, match="values"):
            Embedding((), "ecapa")

    @pytest.mark.parametrize("bad", [math.nan, math.inf])
    def test_rejects_non_finite_values(self, bad: float) -> None:
        """NaN and infinities would break every distance computed on the vector."""
        with pytest.raises(ModelError, match="finite"):
            Embedding((0.1, bad), "ecapa")

    @pytest.mark.parametrize("model", BLANK_STRINGS)
    def test_rejects_blank_model(self, model: str) -> None:
        """The model must be named, since vectors of different models are not comparable."""
        with pytest.raises(ModelError, match="model"):
            Embedding((0.1,), model)

    def test_prosody_baseline_is_an_embedding(self) -> None:
        """A prosodic baseline uses the egemaps model name, so it is encrypted like a voiceprint."""
        baseline = Embedding((120.0, 3.5), PROSODY_BASELINE_MODEL)
        assert baseline.model == "egemaps"


class TestWord:
    """Word has text and a non-negative, ordered time span."""

    def test_accepts_valid_word(self) -> None:
        """A zero-length span at time zero is allowed."""
        assert Word("seven", 0.0, 0.0).text == "seven"

    @pytest.mark.parametrize("text", BLANK_STRINGS)
    def test_rejects_blank_text(self, text: str) -> None:
        """A word must have text."""
        with pytest.raises(ModelError, match="text"):
            Word(text, 0.0, 0.1)

    @pytest.mark.parametrize("start", [-0.1, math.nan])
    def test_rejects_negative_start(self, start: float) -> None:
        """Times are measured from the start of the clip."""
        with pytest.raises(ModelError, match="start_s"):
            Word("seven", start, 0.1)

    @pytest.mark.parametrize("end", [0.4, math.nan])
    def test_rejects_end_before_start(self, end: float) -> None:
        """A word cannot end before it starts."""
        with pytest.raises(ModelError, match="end_s"):
            Word("seven", 0.5, end)


class TestTranscript:
    """Transcript has a supported language and words in time order."""

    def test_empty_text_without_words_is_allowed(self) -> None:
        """Silence transcribes to an empty text."""
        assert Transcript("", "it").words == ()

    def test_accepts_words_in_order(self) -> None:
        """Words in time order are accepted."""
        words = (Word("one", 0.0, 0.3), Word("two", 0.3, 0.6))
        assert Transcript("one two", "en", words).words == words

    def test_rejects_unsupported_language(self) -> None:
        """Only the supported languages are accepted at runtime."""
        with pytest.raises(ModelError, match="language"):
            Transcript("bonjour", "fr")  # type: ignore[arg-type]

    def test_rejects_words_out_of_order(self) -> None:
        """Words must follow the order in which they were said."""
        words = (Word("two", 0.3, 0.6), Word("one", 0.0, 0.3))
        with pytest.raises(ModelError, match="time order"):
            Transcript("two one", "en", words)


class TestScores:
    """Spoof and stress scores are in [0, 1]."""

    @pytest.mark.parametrize("value", [0.0, 0.5, 1.0])
    def test_accepts_unit_interval(self, value: float) -> None:
        """Both bounds are included."""
        assert SpoofScore(value).bonafide_prob == value
        assert StressScore(value).value == value

    @pytest.mark.parametrize("value", BAD_UNIT_VALUES)
    def test_spoof_rejects_out_of_range(self, value: float) -> None:
        """A probability outside [0, 1], or NaN, is rejected."""
        with pytest.raises(ModelError, match="bonafide_prob"):
            SpoofScore(value)

    @pytest.mark.parametrize("value", BAD_UNIT_VALUES)
    def test_stress_rejects_out_of_range(self, value: float) -> None:
        """A stress score outside [0, 1], or NaN, is rejected."""
        with pytest.raises(ModelError, match="value"):
            StressScore(value)


class TestQuestionAndOutcome:
    """Question needs every text; Language, Outcome and TrueLabel have fixed members."""

    def test_languages(self) -> None:
        """English and Italian are supported, English first as the default."""
        assert LANGUAGES == ("en", "it")

    def test_outcome_members(self) -> None:
        """A verification ends in exactly one of three outcomes."""
        assert [outcome.value for outcome in Outcome] == ["accept", "reject", "alarm"]

    def test_true_label_members(self) -> None:
        """A demo attempt is genuine or one of three attacks, as in the attempts table."""
        assert [label.value for label in TrueLabel] == ["genuine", "impostor", "replay", "clone"]

    def test_true_label_from_stored_value(self) -> None:
        """A label read back from the store as text becomes the same member."""
        assert TrueLabel("replay") is TrueLabel.REPLAY
        with pytest.raises(ValueError):
            TrueLabel("unknown")

    @pytest.mark.parametrize("field_name", ["id", "text_en", "text_it"])
    @pytest.mark.parametrize("blank", BLANK_STRINGS)
    def test_rejects_blank_field(self, field_name: str, blank: str) -> None:
        """Every question has an identifier and both translations."""
        fields = {"id": "q01", "text_en": "Pet's name?", "text_it": "Nome dell'animale?"}
        fields[field_name] = blank
        with pytest.raises(ModelError, match=field_name):
            Question(**fields)


class TestStoredAnswer:
    """StoredAnswer needs its identifier, hash and salt."""

    def test_embedding_ciphertext_is_optional(self) -> None:
        """An answer may be stored without a voice embedding."""
        assert make_answer(embedding_ciphertext=None).embedding_ciphertext is None

    @pytest.mark.parametrize("blank", BLANK_STRINGS)
    def test_rejects_blank_question_id(self, blank: str) -> None:
        """The answer must point to a question."""
        with pytest.raises(ModelError, match="question_id"):
            make_answer(question_id=blank)

    @pytest.mark.parametrize("field_name", ["answer_hash", "salt", "embedding_ciphertext"])
    def test_rejects_empty_bytes(self, field_name: str) -> None:
        """Hash, salt and a present ciphertext must not be empty."""
        with pytest.raises(ModelError, match=field_name):
            make_answer(**{field_name: b""})

    def test_repr_hides_secrets(self) -> None:
        """Hashes and ciphertexts must not leak into logs through repr."""
        text = repr(make_answer())
        assert "question_id='q01'" in text
        for secret in ("hash", "salt", "cipher"):
            assert secret not in text


class TestProfile:
    """Profile checks identifiers, ciphertexts, language and answers."""

    def test_accepts_regular_and_duress_answer_to_same_question(self) -> None:
        """The duress answer is an alternative answer to an enrolled question."""
        answers = (make_answer(), make_answer(is_duress=True, embedding_ciphertext=None))
        assert make_profile(answers=answers).answers == answers

    @pytest.mark.parametrize("field_name", ["id", "embedding_model"])
    @pytest.mark.parametrize("blank", BLANK_STRINGS)
    def test_rejects_blank_string(self, field_name: str, blank: str) -> None:
        """Identifier and model must not be blank."""
        with pytest.raises(ModelError, match=field_name):
            make_profile(**{field_name: blank})

    @pytest.mark.parametrize(
        "field_name",
        [
            "name_key",
            "name_ciphertext",
            "name_embedding_ciphertext",
            "prosody_baseline_ciphertext",
        ],
    )
    def test_rejects_empty_bytes(self, field_name: str) -> None:
        """The name key and every encrypted field must be present."""
        with pytest.raises(ModelError, match=field_name):
            make_profile(**{field_name: b""})

    def test_rejects_unsupported_language(self) -> None:
        """Only the supported languages are accepted at runtime."""
        with pytest.raises(ModelError, match="language"):
            make_profile(language="de")

    def test_rejects_no_answers(self) -> None:
        """A profile without answers could never pass the content check."""
        with pytest.raises(ModelError, match="answers"):
            make_profile(answers=())

    def test_rejects_duplicate_answer(self) -> None:
        """Two regular answers to the same question would be ambiguous."""
        with pytest.raises(ModelError, match="repeat"):
            make_profile(answers=(make_answer(), make_answer(salt=b"other")))

    def test_repr_hides_name(self) -> None:
        """Neither form of the claimed name leaks into logs through repr."""
        text = repr(make_profile())
        assert "id='p1'" in text
        assert "name-key" not in text
        assert "name-secret" not in text
