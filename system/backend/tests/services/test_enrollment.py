"""Tests for the enrollment use case, with the fake adapters only."""

import logging
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace

import pytest

from sesame.adapters.asr.fake import FakeTranscriber
from sesame.adapters.audio.fake import FakeAudioDecoder, FakeVoiceActivityDetector
from sesame.adapters.crypto.fake import (
    FakeAnswerHasher,
    FakeEmbeddingCipher,
    FakeNameCipher,
    FakeNameKeyer,
)
from sesame.adapters.prosody.fake import FakeStressDetector
from sesame.adapters.speaker.fake import FakeSpeakerEncoder
from sesame.adapters.storage.memory import MemoryProfileStore
from sesame.config import Settings, load_settings
from sesame.domain.models import PROSODY_BASELINE_MODEL, AudioClip, Embedding, Profile, Question
from sesame.domain.questions import QuestionPoolError
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from sesame.services.analysis import ClipAnalysis
from sesame.services.enrollment import (
    AnswerExistsError,
    AnswerNotFoundError,
    AssignedQuestion,
    ClipTooShortError,
    DuplicateNameError,
    EmptyAnswerError,
    EnrollmentNotFoundError,
    EnrollmentService,
    IncompleteEnrollmentError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidNameError,
    SilentClipError,
    TakeNotFoundError,
    TooManyTakesError,
    UnknownQuestionError,
)
from tests.audio_fixtures import concat, silence, to_wav_bytes, tone

POOL_IDS = ("q01", "q02", "q03", "q04", "q05")
POOL = tuple(
    Question(id=question_id, text_en=f"English {question_id}?", text_it=f"Italiano {question_id}?")
    for question_id in POOL_IDS
)
# Two questions keep the tests fast: the fake encoder runs a pure Python filter bank.
ASSIGNED = 2
NAME = "Mario Rossi"
SEED = 7
CLIP_S = 1.0
# Distinct frequencies give each test clip its own transcript and its own voice embedding.
NAME_TAKE_HZ = (220.0, 230.0, 240.0, 250.0, 260.0, 270.0)
ANSWER_HZ = 600.0
ANSWER_STEP_HZ = 50.0
SECOND_ANSWER_HZ = 1500.0
# Starting value of the test clock, in seconds: any value works, as only differences count.
CLOCK_START_S = 1000.0


