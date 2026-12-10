"""Tests for the identity and question steps of the verification use case, with fakes only."""

import logging
import random
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from sesame.adapters.asr.fake import FakeTranscriber
from sesame.adapters.audio.fake import FakeAudioDecoder, FakeVoiceActivityDetector
from sesame.adapters.crypto.fake import FakeAnswerHasher, FakeEmbeddingCipher, FakeNameKeyer
from sesame.adapters.prosody.fake import FakeStressDetector
from sesame.adapters.speaker.fake import FakeSpeakerEncoder
from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.config import Settings, load_settings
from sesame.domain.decoys import decoys_for_name, pair_questions, questions_for_unknown
from sesame.domain.models import (
    PROSODY_BASELINE_MODEL,
    AudioClip,
    Embedding,
    Profile,
    Question,
    StoredAnswer,
    StressScore,
)
from sesame.domain.stepup import questions_to_ask
from sesame.ports.prosody import StressDetectorError
from sesame.services.verification import (
    AnswerNotRecognizedError,
    ClipTooShortError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidPoolError,
    NameAlreadySubmittedError,
    NameLockedError,
    NameNotRecognizedError,
    NameNotSubmittedError,
    NoQuestionPendingError,
    SessionExpiredError,
    SessionNotFoundError,
    SessionRepository,
    SilentClipError,
    VerificationService,
)
from tests.audio_fixtures import concat, noise, silence, to_wav_bytes, tone

POOL_IDS = tuple(f"q{index:02d}" for index in range(1, 51))
POOL = tuple(
    Question(id=question_id, text_en=f"Question {question_id}?", text_it=f"Domanda {question_id}?")
    for question_id in POOL_IDS
)
ENROLLED_NAME = "mario rossi"
UNKNOWN_NAME = "luigi bianchi"
START = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
# A tone and a noise have different spectra, so the fake encoder treats them as two speakers.
ENROLLED_VOICE = to_wav_bytes(tone(220.0, 1.0))
OTHER_VOICE = to_wav_bytes(noise(1.0, seed=7))
UNKNOWN_VOICE = to_wav_bytes(tone(330.0, 1.0))
# The same voice saying something the recognizer cannot write down.
MUMBLE = to_wav_bytes(tone(220.0, 1.2))
# Answers of the enrolled voice, of another voice and of the voice of the unknown name; the
# lengths only make each clip different, so the recognizer can script each one.
RIGHT_ANSWER = to_wav_bytes(tone(220.0, 1.5))
DURESS_ANSWER = to_wav_bytes(tone(220.0, 1.6))
WRONG_ANSWER = to_wav_bytes(tone(220.0, 1.7))
OTHER_RIGHT_ANSWER = to_wav_bytes(noise(1.5, seed=7))
UNKNOWN_RIGHT_ANSWER = to_wav_bytes(tone(330.0, 1.5))
# Every regular answer of the enrolled user is the same, so a clip is right whichever real
# question is asked; the duress answer differs.
REGULAR_TEXT = "rex"
DURESS_TEXT = "fluffy"
DURESS_QUESTION = POOL_IDS[2]
SEED = 5


class Clock:
    """A server clock the tests move by hand."""

    def __init__(self) -> None:
        """Start the clock at `START`."""
        self.now: datetime = START

    def __call__(self) -> datetime:
        """Return the current time."""
        return self.now


class SpyProfileStore(MemoryProfileStore):
    """In-memory profile store that counts the lookups by name key."""

    def __init__(self) -> None:
        """Build an empty store."""
        super().__init__()
        self.lookups: int = 0

    def get_by_name_key(self, name_key: bytes) -> Profile | None:
        """Count the lookup and delegate it."""
        self.lookups += 1
        return super().get_by_name_key(name_key)


class SpyEncoder(FakeSpeakerEncoder):
    """Fake speaker encoder that counts the clips it embeds."""

    def __init__(self) -> None:
        """Build the encoder."""
        super().__init__()
        self.embedded: int = 0

    def embed(self, clip: AudioClip) -> Embedding:
        """Count the clip and delegate it."""
        self.embedded += 1
        return super().embed(clip)


class SpyHasher(FakeAnswerHasher):
    """Fake answer hasher that counts the hash checks."""

    def __init__(self) -> None:
        """Build the hasher."""
        super().__init__()
        self.verified: int = 0

    def verify(self, normalized_answer: str, salt: bytes, expected: bytes) -> bool:
        """Count the check and delegate it."""
        self.verified += 1
        return super().verify(normalized_answer, salt, expected)


class BaselineRefusingDetector(FakeStressDetector):
    """Fake stress detector that refuses every baseline, as a detector may for a bad one."""

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Refuse any baseline and score the clip alone without one."""
        if baseline is not None:
            raise StressDetectorError("The baseline is refused.")
        return super().score(clip, None)


@dataclass
class World:
    """The service with the fakes it runs on.

    Attributes:
        service: The service under test.
        clock: The clock of the service.
        profiles: The profile store, holding one enrolled user.
        attempts: The attempt store.
        transcriber: The scripted recognizer.
        settings: The default settings.
        hasher: The answer hasher of the service.
    """

    service: VerificationService
    clock: Clock
    profiles: SpyProfileStore
    attempts: MemoryAttemptStore
    transcriber: FakeTranscriber
    settings: Settings
    hasher: SpyHasher


def _speech(settings: Settings, data: bytes) -> AudioClip:
    """Decode and trim an upload exactly as the service does.

    Args:
        settings: The default settings.
        data: The uploaded WAV file.

    Returns:
        The trimmed clip the service passes to the models.
    """
    decoded = FakeAudioDecoder().decode(data, settings.audio.sample_rate_hz)
    return FakeVoiceActivityDetector(settings.audio.vad_margin_s).trim(decoded)


def _stored(
    question_id: str, text: str, is_duress: bool, embedding: Embedding | None = None
) -> StoredAnswer:
    """Store an answer as enrollment does, hashed with a salt of its own.

    Args:
        question_id: The question answered.
        text: The normalized answer.
        is_duress: True for the duress answer.
        embedding: Voice embedding of the answer clip, or None.

    Returns:
        The stored answer.
    """
    hasher = FakeAnswerHasher()
    salt = hasher.new_salt() + question_id.encode() + bytes([is_duress])
    return StoredAnswer(
        question_id=question_id,
        answer_hash=hasher.hash(text, salt),
        salt=salt,
        embedding_ciphertext=None
        if embedding is None
        else FakeEmbeddingCipher().encrypt(embedding),
        is_duress=is_duress,
    )


def _profile(settings: Settings, speech: AudioClip) -> Profile:
    """Build the profile of the enrolled user from one clip of their voice.

    Args:
        settings: The default settings.
        speech: Trimmed clip of the user's voice.

    Returns:
        A profile with ten assigned questions, all answered `REGULAR_TEXT` with no answer
        embedding, a duress answer `DURESS_TEXT` to `DURESS_QUESTION`, the voiceprint of
        `speech` and the features of `speech` as calm baseline.
    """
    cipher = FakeEmbeddingCipher()
    features = FakeStressDetector().features(speech)
    baseline = Embedding(
        values=tuple(features[name] for name in sorted(features)), model=PROSODY_BASELINE_MODEL
    )
    assigned = POOL_IDS[: settings.questions.assigned_per_user]
    answers = [_stored(question_id, REGULAR_TEXT, is_duress=False) for question_id in assigned]
    answers.insert(3, _stored(DURESS_QUESTION, DURESS_TEXT, is_duress=True))
    return Profile(
        id="profile-mario",
        name_key=FakeNameKeyer().name_key(ENROLLED_NAME),
        name_ciphertext=b"name",
        language="it",
        name_embedding_ciphertext=cipher.encrypt(FakeSpeakerEncoder().enroll([speech])),
        prosody_baseline_ciphertext=cipher.encrypt(baseline),
        embedding_model=FakeSpeakerEncoder().name,
        answers=tuple(answers),
    )


@pytest.fixture
def world() -> World:
    """Return the service with one enrolled user and scripted names for every test voice."""
    settings = load_settings()
    clock = Clock()
    profiles = SpyProfileStore()
    profiles.add(_profile(settings, _speech(settings, ENROLLED_VOICE)))
    attempts = MemoryAttemptStore()
    transcriber = FakeTranscriber()
    # Spoken names are written with case and punctuation, as a recognizer does.
    transcriber.register(_speech(settings, ENROLLED_VOICE), "Mario Rossi.")
    transcriber.register(_speech(settings, OTHER_VOICE), "Mario Rossi")
    transcriber.register(_speech(settings, UNKNOWN_VOICE), "Luigi Bianchi")
    # Answers are written with case and punctuation too, as a recognizer does.
    for data in (RIGHT_ANSWER, OTHER_RIGHT_ANSWER, UNKNOWN_RIGHT_ANSWER):
        transcriber.register(_speech(settings, data), "Rex.")
    transcriber.register(_speech(settings, DURESS_ANSWER), "Fluffy!")
    transcriber.register(_speech(settings, WRONG_ANSWER), "Max")
    hasher = SpyHasher()
    service = VerificationService(
        encoder=FakeSpeakerEncoder(),
        transcriber=transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        profiles=profiles,
        attempts=attempts,
        cipher=FakeEmbeddingCipher(),
        hasher=hasher,
        name_keyer=FakeNameKeyer(),
        settings=settings,
        pool=POOL,
        rng=random.Random(SEED),
        clock=clock,
    )
    return World(service, clock, profiles, attempts, transcriber, settings, hasher)


def test_start_opens_a_session_in_the_language(world: World) -> None:
    """A new session keeps its language and waits for the name."""
    session_id = world.service.start("it")
    session = world.service.session(session_id)
    assert session.language == "it"
    assert not session.name_submitted
    assert session.expires_at == START + timedelta(
        seconds=world.settings.verification.session_ttl_s
    )


def test_start_gives_distinct_ids(world: World) -> None:
    """Every session has its own identifier."""
    assert world.service.start("en") != world.service.start("en")


def test_start_rejects_an_unsupported_language(world: World) -> None:
    """Only the supported languages open a session."""
    with pytest.raises(InvalidLanguageError):
        world.service.start("fr")


def test_enrolled_name_finds_the_profile_and_scores_the_voice(world: World) -> None:
    """The spoken name, once normalized, finds the profile; the same voice scores the highest."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    session = world.service.session(session_id)
    assert session.profile is not None
    assert session.profile.id == "profile-mario"
    assert session.name_key == FakeNameKeyer().name_key(ENROLLED_NAME)
    assert session.voice_score == pytest.approx(1.0)