class FakeClock:
    """Clock that moves only when a test advances it, so that no test has to sleep."""

    def __init__(self) -> None:
        """Start the clock at `CLOCK_START_S`."""
        self.now: float = CLOCK_START_S

    def __call__(self) -> float:
        """Return the current time, in seconds."""
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the clock forward by `seconds`."""
        self.now += seconds


@dataclass
class Fakes:
    """The fake adapters behind a service, kept so that tests can script and inspect them."""

    transcriber: FakeTranscriber
    store: MemoryProfileStore
    decoder: FakeAudioDecoder
    vad: FakeVoiceActivityDetector
    stress: FakeStressDetector
    cipher: FakeEmbeddingCipher
    hasher: FakeAnswerHasher
    keyer: FakeNameKeyer
    name_cipher: FakeNameCipher
    settings: Settings
    clock: FakeClock


@pytest.fixture
def settings() -> Settings:
    """Return the default settings with fewer assigned questions."""
    loaded = load_settings()
    return replace(loaded, questions=replace(loaded.questions, assigned_per_user=ASSIGNED))


@pytest.fixture
def fakes(settings: Settings) -> Fakes:
    """Return a fresh set of fake adapters."""
    return Fakes(
        transcriber=FakeTranscriber(),
        store=MemoryProfileStore(),
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        cipher=FakeEmbeddingCipher(),
        hasher=FakeAnswerHasher(),
        keyer=FakeNameKeyer(),
        name_cipher=FakeNameCipher(),
        settings=settings,
        clock=FakeClock(),
    )


def _service(
    fakes: Fakes,
    pool: tuple[Question, ...] = POOL,
    encoder: SpeakerEncoder | None = None,
    demo_mode: Callable[[], bool] | None = None,
) -> EnrollmentService:
    """Build the service on the fakes with a seeded random generator."""
    return EnrollmentService(
        encoder=FakeSpeakerEncoder() if encoder is None else encoder,
        transcriber=fakes.transcriber,
        decoder=fakes.decoder,
        vad=fakes.vad,
        stress=fakes.stress,
        store=fakes.store,
        cipher=fakes.cipher,
        hasher=fakes.hasher,
        name_keyer=fakes.keyer,
        name_cipher=fakes.name_cipher,
        settings=fakes.settings,
        rng=random.Random(SEED),
        pool=pool,
        clock=fakes.clock,
        demo_mode=demo_mode,
    )


@pytest.fixture
def service(fakes: Fakes) -> EnrollmentService:
    """Return the service on the fakes."""
    return _service(fakes)


def _wav(freq_hz: float) -> bytes:
    """Return a one-second tone as WAV bytes."""
    return to_wav_bytes(tone(freq_hz, CLIP_S))


def _speech(fakes: Fakes, data: bytes) -> AudioClip:
    """Return the clip the service hands to the models for an upload."""
    return fakes.vad.trim(fakes.decoder.decode(data, fakes.settings.audio.sample_rate_hz))


def _answer(fakes: Fakes, freq_hz: float, text: str) -> bytes:
    """Return an answer upload whose transcript is scripted as `text`."""
    data = _wav(freq_hz)
    fakes.transcriber.register(_speech(fakes, data), text)
    return data


def _add_takes(service: EnrollmentService, enrollment_id: str, count: int) -> None:
    """Add `count` name takes, each a different tone."""
    for freq_hz in NAME_TAKE_HZ[:count]:
        service.add_name_take(enrollment_id, _wav(freq_hz))


def _add_answers(
    service: EnrollmentService, fakes: Fakes, enrollment_id: str, question_ids: tuple[str, ...]
) -> None:
    """Answer every question with a distinct tone and the text `"answer <index>"`."""
    for index, question_id in enumerate(question_ids):
        data = _answer(fakes, ANSWER_HZ + index * ANSWER_STEP_HZ, f"Answer {index}.")
        service.add_answer(enrollment_id, question_id, data)


def _enroll(service: EnrollmentService, fakes: Fakes, name: str = NAME) -> Profile:
    """Run a complete enrollment and return the stored profile."""
    started = service.start(name, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    profile_id = service.finish(started.enrollment_id)
    (profile,) = [p for p in fakes.store.list_profiles() if p.id == profile_id]
    return profile


def test_start_assigns_questions_from_the_pool(service: EnrollmentService) -> None:
    """The questions are drawn from the pool as `questions.assign` draws them."""
    started = service.start(NAME, "en")
    expected = random.Random(SEED).sample(list(POOL_IDS), ASSIGNED)
    assert started.question_ids == tuple(expected)
    assert started.enrollment_id


@pytest.mark.parametrize(
    ("language", "prefix"), [("en", "English"), ("it", "Italiano")], ids=["en", "it"]
)
def test_start_returns_question_texts_in_the_language(
    service: EnrollmentService, language: str, prefix: str
) -> None:
    """Each assigned question comes with its text in the enrollment language, in draw order."""
    started = service.start(NAME, language)
    assert started.questions == tuple(
        AssignedQuestion(id=question_id, text=f"{prefix} {question_id}?")
        for question_id in started.question_ids
    )


def test_start_rejects_blank_name(service: EnrollmentService) -> None:
    """A name made only of punctuation normalizes to nothing and is rejected."""
    with pytest.raises(InvalidNameError):
        service.start(" '- ", "en")


def test_start_rejects_name_with_no_sound(service: EnrollmentService) -> None:
    """A name left empty by the phonetic rules cannot give a key and is rejected."""
    with pytest.raises(InvalidNameError):
        service.start("H. H.", "en")


def test_start_rejects_unknown_language(service: EnrollmentService) -> None:
    """Only the supported languages are accepted."""
    with pytest.raises(InvalidLanguageError):
        service.start(NAME, "fr")


def test_start_rejects_pool_too_small(fakes: Fakes) -> None:
    """A pool smaller than the assigned count cannot serve an enrollment."""
    with pytest.raises(QuestionPoolError):
        _service(fakes, pool=POOL[:1]).start(NAME, "en")


def test_finish_stores_profile_without_name_in_clear(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """The profile holds the key of the phonetic name and the encryption of the normalized one."""
    profile = _enroll(service, fakes, "  Mario  ROSSI ")
    assert profile.name_key == fakes.keyer.name_key("mario rosi")
    assert fakes.name_cipher.decrypt_name(profile.name_ciphertext) == "mario rossi"
    assert b"mario" not in profile.name_ciphertext
    assert profile.language == "en"
    assert profile.embedding_model == FakeSpeakerEncoder().name


def test_finish_stores_name_voiceprint_from_the_takes(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """The stored voiceprint is the encoder's enrollment of the trimmed takes."""
    profile = _enroll(service, fakes)
    takes = fakes.settings.speaker.enrollment_takes.min
    clips = [_speech(fakes, _wav(freq_hz)) for freq_hz in NAME_TAKE_HZ[:takes]]
    expected = FakeSpeakerEncoder().enroll(clips)
    assert fakes.cipher.decrypt(profile.name_embedding_ciphertext) == expected