def test_another_voice_scores_lower(world: World) -> None:
    """Claiming the name with another voice still finds the profile, with a lower score."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, OTHER_VOICE)
    session = world.service.session(session_id)
    assert session.profile is not None
    assert session.voice_score is not None
    assert session.voice_score < 0.9


def test_enrolled_name_takes_the_assigned_questions_once_each(world: World) -> None:
    """The assigned questions come from the profile, the duress answer adding none."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    expected = POOL_IDS[: world.settings.questions.assigned_per_user]
    assert world.service.session(session_id).question_ids == expected


def test_enrolled_name_rebuilds_the_baseline_in_sorted_feature_order(world: World) -> None:
    """The stored baseline is mapped back to the sorted feature names and scores the clip."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    session = world.service.session(session_id)
    features = FakeStressDetector().features(_speech(world.settings, ENROLLED_VOICE))
    assert session.baseline == pytest.approx(dict(features))
    assert session.stress_scores == [pytest.approx(0.0)]


def test_unknown_name_continues_as_a_dummy_session(world: World) -> None:
    """An unknown name gets the stand-in questions of its name key and no profile."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, UNKNOWN_VOICE)
    session = world.service.session(session_id)
    name_key = FakeNameKeyer().name_key(UNKNOWN_NAME)
    assert session.profile is None
    assert session.name_key == name_key
    assert session.voice_score is None
    assert session.baseline is None
    assert len(session.stress_scores) == 1
    assert session.question_ids == tuple(
        questions_for_unknown(name_key, POOL_IDS, world.settings.questions.assigned_per_user)
    )


def test_unknown_name_meets_the_same_questions_every_time(world: World) -> None:
    """Like an enrolled user, an unknown name is given the same set at every session."""
    sets: list[tuple[str, ...]] = []
    for _ in range(2):
        session_id = world.service.start("en")
        world.service.submit_name(session_id, UNKNOWN_VOICE)
        sets.append(world.service.session(session_id).question_ids)
    assert sets[0] == sets[1]
    assert len(sets[0]) == world.settings.questions.assigned_per_user


@pytest.mark.parametrize("voice", [ENROLLED_VOICE, UNKNOWN_VOICE])
def test_locked_name_is_refused_before_the_profile_is_read(world: World, voice: bytes) -> None:
    """The lock is checked on the name key first, for enrolled and unknown names alike."""
    until = START + timedelta(minutes=world.settings.lockout.duration_min)
    for name in (ENROLLED_NAME, UNKNOWN_NAME):
        world.attempts.set_lock(FakeNameKeyer().name_key(name), 0, until)
    session_id = world.service.start("en")
    with pytest.raises(NameLockedError) as caught:
        world.service.submit_name(session_id, voice)
    assert caught.value.locked_until == until
    assert world.profiles.lookups == 0
    assert not world.service.session(session_id).name_submitted


@pytest.mark.parametrize("voice", [ENROLLED_VOICE, UNKNOWN_VOICE])
def test_locked_name_is_refused_before_the_clip_is_embedded(world: World, voice: bytes) -> None:
    """The speaker model never runs on the clip of a locked name."""
    until = START + timedelta(minutes=world.settings.lockout.duration_min)
    for name in (ENROLLED_NAME, UNKNOWN_NAME):
        world.attempts.set_lock(FakeNameKeyer().name_key(name), 0, until)
    encoder = SpyEncoder()
    service = _rebuild(world, encoder=encoder)
    with pytest.raises(NameLockedError):
        service.submit_name(service.start("en"), voice)
    assert encoder.embedded == 0


def test_expired_lock_lets_the_name_through(world: World) -> None:
    """A lock whose end has passed no longer refuses the name."""
    world.attempts.set_lock(FakeNameKeyer().name_key(ENROLLED_NAME), 0, START)
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    assert world.service.session(session_id).profile is not None


def test_name_cannot_be_submitted_twice(world: World) -> None:
    """The identity claim of a session is made once."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, UNKNOWN_VOICE)
    with pytest.raises(NameAlreadySubmittedError):
        world.service.submit_name(session_id, ENROLLED_VOICE)
    assert world.service.session(session_id).profile is None


def test_unknown_session_is_refused(world: World) -> None:
    """A session id that was never given out is refused."""
    with pytest.raises(SessionNotFoundError):
        world.service.submit_name("no-such-session", ENROLLED_VOICE)


def test_session_expires_after_its_time_limit(world: World) -> None:
    """Once its time limit is reached, the session is refused and then forgotten."""
    session_id = world.service.start("en")
    world.clock.now = START + timedelta(seconds=world.settings.verification.session_ttl_s)
    with pytest.raises(SessionExpiredError):
        world.service.submit_name(session_id, ENROLLED_VOICE)
    with pytest.raises(SessionNotFoundError):
        world.service.session(session_id)


def test_session_is_usable_until_its_time_limit(world: World) -> None:
    """Just before the time limit the session still works."""
    session_id = world.service.start("en")
    ttl = world.settings.verification.session_ttl_s
    world.clock.now = START + timedelta(seconds=ttl) - timedelta(milliseconds=1)
    world.service.submit_name(session_id, ENROLLED_VOICE)
    assert world.service.session(session_id).name_submitted


def test_repository_drops_expired_sessions_when_one_is_added(world: World) -> None:
    """Abandoned sessions do not pile up in memory."""
    sessions = SessionRepository()
    service = _rebuild(world, sessions=sessions)
    service.start("en")
    world.clock.now = START + timedelta(seconds=world.settings.verification.session_ttl_s)
    service.start("en")
    assert len(sessions) == 1


def _rebuild(
    world: World,
    pool: tuple[Question, ...] = POOL,
    sessions: SessionRepository | None = None,
    encoder: FakeSpeakerEncoder | None = None,
    stress: FakeStressDetector | None = None,
) -> VerificationService:
    """Build a service like the one of `world`, with some of its parts replaced.

    Args:
        world: The fixture whose fakes are reused.
        pool: The question pool of the new service.
        sessions: The repository the new service keeps its sessions in; a new one if omitted.
        encoder: The speaker encoder of the new service; a new fake if omitted.
        stress: The stress detector of the new service; a new fake if omitted.

    Returns:
        The new service.
    """
    return VerificationService(
        encoder=FakeSpeakerEncoder() if encoder is None else encoder,
        transcriber=world.transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(world.settings.audio.vad_margin_s),
        stress=FakeStressDetector() if stress is None else stress,
        profiles=world.profiles,
        attempts=world.attempts,
        cipher=FakeEmbeddingCipher(),
        hasher=FakeAnswerHasher(),
        name_keyer=FakeNameKeyer(),
        settings=world.settings,
        pool=pool,
        rng=random.Random(SEED),
        sessions=sessions,
        clock=world.clock,
    )


def test_silent_clip_is_rejected(world: World) -> None:
    """A clip with no speech cannot claim a name."""
    session_id = world.service.start("en")
    with pytest.raises(SilentClipError):
        world.service.submit_name(session_id, to_wav_bytes(silence(1.0)))


def test_clip_with_too_little_speech_is_rejected(world: World) -> None:
    """Speech shorter than the configured minimum is refused, silence padding aside."""
    short = world.settings.audio.min_speech_s / 2
    data = to_wav_bytes(concat(silence(1.0), tone(220.0, short), silence(1.0)))
    session_id = world.service.start("en")
    with pytest.raises(ClipTooShortError):
        world.service.submit_name(session_id, data)


def test_too_long_clip_is_rejected(world: World) -> None:
    """A clip longer than the configured maximum is refused."""
    data = to_wav_bytes(tone(220.0, world.settings.audio.max_clip_s + 1.0))
    session_id = world.service.start("en")
    with pytest.raises(InvalidClipError):
        world.service.submit_name(session_id, data)


def test_unreadable_upload_is_rejected(world: World) -> None:
    """Bytes that are not audio are refused as an invalid clip."""
    session_id = world.service.start("en")
    with pytest.raises(InvalidClipError):
        world.service.submit_name(session_id, b"not audio")


def test_unrecognized_name_can_be_said_again(world: World) -> None:
    """When no name is recognized nothing is claimed, and the user may try again."""
    session_id = world.service.start("en")
    with pytest.raises(NameNotRecognizedError):
        world.service.submit_name(session_id, MUMBLE)
    assert world.profiles.lookups == 0
    world.service.submit_name(session_id, ENROLLED_VOICE)
    assert world.service.session(session_id).profile is not None


def test_unusable_voiceprint_goes_on_without_a_score(world: World) -> None:
    """A voiceprint that cannot be decrypted does not fail in a way only enrolled names could."""
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_NAME))
    assert stored is not None
    world.profiles.update(
        replace(
            stored,
            name_embedding_ciphertext=b"corrupted",
            prosody_baseline_ciphertext=b"corrupted",
        )
    )
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    session = world.service.session(session_id)
    assert session.profile is not None
    assert session.voice_score is None
    assert session.baseline is None


def test_pool_with_repeated_ids_is_refused(world: World) -> None:
    """The stand-in questions need a pool without repetitions."""
    with pytest.raises(InvalidPoolError):
        _rebuild(world, pool=(*POOL, POOL[0]))


def test_pool_too_small_for_the_decoys_is_refused(world: World) -> None:
    """Every assigned question needs a decoy of its own, so the pool must hold both sets."""
    with pytest.raises(InvalidPoolError):
        _rebuild(world, pool=POOL[: 2 * world.settings.questions.assigned_per_user - 1])


def _store_baseline(world: World, baseline: Embedding) -> None:
    """Replace the stored baseline of the enrolled user, keeping a valid voiceprint.

    Args:
        world: The fixture holding the enrolled user.
        baseline: The new baseline to encrypt and store.
    """
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_NAME))
    assert stored is not None
    ciphertext = FakeEmbeddingCipher().encrypt(baseline)
    world.profiles.update(replace(stored, prosody_baseline_ciphertext=ciphertext))


def test_baseline_of_the_wrong_length_is_dropped(world: World) -> None:
    """A baseline with another number of features is not used; the voice is still scored."""
    _store_baseline(world, Embedding(values=(0.1, 0.2, 0.3), model=PROSODY_BASELINE_MODEL))
    session_id = world.service.start("en")
    world.service.submit_name(session_id, ENROLLED_VOICE)
    session = world.service.session(session_id)
    assert session.voice_score == pytest.approx(1.0)
    assert session.baseline is None
    assert len(session.stress_scores) == 1


def test_baseline_refused_by_the_detector_falls_back_to_no_baseline(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """A refused baseline does not fail the step, which only enrolled names could; it is logged."""
    service = _rebuild(world, stress=BaselineRefusingDetector())
    session_id = service.start("en")
    with caplog.at_level(logging.ERROR, logger="sesame.services.verification"):
        service.submit_name(session_id, ENROLLED_VOICE)
    assert "Profile profile-mario: the prosodic baseline was refused" in caplog.text
    session = service.session(session_id)
    assert session.profile is not None
    assert session.voice_score == pytest.approx(1.0)
    assert session.baseline is None
    assert len(session.stress_scores) == 1


def _named_session(world: World, voice: bytes, language: str = "en") -> str:
    """Open a session and submit a spoken name.

    Args:
        world: The fixture.
        voice: The name clip.
        language: The language of the session.

    Returns:
        The identifier of the session.
    """
    session_id = world.service.start(language)
    world.service.submit_name(session_id, voice)
    return session_id


def _answer_all(world: World, session_id: str, answer: bytes) -> list[str]:
    """Serve every question of a session and give the same answer to each.

    Args:
        world: The fixture.
        session_id: A session whose name was submitted.
        answer: The answer clip.

    Returns:
        The texts of the questions served, in order.
    """
    texts: list[str] = []
    while (text := world.service.next_question(session_id)) is not None:
        texts.append(text)
        world.service.submit_answer(session_id, answer)
    return texts


def _replace_answers(world: World, answers: tuple[StoredAnswer, ...]) -> None:
    """Replace the stored answers of the enrolled user.

    Args:
        world: The fixture holding the enrolled user.
        answers: The new stored answers.
    """
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_NAME))
    assert stored is not None
    world.profiles.update(replace(stored, answers=answers))


def test_question_before_the_name_is_refused(world: World) -> None:
    """The questions depend on the claim, so they come after the name."""
    session_id = world.service.start("en")
    with pytest.raises(NameNotSubmittedError):
        world.service.next_question(session_id)


def test_answer_without_a_question_is_refused(world: World) -> None:
    """An answer needs a question served and waiting for it."""
    session_id = _named_session(world, ENROLLED_VOICE)
    with pytest.raises(NoQuestionPendingError):
        world.service.submit_answer(session_id, RIGHT_ANSWER)


def test_high_voice_score_asks_the_fewest_pairs(world: World) -> None:
    """A sure voice gets the fewest real questions, each paired with one decoy."""
    session_id = _named_session(world, ENROLLED_VOICE)
    session = world.service.session(session_id)
    real = [question for question in session.asked if question in session.question_ids]
    assert len(real) == world.settings.questions.min_asked
    assert len(session.asked) == 2 * world.settings.questions.min_asked


def test_question_count_follows_the_step_up_policy(world: World) -> None:
    """The number of pairs is the one the step-up policy gives for the voice score."""
    session_id = _named_session(world, OTHER_VOICE)
    session = world.service.session(session_id)
    assert session.voice_score is not None
    verification = world.settings.verification
    questions = world.settings.questions
    expected = questions_to_ask(
        session.voice_score,
        verification.t_low,
        verification.t_high,
        questions.min_asked,
        questions.max_asked,
    )
    assert len(session.asked) == 2 * expected


@pytest.mark.parametrize("voice", [ENROLLED_VOICE, UNKNOWN_VOICE])
def test_decoys_are_the_partners_of_the_real_questions(world: World, voice: bytes) -> None:
    """Each real question asked comes with its fixed decoy partner, enrolled or not."""
    session_id = _named_session(world, voice)
    session = world.service.session(session_id)
    assert session.name_key is not None
    decoys = decoys_for_name(
        session.name_key, session.question_ids, POOL_IDS, len(session.question_ids)
    )
    partners = dict(pair_questions(session.name_key, session.question_ids, decoys))
    real = [question for question in session.asked if question in partners]
    assert sorted(session.asked) == sorted([*real, *(partners[question] for question in real)])


def test_dummy_session_asks_the_most_questions(world: World) -> None:
    """With no voice score an unknown name meets as many questions as a doubtful voice."""
    session_id = _named_session(world, UNKNOWN_VOICE)
    assert len(world.service.session(session_id).asked) == 2 * (world.settings.questions.max_asked)


def test_unusable_voiceprint_asks_the_most_questions(world: World) -> None:
    """Without a voice score the system is least sure, so it asks the most."""
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_NAME))
    assert stored is not None
    world.profiles.update(replace(stored, name_embedding_ciphertext=b"corrupted"))
    session_id = _named_session(world, ENROLLED_VOICE)
    assert len(world.service.session(session_id).asked) == 2 * (world.settings.questions.max_asked)


@pytest.mark.parametrize(("language", "prefix"), [("en", "Question"), ("it", "Domanda")])
def test_questions_are_served_in_the_language_of_the_session(
    world: World, language: str, prefix: str
) -> None:
    """Every question text, real or decoy, is in the language chosen at the start."""
    session_id = _named_session(world, ENROLLED_VOICE, language)
    asked = world.service.session(session_id).asked
    texts = _answer_all(world, session_id, RIGHT_ANSWER)
    assert texts == [f"{prefix} {question}?" for question in asked]


def test_served_question_is_repeated_without_extra_time(world: World) -> None:
    """Asking again returns the same question and keeps its time limit."""
    session_id = _named_session(world, ENROLLED_VOICE)
    first = world.service.next_question(session_id)
    deadline = world.service.session(session_id).answer_deadline
    world.clock.now = START + timedelta(seconds=5)
    assert world.service.next_question(session_id) == first
    assert world.service.session(session_id).answer_deadline == deadline


def test_no_question_is_left_after_every_answer(world: World) -> None:
    """Once every question is answered there is nothing more to serve or answer."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, RIGHT_ANSWER)
    assert world.service.session(session_id).questions_done
    assert world.service.next_question(session_id) is None
    with pytest.raises(NoQuestionPendingError):
        world.service.submit_answer(session_id, RIGHT_ANSWER)