def test_answers_are_hashed_with_their_own_embedding(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """Each answer is normalized and hashed, and carries the embedding of its own clip."""
    profile = _enroll(service, fakes)
    started_ids = [answer.question_id for answer in profile.answers]
    assert len(started_ids) == ASSIGNED
    encoder = FakeSpeakerEncoder()
    for index, answer in enumerate(profile.answers):
        assert fakes.hasher.verify(f"answer {index}", answer.salt, answer.answer_hash)
        assert answer.embedding_ciphertext is not None
        clip = _speech(fakes, _wav(ANSWER_HZ + index * ANSWER_STEP_HZ))
        assert fakes.cipher.decrypt(answer.embedding_ciphertext) == encoder.embed(clip)


def test_baseline_is_mean_of_all_clips_in_sorted_feature_order(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """The baseline averages the features of every clip, in sorted feature-name order."""
    profile = _enroll(service, fakes)
    takes = fakes.settings.speaker.enrollment_takes.min
    frequencies = [*NAME_TAKE_HZ[:takes]] + [
        ANSWER_HZ + index * ANSWER_STEP_HZ for index in range(ASSIGNED)
    ]
    features = [fakes.stress.features(_speech(fakes, _wav(f))) for f in frequencies]
    names = sorted(features[0])
    baseline = fakes.cipher.decrypt(profile.prosody_baseline_ciphertext)
    assert baseline.model == PROSODY_BASELINE_MODEL
    assert baseline.values == pytest.approx(
        [sum(clip[name] for clip in features) / len(features) for name in names]
    )
    # Verification rebuilds the mapping from the sorted names: it must give a calm score.
    rebuilt = dict(zip(names, baseline.values, strict=True))
    assert fakes.stress.score(_speech(fakes, _wav(NAME_TAKE_HZ[0])), rebuilt).value < 1.0


def test_number_words_are_hashed_as_digits(service: EnrollmentService, fakes: Fakes) -> None:
    """A spoken number is normalized before hashing, so it matches however it is written."""
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    first, *others = started.question_ids
    service.add_answer(started.enrollment_id, first, _answer(fakes, SECOND_ANSWER_HZ, "Seven"))
    _add_answers(service, fakes, started.enrollment_id, tuple(others))
    service.finish(started.enrollment_id)
    (profile,) = fakes.store.list_profiles()
    stored = profile.answers[0]
    assert stored.question_id == first
    assert fakes.hasher.verify("7", stored.salt, stored.answer_hash)


def test_answer_to_unassigned_question_is_rejected(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """Only the assigned questions can be answered."""
    started = service.start(NAME, "en")
    other = next(q for q in POOL_IDS if q not in started.question_ids)
    with pytest.raises(UnknownQuestionError):
        service.add_answer(started.enrollment_id, other, _answer(fakes, ANSWER_HZ, "Rome"))


def test_second_regular_answer_is_rejected(service: EnrollmentService, fakes: Fakes) -> None:
    """A question gets one regular answer."""
    started = service.start(NAME, "en")
    question_id = started.question_ids[0]
    service.add_answer(started.enrollment_id, question_id, _answer(fakes, ANSWER_HZ, "Rome"))
    with pytest.raises(AnswerExistsError):
        service.add_answer(
            started.enrollment_id, question_id, _answer(fakes, SECOND_ANSWER_HZ, "Milan")
        )


def test_unrecognized_answer_is_rejected(service: EnrollmentService) -> None:
    """An answer with no recognized words cannot be hashed."""
    started = service.start(NAME, "en")
    with pytest.raises(EmptyAnswerError):
        service.add_answer(started.enrollment_id, started.question_ids[0], _wav(ANSWER_HZ))


def test_silent_take_is_rejected(service: EnrollmentService) -> None:
    """A take with no speech is rejected and not counted."""
    started = service.start(NAME, "en")
    with pytest.raises(SilentClipError):
        service.add_name_take(started.enrollment_id, to_wav_bytes(silence(CLIP_S)))
    assert service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0])).name_takes == 1


def test_too_short_take_is_rejected(service: EnrollmentService, fakes: Fakes) -> None:
    """A take with less speech than the minimum is rejected."""
    started = service.start(NAME, "en")
    short_s = fakes.settings.audio.min_speech_s / 4
    data = to_wav_bytes(concat(silence(CLIP_S), tone(NAME_TAKE_HZ[0], short_s), silence(CLIP_S)))
    with pytest.raises(ClipTooShortError):
        service.add_name_take(started.enrollment_id, data)


def test_too_short_answer_is_rejected(service: EnrollmentService, fakes: Fakes) -> None:
    """Answers go through the same checks as name takes."""
    started = service.start(NAME, "en")
    short_s = fakes.settings.audio.min_speech_s / 4
    with pytest.raises(ClipTooShortError):
        service.add_answer(
            started.enrollment_id, started.question_ids[0], to_wav_bytes(tone(ANSWER_HZ, short_s))
        )


def test_too_long_take_is_rejected(service: EnrollmentService, fakes: Fakes) -> None:
    """A clip longer than the configured maximum is rejected."""
    started = service.start(NAME, "en")
    data = to_wav_bytes(tone(NAME_TAKE_HZ[0], fakes.settings.audio.max_clip_s + 1))
    with pytest.raises(InvalidClipError):
        service.add_name_take(started.enrollment_id, data)


def test_undecodable_take_is_rejected(service: EnrollmentService) -> None:
    """An upload that is not audio is rejected."""
    started = service.start(NAME, "en")
    with pytest.raises(InvalidClipError):
        service.add_name_take(started.enrollment_id, b"not audio")


def test_takes_above_maximum_are_rejected(service: EnrollmentService, fakes: Fakes) -> None:
    """No more takes than the configured maximum are accepted."""
    started = service.start(NAME, "en")
    maximum = fakes.settings.speaker.enrollment_takes.max
    _add_takes(service, started.enrollment_id, maximum)
    with pytest.raises(TooManyTakesError):
        service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[maximum]))


def test_finish_needs_minimum_takes(service: EnrollmentService, fakes: Fakes) -> None:
    """Fewer takes than the minimum cannot build a voiceprint; the enrollment can go on."""
    started = service.start(NAME, "en")
    minimum = fakes.settings.speaker.enrollment_takes.min
    _add_takes(service, started.enrollment_id, minimum - 1)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    with pytest.raises(IncompleteEnrollmentError):
        service.finish(started.enrollment_id)
    service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[minimum - 1]))
    service.finish(started.enrollment_id)
    assert len(fakes.store.list_profiles()) == 1


def test_finish_needs_every_question_answered(service: EnrollmentService, fakes: Fakes) -> None:
    """Every assigned question needs its answer."""
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids[:1])
    with pytest.raises(IncompleteEnrollmentError):
        service.finish(started.enrollment_id)


def test_duplicate_name_is_rejected_at_start(service: EnrollmentService, fakes: Fakes) -> None:
    """A name equal to an enrolled one after normalization is rejected."""
    _enroll(service, fakes, "Niccolò D'Angelo")
    with pytest.raises(DuplicateNameError):
        service.start("niccolo dangelo", "it")


@pytest.mark.parametrize(
    ("enrolled", "claimed"),
    [("Mario Rossi", "Mario Rosi"), ("Chiara Ferri", "Kiara Feri"), ("Filippo", "Philippo")],
)
def test_name_with_the_same_phonetic_key_is_rejected(
    service: EnrollmentService, fakes: Fakes, enrolled: str, claimed: str
) -> None:
    """Names that differ only in spelling share a key, so the second one is a duplicate."""
    _enroll(service, fakes, enrolled)
    with pytest.raises(DuplicateNameError):
        service.start(claimed, "en")


def test_names_that_sound_different_are_both_enrolled(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """Names with different phonetic forms get separate profiles."""
    _enroll(service, fakes, "Mario Rossi")
    _enroll(service, fakes, "Maria Rossi")
    assert len(fakes.store.list_profiles()) == 2


def test_duplicate_name_is_rejected_at_finish(service: EnrollmentService, fakes: Fakes) -> None:
    """Two enrollments of the same name started together: only the first one is stored."""
    second = service.start(NAME, "en")
    _enroll(service, fakes)
    _add_takes(service, second.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, second.enrollment_id, second.question_ids)
    with pytest.raises(DuplicateNameError):
        service.finish(second.enrollment_id)
    assert len(fakes.store.list_profiles()) == 1
    with pytest.raises(EnrollmentNotFoundError):
        service.finish(second.enrollment_id)


def test_finished_enrollment_is_forgotten(service: EnrollmentService, fakes: Fakes) -> None:
    """Once stored, the enrollment and its takes are dropped."""
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    service.finish(started.enrollment_id)
    with pytest.raises(EnrollmentNotFoundError):
        service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0]))


def test_cancel_drops_the_enrollment(service: EnrollmentService) -> None:
    """A cancelled enrollment cannot be continued."""
    started = service.start(NAME, "en")
    service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0]))
    service.cancel(started.enrollment_id)
    with pytest.raises(EnrollmentNotFoundError):
        service.finish(started.enrollment_id)


def test_unknown_enrollment_is_rejected(service: EnrollmentService) -> None:
    """Every step needs an enrollment in progress."""
    with pytest.raises(EnrollmentNotFoundError):
        service.add_name_take("missing", _wav(NAME_TAKE_HZ[0]))
    with pytest.raises(EnrollmentNotFoundError):
        service.cancel("missing")