def test_right_answers_are_correct_and_decoys_are_not_recorded(world: World) -> None:
    """Only real questions are recorded, each right answer as correct with a voice score."""
    session_id = _named_session(world, OTHER_VOICE)
    _answer_all(world, session_id, RIGHT_ANSWER)
    session = world.service.session(session_id)
    real = [question for question in session.asked if question in session.question_ids]
    assert [check.question_id for check in session.answer_checks] == real
    assert all(check.correct for check in session.answer_checks)
    assert all(check.voice_score is not None for check in session.answer_checks)
    assert not session.duress


def test_wrong_answer_is_not_correct(world: World) -> None:
    """An answer that matches nothing stored counts as wrong."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, WRONG_ANSWER)
    session = world.service.session(session_id)
    assert session.answer_checks
    assert not any(check.correct for check in session.answer_checks)
    assert not session.duress


def test_late_answer_counts_as_wrong(world: World) -> None:
    """The time limit is measured on the server; a right answer after it is wrong."""
    session_id = _named_session(world, ENROLLED_VOICE)
    world.service.next_question(session_id)
    timeout = world.settings.questions.answer_timeout_s
    world.clock.now = START + timedelta(seconds=timeout) + timedelta(milliseconds=1)
    world.service.submit_answer(session_id, RIGHT_ANSWER)
    _answer_all(world, session_id, RIGHT_ANSWER)
    session = world.service.session(session_id)
    # The first question may be a decoy, so the outcome of the late answer is looked up.
    late = session.asked[0]
    for check in session.answer_checks:
        assert check.correct == (check.question_id != late)


def test_answer_at_the_time_limit_is_in_time(world: World) -> None:
    """An answer arriving exactly at the time limit still counts."""
    session_id = _named_session(world, ENROLLED_VOICE)
    world.service.next_question(session_id)
    world.clock.now = START + timedelta(seconds=world.settings.questions.answer_timeout_s)
    world.service.submit_answer(session_id, RIGHT_ANSWER)
    _answer_all(world, session_id, RIGHT_ANSWER)
    assert all(check.correct for check in world.service.session(session_id).answer_checks)


def _duress_on_every_question(world: World) -> None:
    """Give every assigned question a duress answer, so whichever is asked carries one.

    Args:
        world: The fixture holding the enrolled user.
    """
    assigned = POOL_IDS[: world.settings.questions.assigned_per_user]
    answers = tuple(
        _stored(question_id, text, is_duress)
        for question_id in assigned
        for text, is_duress in ((REGULAR_TEXT, False), (DURESS_TEXT, True))
    )
    _replace_answers(world, answers)


def test_duress_answer_is_flagged_and_counts_as_correct(world: World) -> None:
    """The duress answer seems to work, so the user seems to get in, and raises the flag."""
    _duress_on_every_question(world)
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, DURESS_ANSWER)
    session = world.service.session(session_id)
    assert session.duress
    assert all(check.correct for check in session.answer_checks)


def test_late_duress_answer_is_still_flagged(world: World) -> None:
    """A coerced user who answers late is still protected by the alarm."""
    _duress_on_every_question(world)
    session_id = _named_session(world, ENROLLED_VOICE)
    while world.service.next_question(session_id) is not None:
        world.clock.now += timedelta(seconds=world.settings.questions.answer_timeout_s + 1)
        world.service.submit_answer(session_id, DURESS_ANSWER)
    session = world.service.session(session_id)
    assert session.duress
    assert not any(check.correct for check in session.answer_checks)


def test_duress_answer_of_another_question_is_wrong(world: World) -> None:
    """The duress answer belongs to its own question only."""
    session_id = _named_session(world, ENROLLED_VOICE)
    asked = world.service.session(session_id).asked
    _answer_all(world, session_id, DURESS_ANSWER)
    session = world.service.session(session_id)
    assert session.duress == (DURESS_QUESTION in asked)
    for check in session.answer_checks:
        assert check.correct == (check.question_id == DURESS_QUESTION)


def test_dummy_session_answers_are_never_correct(world: World) -> None:
    """An unknown name has nothing stored, so no answer matches and no voice is scored."""
    session_id = _named_session(world, UNKNOWN_VOICE)
    _answer_all(world, session_id, UNKNOWN_RIGHT_ANSWER)
    session = world.service.session(session_id)
    assert len(session.answer_checks) == world.settings.questions.max_asked
    assert not any(check.correct for check in session.answer_checks)
    assert all(check.voice_score is None for check in session.answer_checks)
    assert not session.duress


@pytest.mark.parametrize("voice", [ENROLLED_VOICE, UNKNOWN_VOICE])
def test_every_answer_costs_the_same_hash_checks(world: World, voice: bytes) -> None:
    """Real, decoy and dummy answers check two hashes each, so timing tells nothing apart."""
    session_id = _named_session(world, voice)
    world.hasher.verified = 0
    texts = _answer_all(world, session_id, RIGHT_ANSWER)
    assert world.hasher.verified == 2 * len(texts)


def test_answer_voice_is_scored_against_the_answer_embedding(world: World) -> None:
    """A stored answer embedding is preferred to the name voiceprint."""
    other = FakeSpeakerEncoder().embed(_speech(world.settings, OTHER_RIGHT_ANSWER))
    assigned = POOL_IDS[: world.settings.questions.assigned_per_user]
    _replace_answers(
        world,
        tuple(_stored(question_id, REGULAR_TEXT, False, other) for question_id in assigned),
    )
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, OTHER_RIGHT_ANSWER)
    for check in world.service.session(session_id).answer_checks:
        assert check.voice_score == pytest.approx(1.0)


def test_answer_voice_falls_back_to_the_name_voiceprint(world: World) -> None:
    """Without an answer embedding the clip is scored against the name voiceprint."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, OTHER_RIGHT_ANSWER)
    name_voiceprint = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    probe = FakeSpeakerEncoder().embed(_speech(world.settings, OTHER_RIGHT_ANSWER))
    expected = FakeSpeakerEncoder().score(name_voiceprint, probe)
    for check in world.service.session(session_id).answer_checks:
        assert check.voice_score == pytest.approx(expected)