def test_enrollment_within_expiry_continues(service: EnrollmentService, fakes: Fakes) -> None:
    """An enrollment exactly as old as the expiry is still in progress."""
    started = service.start(NAME, "en")
    fakes.clock.advance(fakes.settings.enrollment.ttl_s)
    assert service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0])).name_takes == 1


@pytest.mark.parametrize(
    "step",
    ["add_name_take", "add_answer", "replace_name_take", "replace_answer", "finish", "cancel"],
)
def test_expired_enrollment_is_not_found(
    service: EnrollmentService, fakes: Fakes, step: str
) -> None:
    """Once older than the expiry, a complete enrollment is treated as never started."""
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    fakes.clock.advance(fakes.settings.enrollment.ttl_s + 1)
    calls: dict[str, Callable[[], object]] = {
        "add_name_take": lambda: service.add_name_take(
            started.enrollment_id, _wav(NAME_TAKE_HZ[-1])
        ),
        "add_answer": lambda: service.add_answer(
            started.enrollment_id,
            started.question_ids[0],
            _answer(fakes, SECOND_ANSWER_HZ, "Seven"),
        ),
        "replace_name_take": lambda: service.replace_name_take(
            started.enrollment_id, 1, _wav(NAME_TAKE_HZ[-1])
        ),
        "replace_answer": lambda: service.replace_answer(
            started.enrollment_id,
            started.question_ids[0],
            _answer(fakes, SECOND_ANSWER_HZ, "Seven"),
        ),
        "finish": lambda: service.finish(started.enrollment_id),
        "cancel": lambda: service.cancel(started.enrollment_id),
    }
    with pytest.raises(EnrollmentNotFoundError):
        calls[step]()
    assert not fakes.store.list_profiles()


def test_expiry_counts_from_the_start(service: EnrollmentService, fakes: Fakes) -> None:
    """Steps taken meanwhile do not extend the expiry of an enrollment."""
    ttl_s = fakes.settings.enrollment.ttl_s
    started = service.start(NAME, "en")
    fakes.clock.advance(ttl_s / 2)
    service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0]))
    fakes.clock.advance(ttl_s / 2 + 1)
    with pytest.raises(EnrollmentNotFoundError):
        service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[1]))


def test_expired_enrollment_is_dropped_by_any_request(
    service: EnrollmentService, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    """An abandoned enrollment is dropped, with its takes, by a request for another one."""
    caplog.set_level("INFO")
    abandoned = service.start(NAME, "en")
    service.add_name_take(abandoned.enrollment_id, _wav(NAME_TAKE_HZ[0]))
    fakes.clock.advance(fakes.settings.enrollment.ttl_s + 1)
    other = service.start("Luigi Verdi", "en")
    assert f"Enrollment {abandoned.enrollment_id} expired." in caplog.text
    assert f"Enrollment {other.enrollment_id} expired." not in caplog.text
    assert service.add_name_take(other.enrollment_id, _wav(NAME_TAKE_HZ[0])).name_takes == 1


def test_logs_hold_no_name_or_answer(
    service: EnrollmentService, fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    """Only identifiers and counts are logged: no name and no answer."""
    caplog.set_level("DEBUG")
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    service.finish(started.enrollment_id)
    logged = caplog.text.lower()
    assert "mario" not in logged
    assert "rossi" not in logged
    assert "rosi" not in logged
    assert "answer 0" not in logged


class _ReentrantEncoder(FakeSpeakerEncoder):
    """Fake encoder that runs a callback while it builds a voiceprint, like a second request."""

    def __init__(self) -> None:
        """Build the encoder with no callback."""
        super().__init__()
        self.during_enroll: Callable[[], None] | None = None

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Run the callback once, then build the voiceprint as the fake does."""
        callback, self.during_enroll = self.during_enroll, None
        if callback is not None:
            callback()
        return super().enroll(clips)


class _FailingEncoder(FakeSpeakerEncoder):
    """Fake encoder whose first enrollment fails, as a model error would."""

    def __init__(self) -> None:
        """Build the encoder, set to fail once."""
        super().__init__()
        self.fail_next: bool = True

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Fail the first time, then build the voiceprint as the fake does."""
        if self.fail_next:
            self.fail_next = False
            raise SpeakerEncoderError("Simulated encoder failure.")
        return super().enroll(clips)


def _complete(service: EnrollmentService, fakes: Fakes) -> str:
    """Start an enrollment and give it everything `finish` needs; return its identifier."""
    started = service.start(NAME, "en")
    _add_takes(service, started.enrollment_id, fakes.settings.speaker.enrollment_takes.min)
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    return started.enrollment_id


def test_second_finish_during_the_first_finds_nothing(fakes: Fakes) -> None:
    """A double submission stores one profile and the second call reports no enrollment."""
    encoder = _ReentrantEncoder()
    service = _service(fakes, encoder=encoder)
    enrollment_id = _complete(service, fakes)
    errors: list[Exception] = []

    def finish_again() -> None:
        try:
            service.finish(enrollment_id)
        except EnrollmentNotFoundError as error:
            errors.append(error)

    encoder.during_enroll = finish_again
    profile_id = service.finish(enrollment_id)
    assert len(errors) == 1
    assert [profile.id for profile in fakes.store.list_profiles()] == [profile_id]


def test_finish_can_be_retried_after_encoder_failure(fakes: Fakes) -> None:
    """When the voiceprint cannot be built, the enrollment stays and finish can be retried."""
    service = _service(fakes, encoder=_FailingEncoder())
    enrollment_id = _complete(service, fakes)
    with pytest.raises(InvalidClipError):
        service.finish(enrollment_id)
    assert not fakes.store.list_profiles()
    profile_id = service.finish(enrollment_id)
    assert [profile.id for profile in fakes.store.list_profiles()] == [profile_id]


class _ReentrantVad(FakeVoiceActivityDetector):
    """Fake detector that runs a callback while it analyses a clip, like a second request."""

    def __init__(self, margin_s: float) -> None:
        """Build the detector with no callback."""
        super().__init__(margin_s)
        self.during_analysis: Callable[[], object] | None = None

    def speech_segments(self, clip: AudioClip) -> Sequence[tuple[float, float]]:
        """Run the callback once, then find the speech as the fake does."""
        callback, self.during_analysis = self.during_analysis, None
        if callback is not None:
            callback()
        return super().speech_segments(clip)


def _expected_voiceprint(fakes: Fakes, frequencies: Sequence[float]) -> Embedding:
    """Return the voiceprint of name takes with these tones, in this order."""
    return FakeSpeakerEncoder().enroll([_speech(fakes, _wav(f)) for f in frequencies])


def _expected_baseline(fakes: Fakes, frequencies: Sequence[float]) -> list[float]:
    """Return the calm baseline of clips with these tones, in sorted feature-name order."""
    features = [fakes.stress.features(_speech(fakes, _wav(f))) for f in frequencies]
    return [sum(clip[name] for clip in features) / len(features) for name in sorted(features[0])]


def _kept_frequencies(fakes: Fakes) -> tuple[list[float], list[float]]:
    """Return the tones of the takes and of the answers that `_complete` sends."""
    takes = [*NAME_TAKE_HZ[: fakes.settings.speaker.enrollment_takes.min]]
    return takes, [ANSWER_HZ + index * ANSWER_STEP_HZ for index in range(ASSIGNED)]


def _check_stored(fakes: Fakes, takes: Sequence[float], answers: Sequence[float]) -> Profile:
    """Check that the only profile was built from exactly these tones, and return it."""
    (profile,) = fakes.store.list_profiles()
    voiceprint = fakes.cipher.decrypt(profile.name_embedding_ciphertext)
    assert voiceprint == _expected_voiceprint(fakes, takes)
    baseline = fakes.cipher.decrypt(profile.prosody_baseline_ciphertext)
    assert baseline.values == pytest.approx(_expected_baseline(fakes, [*takes, *answers]))
    encoder = FakeSpeakerEncoder()
    for answer, freq_hz in zip(profile.answers, answers, strict=True):
        assert answer.embedding_ciphertext is not None
        embedding = fakes.cipher.decrypt(answer.embedding_ciphertext)
        assert embedding == encoder.embed(_speech(fakes, _wav(freq_hz)))
    return profile


@pytest.mark.parametrize("take", [1, 2, 3])
def test_replaced_take_leaves_nothing_of_the_old_one(
    service: EnrollmentService, fakes: Fakes, take: int
) -> None:
    """The voiceprint and the baseline use the new take, in the place of the old one."""
    enrollment_id = _complete(service, fakes)
    takes, answers = _kept_frequencies(fakes)
    assert service.replace_name_take(enrollment_id, take, _wav(NAME_TAKE_HZ[-1])).name_takes == len(
        takes
    )
    service.finish(enrollment_id)
    takes[take - 1] = NAME_TAKE_HZ[-1]
    _check_stored(fakes, takes, answers)


def test_replaced_answer_leaves_nothing_of_the_old_one(
    service: EnrollmentService, fakes: Fakes
) -> None:
    """The hash, the voice embedding and the baseline use the new answer only."""
    started = service.start(NAME, "en")
    takes, answers = _kept_frequencies(fakes)
    _add_takes(service, started.enrollment_id, len(takes))
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    service.replace_answer(
        started.enrollment_id, started.question_ids[0], _answer(fakes, SECOND_ANSWER_HZ, "Seven")
    )
    service.finish(started.enrollment_id)
    answers[0] = SECOND_ANSWER_HZ
    replaced, kept = _check_stored(fakes, takes, answers).answers
    assert fakes.hasher.verify("7", replaced.salt, replaced.answer_hash)
    assert not fakes.hasher.verify("answer 0", replaced.salt, replaced.answer_hash)
    assert fakes.hasher.verify("answer 1", kept.salt, kept.answer_hash)


def test_refused_replacements_keep_the_old_clips(service: EnrollmentService, fakes: Fakes) -> None:
    """A clip refused by any check changes neither the takes nor the answers."""
    started = service.start(NAME, "en")
    takes, answers = _kept_frequencies(fakes)
    _add_takes(service, started.enrollment_id, len(takes))
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    audio = fakes.settings.audio
    refused: list[tuple[bytes, type[InvalidClipError]]] = [
        (b"not audio", InvalidClipError),
        (to_wav_bytes(silence(CLIP_S)), SilentClipError),
        (to_wav_bytes(tone(SECOND_ANSWER_HZ, audio.min_speech_s / 4)), ClipTooShortError),
        (to_wav_bytes(tone(SECOND_ANSWER_HZ, audio.max_clip_s + 1)), InvalidClipError),
    ]
    question_id = started.question_ids[0]
    for data, error in refused:
        with pytest.raises(error):
            service.replace_name_take(started.enrollment_id, 1, data)
        with pytest.raises(error):
            service.replace_answer(started.enrollment_id, question_id, data)
    # A clip with speech in which no words are recognized.
    with pytest.raises(EmptyAnswerError):
        service.replace_answer(started.enrollment_id, question_id, _wav(SECOND_ANSWER_HZ))
    service.finish(started.enrollment_id)
    stored = _check_stored(fakes, takes, answers).answers[0]
    assert fakes.hasher.verify("answer 0", stored.salt, stored.answer_hash)


@pytest.mark.parametrize("take", [-1, 0, 2])
def test_take_never_sent_cannot_be_replaced(service: EnrollmentService, take: int) -> None:
    """Only the position of a take already sent is accepted, counted from 1."""
    started = service.start(NAME, "en")
    service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0]))
    with pytest.raises(TakeNotFoundError):
        service.replace_name_take(started.enrollment_id, take, _wav(NAME_TAKE_HZ[1]))
    assert service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[1])).name_takes == 2