def test_unusable_answer_embedding_falls_back_to_the_name_voiceprint(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """An answer embedding of another model is logged and replaced by the name voiceprint."""
    foreign = Embedding(values=(1.0, 0.0), model="another-model")
    assigned = POOL_IDS[: world.settings.questions.assigned_per_user]
    _replace_answers(
        world,
        tuple(_stored(question_id, REGULAR_TEXT, False, foreign) for question_id in assigned),
    )
    session_id = _named_session(world, ENROLLED_VOICE)
    with caplog.at_level(logging.ERROR, logger="sesame.services.verification"):
        _answer_all(world, session_id, RIGHT_ANSWER)
    name_voiceprint = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    probe = FakeSpeakerEncoder().embed(_speech(world.settings, RIGHT_ANSWER))
    expected = FakeSpeakerEncoder().score(name_voiceprint, probe)
    checks = world.service.session(session_id).answer_checks
    assert checks
    assert all(check.voice_score == pytest.approx(expected) for check in checks)
    assert "the answer embedding of question" in caplog.text


def test_every_answer_is_scored_for_stress_against_the_baseline(world: World) -> None:
    """Each answer clip adds a stress score, measured against the decrypted baseline."""
    session_id = _named_session(world, ENROLLED_VOICE)
    texts = _answer_all(world, session_id, RIGHT_ANSWER)
    session = world.service.session(session_id)
    baseline = session.baseline
    assert baseline is not None
    expected = FakeStressDetector().score(_speech(world.settings, RIGHT_ANSWER), baseline)
    assert len(session.stress_scores) == 1 + len(texts)
    assert session.stress_scores[1:] == [pytest.approx(expected.value)] * len(texts)


def test_unrecognized_answer_can_be_given_again(world: World) -> None:
    """When no words are recognized the question keeps waiting with the same time limit."""
    session_id = _named_session(world, ENROLLED_VOICE)
    world.service.next_question(session_id)
    pending = world.service.session(session_id).pending
    with pytest.raises(AnswerNotRecognizedError):
        world.service.submit_answer(session_id, MUMBLE)
    session = world.service.session(session_id)
    assert session.pending == pending
    assert len(session.stress_scores) == 1
    world.service.submit_answer(session_id, RIGHT_ANSWER)
    assert world.service.session(session_id).pending is None


def test_silent_answer_keeps_the_question_waiting(world: World) -> None:
    """A clip with no speech is refused and the question can still be answered."""
    session_id = _named_session(world, ENROLLED_VOICE)
    world.service.next_question(session_id)
    with pytest.raises(SilentClipError):
        world.service.submit_answer(session_id, to_wav_bytes(silence(1.0)))
    assert world.service.session(session_id).pending is not None