def test_answer_never_sent_cannot_be_replaced(service: EnrollmentService, fakes: Fakes) -> None:
    """A question without an answer, or not assigned, has nothing to replace."""
    started = service.start(NAME, "en")
    question_id = started.question_ids[0]
    data = _answer(fakes, ANSWER_HZ, "Rome")
    with pytest.raises(AnswerNotFoundError):
        service.replace_answer(started.enrollment_id, question_id, data)
    other = next(q for q in POOL_IDS if q not in started.question_ids)
    with pytest.raises(UnknownQuestionError):
        service.replace_answer(started.enrollment_id, other, data)
    # The refused replacement was not stored: the question still takes its first answer.
    service.add_answer(started.enrollment_id, question_id, data)


def test_maximum_takes_can_still_be_replaced(service: EnrollmentService, fakes: Fakes) -> None:
    """A replacement adds no take, so the maximum does not prevent it."""
    started = service.start(NAME, "en")
    maximum = fakes.settings.speaker.enrollment_takes.max
    _add_takes(service, started.enrollment_id, maximum)
    count = service.replace_name_take(started.enrollment_id, maximum, _wav(NAME_TAKE_HZ[-1]))
    assert count.name_takes == maximum


@pytest.mark.parametrize("replaced", ["take", "answer"])
@pytest.mark.parametrize("meanwhile", ["finish", "expire", "cancel"])
def test_replacement_fails_when_the_enrollment_ends_meanwhile(
    fakes: Fakes, replaced: str, meanwhile: str
) -> None:
    """An enrollment that ends while the new clip is analysed is not changed."""
    vad = _ReentrantVad(fakes.settings.audio.vad_margin_s)
    fakes.vad = vad
    service = _service(fakes)
    started = service.start(NAME, "en")
    takes, answers = _kept_frequencies(fakes)
    _add_takes(service, started.enrollment_id, len(takes))
    _add_answers(service, fakes, started.enrollment_id, started.question_ids)
    data = _answer(fakes, SECOND_ANSWER_HZ, "Seven")
    endings: dict[str, Callable[[], object]] = {
        "finish": lambda: service.finish(started.enrollment_id),
        "expire": lambda: fakes.clock.advance(fakes.settings.enrollment.ttl_s + 1),
        "cancel": lambda: service.cancel(started.enrollment_id),
    }
    vad.during_analysis = endings[meanwhile]
    with pytest.raises(EnrollmentNotFoundError):
        if replaced == "take":
            service.replace_name_take(started.enrollment_id, 1, data)
        else:
            service.replace_answer(started.enrollment_id, started.question_ids[0], data)
    if meanwhile == "finish":
        _check_stored(fakes, takes, answers)
    else:
        assert not fakes.store.list_profiles()


def test_replacement_during_finish_is_refused(fakes: Fakes) -> None:
    """A replacement sent while the voiceprint is built cannot reach the profile."""
    encoder = _ReentrantEncoder()
    service = _service(fakes, encoder=encoder)
    enrollment_id = _complete(service, fakes)
    errors: list[Exception] = []

    def replace_take() -> None:
        try:
            service.replace_name_take(enrollment_id, 1, _wav(NAME_TAKE_HZ[-1]))
        except EnrollmentNotFoundError as error:
            errors.append(error)

    encoder.during_enroll = replace_take
    service.finish(enrollment_id)
    assert len(errors) == 1
    _check_stored(fakes, *_kept_frequencies(fakes))


def test_concurrent_replacements_of_a_take_keep_one_whole_clip(fakes: Fakes) -> None:
    """When two requests replace the same take, the last one accepted stays, features included."""
    vad = _ReentrantVad(fakes.settings.audio.vad_margin_s)
    fakes.vad = vad
    service = _service(fakes)
    enrollment_id = _complete(service, fakes)
    takes, answers = _kept_frequencies(fakes)
    vad.during_analysis = lambda: service.replace_name_take(
        enrollment_id, 1, _wav(NAME_TAKE_HZ[-2])
    )
    assert service.replace_name_take(enrollment_id, 1, _wav(NAME_TAKE_HZ[-1])).name_takes == len(
        takes
    )
    service.finish(enrollment_id)
    takes[0] = NAME_TAKE_HZ[-1]
    _check_stored(fakes, takes, answers)


def test_demo_mode_returns_the_analysis_of_each_clip(fakes: Fakes) -> None:
    """Answers come back with the text heard; the takes are not transcribed or scored."""
    service = _service(fakes, demo_mode=lambda: True)
    started = service.start(NAME, "en")
    enrollment_id, question_id = started.enrollment_id, started.question_ids[0]
    added = service.add_name_take(enrollment_id, _wav(NAME_TAKE_HZ[0]))
    replaced = service.replace_name_take(enrollment_id, 1, _wav(NAME_TAKE_HZ[1]))
    first = service.add_answer(enrollment_id, question_id, _answer(fakes, ANSWER_HZ, "Red."))
    second = service.replace_answer(
        enrollment_id, question_id, _answer(fakes, SECOND_ANSWER_HZ, "Green.")
    )
    assert added.analysis == replaced.analysis == ClipAnalysis()
    assert first == ClipAnalysis(heard="Red.")
    assert second == ClipAnalysis(heard="Green.")


def test_analysis_follows_demo_mode_as_it_is_then(fakes: Fakes) -> None:
    """The value read is the one at the reply, even if it changed while the clip was analysed."""
    demo = {"on": False}
    vad = _ReentrantVad(fakes.settings.audio.vad_margin_s)
    fakes.vad = vad
    service = _service(fakes, demo_mode=lambda: demo["on"])
    started = service.start(NAME, "en")
    first, second = started.question_ids
    data = _answer(fakes, ANSWER_HZ, "Red.")
    assert service.add_name_take(started.enrollment_id, _wav(NAME_TAKE_HZ[0])).analysis is None
    assert service.add_answer(started.enrollment_id, first, data) is None
    demo["on"] = True
    assert service.replace_answer(started.enrollment_id, first, data) == ClipAnalysis(heard="Red.")
    vad.during_analysis = lambda: demo.update(on=False)
    assert service.add_answer(started.enrollment_id, second, data) is None


def test_text_heard_is_neither_stored_nor_logged(
    fakes: Fakes, caplog: pytest.LogCaptureFixture
) -> None:
    """In demo mode the text of an answer is only returned, never kept, logged or in a `repr`."""
    caplog.set_level(logging.DEBUG)
    service = _service(fakes, demo_mode=lambda: True)
    started = service.start(NAME, "en")
    data = _answer(fakes, ANSWER_HZ, "Secret pizza.")
    analysis = service.add_answer(started.enrollment_id, started.question_ids[0], data)
    (enrollment,) = service._enrollments.values()  # noqa: SLF001
    (answer,) = enrollment.answers.values()
    for text in (str(vars(enrollment)), str(vars(answer)), caplog.text, repr(analysis)):
        assert "pizza" not in text.lower()
