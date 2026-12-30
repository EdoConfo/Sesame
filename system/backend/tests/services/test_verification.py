"""Tests for the steps and the final decision of the verification use case, with fakes only."""

import logging
import random
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from sesame.adapters.antispoof.fake import FakeSpoofDetector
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
from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.config import ScoreNormParams, Settings, load_settings
from sesame.domain.decoys import decoys_for_name, pair_questions, questions_for_unknown
from sesame.domain.models import (
    PROSODY_BASELINE_MODEL,
    AudioClip,
    Embedding,
    Outcome,
    Profile,
    Question,
    SpoofScore,
    StoredAnswer,
    StressScore,
    TrueLabel,
)
from sesame.domain.stepup import questions_to_ask
from sesame.domain.template import updated_template
from sesame.ports.antispoof import SpoofDetectorError
from sesame.ports.prosody import StressDetectorError
from sesame.ports.storage import StorageError
from sesame.services.analysis import ClipAnalysis
from sesame.services.enrollment import EnrollmentService
from sesame.services.verification import (
    AnswerNotRecognizedError,
    ClipTooShortError,
    DecisionNotTakenError,
    DigitsAlreadySubmittedError,
    DigitsNotRecognizedError,
    InvalidClipError,
    InvalidLabelError,
    InvalidLanguageError,
    InvalidPoolError,
    LabelingDisabledError,
    NameAlreadySubmittedError,
    NameLockedError,
    NameNotRecognizedError,
    NameNotSubmittedError,
    NoChallengePendingError,
    NoQuestionPendingError,
    QuestionsNotDoneError,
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
# Phonetic forms of the claimed names, from which the service computes their keys.
ENROLLED_PHONETIC = "mario rosi"
UNKNOWN_PHONETIC = "luigi bianki"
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
WRONG_ANSWER = to_wav_bytes(tone(220.0, 1.7))
OTHER_RIGHT_ANSWER = to_wav_bytes(noise(1.5, seed=7))
UNKNOWN_RIGHT_ANSWER = to_wav_bytes(tone(330.0, 1.5))
OTHER_WRONG_ANSWER = to_wav_bytes(noise(1.7, seed=7))
# The fake encoder scores tones of different lengths as different voices but ignores the
# amplitude, so the later clips of the genuine user are the enrolled tone at other amplitudes.
GENUINE_ANSWER = to_wav_bytes(tone(220.0, 1.0, amplitude=0.45))
GENUINE_WRONG_ANSWER = to_wav_bytes(tone(220.0, 1.0, amplitude=0.4))
# The digits said by the enrolled voice, by another voice and by the voice of the unknown name;
# what each says is scripted by the test once the challenge is known.
DIGITS = to_wav_bytes(tone(220.0, 1.0, amplitude=0.35))
OTHER_DIGITS = to_wav_bytes(noise(1.8, seed=7))
UNKNOWN_DIGITS = to_wav_bytes(tone(330.0, 1.8))
# Pitch of a thief who knows the answers: far enough from the enrolled tone for the fake encoder
# to score it below `t_low`.
THIEF_PITCH_HZ = 440.0
# Pitch of a thief whose voice the fake encoder scores below the default `t_voice`, but close
# enough for right answers and digits to lift the fused score to `t_final`.
CLOSE_THIEF_PITCH_HZ = 265.0
# Every answer of the enrolled user is the same, so a clip is right whichever real question is
# asked.
REGULAR_TEXT = "rex"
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


class SpyAttemptStore(MemoryAttemptStore):
    """In-memory attempt store that keeps the outcome of every recorded attempt."""

    def __init__(self) -> None:
        """Build an empty store."""
        super().__init__()
        self.outcomes: dict[str, Outcome] = {}

    def record(self, name_key: bytes, outcome: Outcome) -> str:
        """Keep the outcome and delegate the record."""
        attempt_id = super().record(name_key, outcome)
        self.outcomes[attempt_id] = outcome
        return attempt_id


class BaselineRefusingDetector(FakeStressDetector):
    """Fake stress detector that refuses every baseline, as a detector may for a bad one."""

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Refuse any baseline and score the clip alone without one."""
        if baseline is not None:
            raise StressDetectorError("The baseline is refused.")
        return super().score(clip, None)


class ScriptedStressDetector(FakeStressDetector):
    """Fake stress detector that gives fixed scores, chosen by the test, to the clips."""

    def __init__(self, default: float) -> None:
        """Build the detector.

        Args:
            default: Stress score of every clip not scripted, in [0, 1].
        """
        super().__init__()
        self.default: float = default
        self.scripted: dict[bytes, float] = {}

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Return the score scripted for the samples of the clip, or the default one."""
        return StressScore(value=self.scripted.get(clip.samples, self.default))


class RefusingSpoofDetector(FakeSpoofDetector):
    """Fake spoof detector that refuses every clip while `refusing` is set."""

    def __init__(self) -> None:
        """Build the detector, accepting clips at first."""
        super().__init__()
        self.refusing: bool = False

    def score(self, clip: AudioClip) -> SpoofScore:
        """Refuse the clip while `refusing` is set, otherwise delegate it."""
        if self.refusing:
            raise SpoofDetectorError("The clip cannot be scored.")
        return super().score(clip)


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
        spoof: The spoof detector of the service, which treats every clip as live until marked.
    """

    service: VerificationService
    clock: Clock
    profiles: SpyProfileStore
    attempts: SpyAttemptStore
    transcriber: FakeTranscriber
    settings: Settings
    hasher: SpyHasher
    spoof: FakeSpoofDetector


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


def _stored(question_id: str, text: str, embedding: Embedding | None = None) -> StoredAnswer:
    """Store an answer as enrollment does, hashed with a salt of its own.

    Args:
        question_id: The question answered.
        text: The normalized answer.
        embedding: Voice embedding of the answer clip, or None.

    Returns:
        The stored answer.
    """
    hasher = FakeAnswerHasher()
    salt = hasher.new_salt() + question_id.encode()
    return StoredAnswer(
        question_id=question_id,
        answer_hash=hasher.hash(text, salt),
        salt=salt,
        embedding_ciphertext=None
        if embedding is None
        else FakeEmbeddingCipher().encrypt(embedding),
    )


def _profile(settings: Settings, speech: AudioClip) -> Profile:
    """Build the profile of the enrolled user from one clip of their voice.

    Args:
        settings: The default settings.
        speech: Trimmed clip of the user's voice.

    Returns:
        A profile with ten assigned questions, all answered `REGULAR_TEXT` with no answer
        embedding, the voiceprint of `speech` and the features of `speech` as calm baseline.
    """
    cipher = FakeEmbeddingCipher()
    features = FakeStressDetector().features(speech)
    baseline = Embedding(
        values=tuple(features[name] for name in sorted(features)), model=PROSODY_BASELINE_MODEL
    )
    assigned = POOL_IDS[: settings.questions.assigned_per_user]
    answers = [_stored(question_id, REGULAR_TEXT) for question_id in assigned]
    return Profile(
        id="profile-mario",
        name_key=FakeNameKeyer().name_key(ENROLLED_PHONETIC),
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
    # The fake encoder scores in [0, 1], so its scores are normalized on that range rather than
    # on the placeholder range of the cosine similarity of the real models.
    voice_range = ScoreNormParams(min=0.0, max=1.0, mean=0.5, std=0.25)
    verification = settings.verification
    settings = replace(
        settings,
        verification=replace(
            verification, norm_params=replace(verification.norm_params, voice=voice_range)
        ),
    )
    clock = Clock()
    profiles = SpyProfileStore()
    profiles.add(_profile(settings, _speech(settings, ENROLLED_VOICE)))
    attempts = SpyAttemptStore()
    transcriber = FakeTranscriber()
    # Spoken names are written with case and punctuation, as a recognizer does.
    transcriber.register(_speech(settings, ENROLLED_VOICE), "Mario Rossi.")
    transcriber.register(_speech(settings, OTHER_VOICE), "Mario Rossi")
    transcriber.register(_speech(settings, UNKNOWN_VOICE), "Luigi Bianchi")
    # Answers are written with case and punctuation too, as a recognizer does.
    for data in (RIGHT_ANSWER, GENUINE_ANSWER, OTHER_RIGHT_ANSWER, UNKNOWN_RIGHT_ANSWER):
        transcriber.register(_speech(settings, data), "Rex.")
    for data in (WRONG_ANSWER, GENUINE_WRONG_ANSWER, OTHER_WRONG_ANSWER):
        transcriber.register(_speech(settings, data), "Max")
    hasher = SpyHasher()
    spoof = FakeSpoofDetector()
    service = VerificationService(
        encoder=FakeSpeakerEncoder(),
        transcriber=transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        spoof=spoof,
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
    return World(service, clock, profiles, attempts, transcriber, settings, hasher, spoof)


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
    assert session.name_key == FakeNameKeyer().name_key(ENROLLED_PHONETIC)
    assert session.voice_score == pytest.approx(1.0)


@pytest.mark.parametrize("transcript", ["mario rosi", "Mario Rossi", "MARIO ROSSY"])
def test_small_transcription_error_still_finds_the_profile(world: World, transcript: str) -> None:
    """A transcript that differs only in spelling gives the key of the enrolled profile."""
    clip = to_wav_bytes(tone(220.0, 1.1))
    world.transcriber.register(_speech(world.settings, clip), transcript)
    session_id = world.service.start("en")
    world.service.submit_name(session_id, clip)
    session = world.service.session(session_id)
    assert session.profile is not None
    assert session.profile.id == "profile-mario"


def test_different_name_does_not_find_the_profile(world: World) -> None:
    """A name that sounds different is not taken for the enrolled one."""
    clip = to_wav_bytes(tone(220.0, 1.1))
    world.transcriber.register(_speech(world.settings, clip), "Maria Rossi")
    session_id = world.service.start("en")
    world.service.submit_name(session_id, clip)
    assert world.service.session(session_id).profile is None


def test_name_enrolled_by_the_service_is_found_from_a_misspelt_transcript(world: World) -> None:
    """Enrollment and verification build the same phonetic key from the same name."""
    profiles = MemoryProfileStore()
    keyer = FakeNameKeyer()
    enrollment = EnrollmentService(
        encoder=FakeSpeakerEncoder(),
        transcriber=world.transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(world.settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        store=profiles,
        cipher=FakeEmbeddingCipher(),
        hasher=FakeAnswerHasher(),
        name_keyer=keyer,
        name_cipher=FakeNameCipher(),
        settings=world.settings,
        rng=random.Random(0),
        pool=POOL,
    )
    started = enrollment.start("Mario Rossi", "it")
    for index in range(world.settings.speaker.enrollment_takes.min):
        enrollment.add_name_take(started.enrollment_id, to_wav_bytes(tone(400.0 + index, 1.0)))
    for index, question_id in enumerate(started.question_ids):
        answer = to_wav_bytes(tone(900.0 + index, 1.0))
        world.transcriber.register(_speech(world.settings, answer), f"answer {index}")
        enrollment.add_answer(started.enrollment_id, question_id, answer)
    profile_id = enrollment.finish(started.enrollment_id)
    verification = VerificationService(
        encoder=FakeSpeakerEncoder(),
        transcriber=world.transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(world.settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        spoof=FakeSpoofDetector(),
        profiles=profiles,
        attempts=MemoryAttemptStore(),
        cipher=FakeEmbeddingCipher(),
        hasher=FakeAnswerHasher(),
        name_keyer=keyer,
        settings=world.settings,
        pool=POOL,
        rng=random.Random(SEED),
        clock=world.clock,
    )
    clip = to_wav_bytes(tone(220.0, 1.1))
    world.transcriber.register(_speech(world.settings, clip), "mario rosi")
    session_id = verification.start("it")
    verification.submit_name(session_id, clip)
    session = verification.session(session_id)
    assert session.profile is not None
    assert session.profile.id == profile_id


def test_name_step_logs_no_name_or_key(world: World, caplog: pytest.LogCaptureFixture) -> None:
    """The name step logs the session only: no transcript, normalized name or phonetic form."""
    caplog.set_level(logging.DEBUG)
    world.service.submit_name(world.service.start("en"), ENROLLED_VOICE)
    logged = caplog.text.lower()
    assert "mario" not in logged
    assert "rossi" not in logged
    assert "rosi" not in logged
    assert FakeNameKeyer().name_key(ENROLLED_PHONETIC).hex() not in logged


def test_another_voice_scores_lower(world: World) -> None:
    """Claiming the name with another voice still finds the profile, with a lower score."""
    session_id = world.service.start("en")
    world.service.submit_name(session_id, OTHER_VOICE)
    session = world.service.session(session_id)
    assert session.profile is not None
    assert session.voice_score is not None
    assert session.voice_score < 0.9


def test_enrolled_name_takes_the_assigned_questions_once_each(world: World) -> None:
    """The assigned questions come from the profile, in the order they are stored."""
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
    name_key = FakeNameKeyer().name_key(UNKNOWN_PHONETIC)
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
    for name in (ENROLLED_PHONETIC, UNKNOWN_PHONETIC):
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
    for name in (ENROLLED_PHONETIC, UNKNOWN_PHONETIC):
        world.attempts.set_lock(FakeNameKeyer().name_key(name), 0, until)
    encoder = SpyEncoder()
    service = _rebuild(world, encoder=encoder)
    with pytest.raises(NameLockedError):
        service.submit_name(service.start("en"), voice)
    assert encoder.embedded == 0


def test_expired_lock_lets_the_name_through(world: World) -> None:
    """A lock whose end has passed no longer refuses the name."""
    world.attempts.set_lock(FakeNameKeyer().name_key(ENROLLED_PHONETIC), 0, START)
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
    settings: Settings | None = None,
    spoof: FakeSpoofDetector | None = None,
    demo_mode: Callable[[], bool] | None = None,
) -> VerificationService:
    """Build a service like the one of `world`, with some of its parts replaced.

    Args:
        world: The fixture whose fakes are reused.
        pool: The question pool of the new service.
        sessions: The repository the new service keeps its sessions in; a new one if omitted.
        encoder: The speaker encoder of the new service; a new fake if omitted.
        stress: The stress detector of the new service; a new fake if omitted.
        settings: The settings of the new service; those of `world` if omitted.
        spoof: The spoof detector of the new service; that of `world` if omitted.
        demo_mode: Tells whether demo mode is on; the value of the settings if omitted.

    Returns:
        The new service.
    """
    return VerificationService(
        encoder=FakeSpeakerEncoder() if encoder is None else encoder,
        transcriber=world.transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(world.settings.audio.vad_margin_s),
        stress=FakeStressDetector() if stress is None else stress,
        spoof=world.spoof if spoof is None else spoof,
        profiles=world.profiles,
        attempts=world.attempts,
        cipher=FakeEmbeddingCipher(),
        hasher=FakeAnswerHasher(),
        name_keyer=FakeNameKeyer(),
        settings=world.settings if settings is None else settings,
        pool=pool,
        rng=random.Random(SEED),
        sessions=sessions,
        clock=world.clock,
        demo_mode=demo_mode,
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
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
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
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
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
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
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
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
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


def test_wrong_answer_is_not_correct(world: World) -> None:
    """An answer that matches nothing stored counts as wrong."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, WRONG_ANSWER)
    session = world.service.session(session_id)
    assert session.answer_checks
    assert not any(check.correct for check in session.answer_checks)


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


def test_dummy_session_answers_are_never_correct(world: World) -> None:
    """An unknown name has nothing stored, so no answer matches and no voice is scored."""
    session_id = _named_session(world, UNKNOWN_VOICE)
    _answer_all(world, session_id, UNKNOWN_RIGHT_ANSWER)
    session = world.service.session(session_id)
    assert len(session.answer_checks) == world.settings.questions.max_asked
    assert not any(check.correct for check in session.answer_checks)
    assert all(check.voice_score is None for check in session.answer_checks)


@pytest.mark.parametrize("voice", [ENROLLED_VOICE, UNKNOWN_VOICE])
def test_every_answer_costs_the_same_hash_checks(world: World, voice: bytes) -> None:
    """Real, decoy and dummy answers check one hash each, so timing tells nothing apart."""
    session_id = _named_session(world, voice)
    world.hasher.verified = 0
    texts = _answer_all(world, session_id, RIGHT_ANSWER)
    assert world.hasher.verified == len(texts)


def test_answer_voice_is_scored_against_the_answer_embedding(world: World) -> None:
    """A stored answer embedding is preferred to the name voiceprint."""
    other = FakeSpeakerEncoder().embed(_speech(world.settings, OTHER_RIGHT_ANSWER))
    assigned = POOL_IDS[: world.settings.questions.assigned_per_user]
    _replace_answers(
        world,
        tuple(_stored(question_id, REGULAR_TEXT, other) for question_id in assigned),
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
        tuple(_stored(question_id, REGULAR_TEXT, foreign) for question_id in assigned),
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


def _say_digits(world: World, session_id: str, clip: bytes, spoken: str | None = None) -> str:
    """Ask for the challenge and script what the digits clip says.

    Args:
        world: The fixture.
        session_id: A session whose questions are all answered.
        clip: The digits clip.
        spoken: What the clip says; the digits of the challenge, one word each, if omitted.

    Returns:
        The digits of the challenge.
    """
    digits = world.service.challenge(session_id)
    text = " ".join(digits) if spoken is None else spoken
    world.transcriber.register(_speech(world.settings, clip), text)
    return digits


def _verify(
    world: World, voice: bytes, answer: bytes, digits: bytes, spoken: str | None = None
) -> str:
    """Run a verification up to the digits, without submitting them.

    Args:
        world: The fixture.
        voice: The name clip.
        answer: The clip given to every question.
        digits: The digits clip, scripted to say `spoken`.
        spoken: What the digits clip says; the right digits if omitted.

    Returns:
        The identifier of the session.
    """
    session_id = _named_session(world, voice)
    _answer_all(world, session_id, answer)
    _say_digits(world, session_id, digits, spoken)
    return session_id


def test_genuine_user_is_accepted(world: World) -> None:
    """The enrolled voice with the right answers and digits gets in."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    result = world.service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ACCEPT
    assert result.details is None


def _verify_impostor(world: World) -> tuple[str, bytes]:
    """Claim the enrolled name with a voice that does not match and every answer wrong.

    The fake encoder scores `OTHER_VOICE` just above the default `t_voice`, so the impostor is a
    tone it scores well below.

    Args:
        world: The fixture.

    Returns:
        The identifier of the session and the digits clip, which says the right digits.
    """
    name = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0))
    answer = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0, amplitude=0.45))
    digits = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0, amplitude=0.35))
    world.transcriber.register(_speech(world.settings, name), "Mario Rossi")
    world.transcriber.register(_speech(world.settings, answer), "Max")
    return _verify(world, name, answer, digits), digits


def test_impostor_is_rejected(world: World) -> None:
    """Another voice with every answer wrong is rejected, not let in with an alarm."""
    session_id, digits = _verify_impostor(world)
    assert world.service.submit_digits(session_id, digits).outcome is Outcome.REJECT


def test_stolen_answers_without_the_voice_are_rejected(world: World) -> None:
    """Another voice with every answer and the digits right is still rejected.

    The thief is a tone the fake encoder scores below `t_low`, so the most questions are asked
    and all of them are answered right: the knowledge alone must not reach `t_final`.
    """
    name = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0))
    answer = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0, amplitude=0.45))
    digits = to_wav_bytes(tone(THIEF_PITCH_HZ, 1.0, amplitude=0.35))
    world.transcriber.register(_speech(world.settings, name), "Mario Rossi")
    world.transcriber.register(_speech(world.settings, answer), "Rex.")
    service = _rebuild(world, settings=replace(world.settings, demo_mode=True))
    world.service = service
    session_id = _verify(world, name, answer, digits)
    checks = service.session(session_id).answer_checks
    assert len(checks) == world.settings.questions.max_asked
    assert all(check.correct for check in checks)
    result = service.submit_digits(session_id, digits)
    assert result.outcome is Outcome.REJECT
    assert result.details is not None
    assert result.details.digits_ok
    assert result.details.fused < result.details.t_final


def test_stolen_answers_with_a_close_voice_are_rejected(world: World) -> None:
    """A different but similar voice with every answer and the digits right is rejected.

    Its fused score reaches `t_final`, so only the check of the voice on its own rejects it.
    """
    name = to_wav_bytes(tone(CLOSE_THIEF_PITCH_HZ, 1.0))
    answer = to_wav_bytes(tone(CLOSE_THIEF_PITCH_HZ, 1.0, amplitude=0.45))
    digits = to_wav_bytes(tone(CLOSE_THIEF_PITCH_HZ, 1.0, amplitude=0.35))
    world.transcriber.register(_speech(world.settings, name), "Mario Rossi")
    world.transcriber.register(_speech(world.settings, answer), "Rex.")
    service = _rebuild(world, settings=replace(world.settings, demo_mode=True))
    world.service = service
    session_id = _verify(world, name, answer, digits)
    checks = service.session(session_id).answer_checks
    assert all(check.correct for check in checks)
    result = service.submit_digits(session_id, digits)
    assert result.outcome is Outcome.REJECT
    assert result.details is not None
    assert result.details.digits_ok
    assert result.details.answers_ok == result.details.answers_asked
    assert result.details.fused >= result.details.t_final
    assert result.details.voice < result.details.t_voice
    assert result.details.t_voice == world.settings.verification.t_voice


def test_unknown_name_is_rejected(world: World) -> None:
    """A name that is not enrolled goes through every step and is rejected at the end."""
    session_id = _verify(world, UNKNOWN_VOICE, UNKNOWN_RIGHT_ANSWER, UNKNOWN_DIGITS)
    assert world.service.submit_digits(session_id, UNKNOWN_DIGITS).outcome is Outcome.REJECT


def test_wrong_digits_are_rejected(world: World) -> None:
    """Everything else right, digits that differ from the challenge reject."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    digits = world.service.challenge(session_id)
    wrong = "".join(str((int(digit) + 1) % 10) for digit in digits)
    world.transcriber.register(_speech(world.settings, DIGITS), wrong)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT


def test_late_digits_are_rejected(world: World) -> None:
    """The time limit of the challenge is measured on the server; right digits after it reject."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    world.clock.now += timedelta(seconds=world.settings.challenge.timeout_s + 1)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT


@pytest.mark.parametrize("replayed", [ENROLLED_VOICE, GENUINE_ANSWER, DIGITS])
def test_replay_is_rejected(world: World, replayed: bytes) -> None:
    """A single clip found spoofed rejects the whole verification, whichever step it was."""
    world.spoof.mark(_speech(world.settings, replayed))
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT


def test_every_clip_is_checked_for_spoofing(world: World) -> None:
    """The name, every answer and the digits each add a bona fide probability."""
    session_id = _named_session(world, ENROLLED_VOICE)
    texts = _answer_all(world, session_id, GENUINE_ANSWER)
    _say_digits(world, session_id, DIGITS)
    world.service.submit_digits(session_id, DIGITS)
    assert len(world.service.session(session_id).bonafide_probs) == 1 + len(texts) + 1


def test_every_answer_wrong_raises_the_silent_alarm(world: World) -> None:
    """The enrolled voice with every answer wrong seems to get in and raises the alarm."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_WRONG_ANSWER, DIGITS)
    result = world.service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ALARM
    assert result.details is None


def test_one_right_answer_raises_no_alarm(world: World) -> None:
    """A single right answer to a real question leaves the decision to the fused score.

    Every decoy is answered wrongly too, which must not count.
    """
    service = _demo_world(world)
    session_id = _named_session(world, ENROLLED_VOICE)
    session = service.session(session_id)
    right = next(question for question in session.asked if question in session.question_ids)
    while service.next_question(session_id) is not None:
        clip = GENUINE_ANSWER if session.pending == right else GENUINE_WRONG_ANSWER
        service.submit_answer(session_id, clip)
    _say_digits(world, session_id, DIGITS)
    result = service.submit_digits(session_id, DIGITS)
    assert result.details is not None
    assert (result.details.answers_ok, result.details.answers_asked) == (1, 2)
    assert not result.details.duress
    assert result.details.fused >= result.details.t_final
    assert result.outcome is Outcome.ACCEPT


def test_right_answers_to_decoys_do_not_hide_the_alarm(world: World) -> None:
    """Only the user's assigned questions count, whatever is said to the decoys."""
    session_id = _named_session(world, ENROLLED_VOICE)
    session = world.service.session(session_id)
    while world.service.next_question(session_id) is not None:
        is_real = session.pending in session.question_ids
        world.service.submit_answer(session_id, GENUINE_WRONG_ANSWER if is_real else GENUINE_ANSWER)
    _say_digits(world, session_id, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ALARM


def test_wrong_digits_reject_with_every_answer_wrong(world: World) -> None:
    """The coercion signal never makes up for wrong digits."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_WRONG_ANSWER, DIGITS, spoken="nothing")
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT


def test_question_count_does_not_depend_on_the_answers(world: World) -> None:
    """The same voice meets as many questions whether its answers are right or wrong."""
    counts = {
        len(_answer_all(world, _named_session(world, ENROLLED_VOICE), answer))
        for answer in (GENUINE_ANSWER, GENUINE_WRONG_ANSWER)
    }
    assert counts == {2 * world.settings.questions.min_asked}


def test_demo_mode_shows_the_coercion_signal(world: World) -> None:
    """The details report every answer wrong with a matching voice as `duress`."""
    service = _demo_world(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_WRONG_ANSWER, DIGITS)
    details = service.submit_digits(session_id, DIGITS).details
    assert details is not None
    assert details.duress
    assert details.answers_ok == 0


def _fail(world: World, voice: bytes, digits: bytes) -> None:
    """Run one verification that is rejected for wrong digits.

    Args:
        world: The fixture.
        voice: The name clip.
        digits: The digits clip, scripted to say something else than the challenge.
    """
    session_id = _verify(world, voice, GENUINE_ANSWER, digits, spoken="nothing")
    assert world.service.submit_digits(session_id, digits).outcome is Outcome.REJECT


@pytest.mark.parametrize(
    ("voice", "digits", "name"),
    [
        (ENROLLED_VOICE, DIGITS, ENROLLED_PHONETIC),
        (UNKNOWN_VOICE, UNKNOWN_DIGITS, UNKNOWN_PHONETIC),
    ],
)
def test_name_is_locked_after_three_failures(
    world: World, voice: bytes, digits: bytes, name: str
) -> None:
    """The configured number of rejections locks the name key, enrolled or not."""
    max_failures = world.settings.lockout.max_failures
    for _ in range(max_failures - 1):
        _fail(world, voice, digits)
    # One failure short of the limit the name can still be claimed.
    world.service.submit_name(world.service.start("en"), voice)
    _fail(world, voice, digits)
    until = world.attempts.locked_until(FakeNameKeyer().name_key(name))
    assert until == world.clock.now + timedelta(minutes=world.settings.lockout.duration_min)
    with pytest.raises(NameLockedError):
        world.service.submit_name(world.service.start("en"), voice)


LOCKOUT_CASES = [
    (ENROLLED_VOICE, DIGITS, ENROLLED_PHONETIC),
    (UNKNOWN_VOICE, UNKNOWN_DIGITS, UNKNOWN_PHONETIC),
]


@pytest.mark.parametrize(("voice", "digits", "name"), LOCKOUT_CASES)
def test_parallel_sessions_cannot_pass_the_failure_limit(
    world: World, voice: bytes, digits: bytes, name: str
) -> None:
    """Sessions opened before the lock are rejected without a new decision, enrolled or not."""
    max_failures = world.settings.lockout.max_failures
    session_ids = [
        _verify(world, voice, GENUINE_ANSWER, digits, spoken="nothing")
        for _ in range(max_failures + 2)
    ]
    results = [world.service.submit_digits(session_id, digits) for session_id in session_ids]
    assert all(result.outcome is Outcome.REJECT for result in results)
    assert list(world.attempts.outcomes.values()) == [Outcome.REJECT] * max_failures
    late = [world.service.session(session_id) for session_id in session_ids[max_failures:]]
    assert all(session.attempt_id is None for session in late)
    # The extra sessions neither count as failures nor stretch the lock.
    name_key = FakeNameKeyer().name_key(name)
    assert world.attempts.failures(name_key) == 0
    assert world.attempts.locked_until(name_key) == world.clock.now + timedelta(
        minutes=world.settings.lockout.duration_min
    )


def test_genuine_session_opened_before_the_lock_is_rejected(world: World) -> None:
    """A session that would be accepted is still a try past the limit once the name is locked."""
    genuine = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    for _ in range(world.settings.lockout.max_failures):
        _fail(world, ENROLLED_VOICE, DIGITS)
    # The failing sessions scripted the shared digits clip to say something else.
    digits = world.service.session(genuine).challenge
    assert digits is not None
    world.transcriber.register(_speech(world.settings, DIGITS), " ".join(digits.digits))
    result = world.service.submit_digits(genuine, DIGITS)
    assert result.outcome is Outcome.REJECT
    assert world.service.session(genuine).attempt_id is None
    assert Outcome.ACCEPT not in world.attempts.outcomes.values()
    assert world.attempts.locked_until(FakeNameKeyer().name_key(ENROLLED_PHONETIC)) is not None


def test_duress_session_opened_before_the_lock_keeps_its_silent_alarm(world: World) -> None:
    """A coerced user is not refused because other sessions locked the name meanwhile."""
    coerced = _verify(world, ENROLLED_VOICE, GENUINE_WRONG_ANSWER, DIGITS)
    for _ in range(world.settings.lockout.max_failures):
        _fail(world, ENROLLED_VOICE, DIGITS)
    name_key = FakeNameKeyer().name_key(ENROLLED_PHONETIC)
    assert world.attempts.locked_until(name_key) is not None
    # The failing sessions scripted the shared digits clip to say something else.
    digits = world.service.session(coerced).challenge
    assert digits is not None
    world.transcriber.register(_speech(world.settings, DIGITS), " ".join(digits.digits))
    result = world.service.submit_digits(coerced, DIGITS)
    assert result.outcome is Outcome.ALARM
    attempt_id = world.service.session(coerced).attempt_id
    assert attempt_id is not None
    assert world.attempts.outcomes[attempt_id] is Outcome.ALARM
    # The alarm is concluded as on a name that is not locked, so it clears the count and lock.
    assert world.attempts.failures(name_key) == 0
    assert world.attempts.locked_until(name_key) is None


@pytest.mark.parametrize(("voice", "digits", "name"), LOCKOUT_CASES)
def test_concurrent_decisions_cannot_pass_the_failure_limit(
    world: World, voice: bytes, digits: bytes, name: str
) -> None:
    """Digits submitted at the same moment on several threads still lock after the limit."""
    max_failures = world.settings.lockout.max_failures
    session_ids = [
        _verify(world, voice, GENUINE_ANSWER, digits, spoken="nothing")
        for _ in range(max_failures + 3)
    ]
    barrier = threading.Barrier(len(session_ids))
    outcomes: list[Outcome] = []

    def decide(session_id: str) -> None:
        barrier.wait()
        outcomes.append(world.service.submit_digits(session_id, digits).outcome)

    threads = [threading.Thread(target=decide, args=(session_id,)) for session_id in session_ids]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert outcomes == [Outcome.REJECT] * len(session_ids)
    assert len(world.attempts.outcomes) == max_failures
    assert world.attempts.locked_until(FakeNameKeyer().name_key(name)) is not None


def test_acceptance_clears_the_failures(world: World) -> None:
    """A successful verification proves the user is there, so the count starts again."""
    for _ in range(world.settings.lockout.max_failures - 1):
        _fail(world, ENROLLED_VOICE, DIGITS)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    assert world.attempts.failures(FakeNameKeyer().name_key(ENROLLED_PHONETIC)) == 0


@pytest.mark.parametrize(
    ("voice", "answer", "digits"),
    [
        (ENROLLED_VOICE, GENUINE_ANSWER, DIGITS),
        (UNKNOWN_VOICE, UNKNOWN_RIGHT_ANSWER, UNKNOWN_DIGITS),
    ],
)
def test_attempt_is_recorded_and_kept_in_the_session(
    world: World, voice: bytes, answer: bytes, digits: bytes
) -> None:
    """Every decision is recorded, enrolled or not, and the session keeps the attempt id."""
    session_id = _verify(world, voice, answer, digits)
    result = world.service.submit_digits(session_id, digits)
    session = world.service.session(session_id)
    assert session.attempt_id is not None
    assert world.attempts.outcomes == {session.attempt_id: result.outcome}
    assert session.result == result


def test_demo_mode_shows_the_details(world: World) -> None:
    """With demo mode on the result carries the scores, thresholds and checks."""
    settings = replace(world.settings, demo_mode=True)
    service = _rebuild(world, settings=settings)
    world.service = service
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    result = service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ACCEPT
    details = result.details
    assert details is not None
    assert details.digits_ok
    assert not details.duress
    assert details.answers_ok == details.answers_asked == settings.questions.min_asked
    assert details.voice == pytest.approx(1.0)
    assert details.spoof == pytest.approx(0.0)
    assert details.fused >= details.t_final == settings.verification.t_final
    assert details.voice >= details.t_voice == settings.verification.t_voice
    assert details.spoof_threshold == pytest.approx(1.0 - settings.antispoof.threshold)
    assert details.stress_threshold == settings.prosody.stress_threshold


def test_demo_mode_shows_why_an_impostor_is_rejected(world: World) -> None:
    """The voice and the fused score of an impostor stay below their thresholds."""
    service = _rebuild(world, settings=replace(world.settings, demo_mode=True))
    world.service = service
    session_id, digits = _verify_impostor(world)
    details = service.submit_digits(session_id, digits).details
    assert details is not None
    assert details.digits_ok
    assert details.answers_ok == 0
    # Every answer is wrong, but with another voice that is no signal of coercion.
    assert not details.duress
    assert details.voice < world.settings.verification.t_voice
    assert details.fused < details.t_final


def _demo_world(world: World) -> VerificationService:
    """Rebuild the service of `world` with demo mode on and make it the service of `world`."""
    service = _rebuild(world, settings=replace(world.settings, demo_mode=True))
    world.service = service
    return service


def _decided_attempt(world: World, voice: bytes, answer: bytes, digits: bytes) -> tuple[str, str]:
    """Run a verification to its decision and return the session and its attempt identifier."""
    session_id = _verify(world, voice, answer, digits)
    world.service.submit_digits(session_id, digits)
    attempt_id = world.service.session(session_id).attempt_id
    assert attempt_id is not None
    return session_id, attempt_id


@pytest.mark.parametrize(
    ("voice", "answer", "digits", "label"),
    [
        (ENROLLED_VOICE, GENUINE_ANSWER, DIGITS, TrueLabel.GENUINE),
        (OTHER_VOICE, OTHER_WRONG_ANSWER, OTHER_DIGITS, TrueLabel.IMPOSTOR),
        (UNKNOWN_VOICE, UNKNOWN_RIGHT_ANSWER, UNKNOWN_DIGITS, TrueLabel.IMPOSTOR),
    ],
)
def test_demo_mode_labels_the_attempt_after_the_decision(
    world: World, voice: bytes, answer: bytes, digits: bytes, label: TrueLabel
) -> None:
    """The label reaches the recorded attempt, for enrolled and unknown names alike."""
    _demo_world(world)
    session_id, attempt_id = _decided_attempt(world, voice, answer, digits)
    world.service.label(session_id, label.value)
    assert world.attempts.label_of(attempt_id) is label


def test_a_new_label_replaces_the_previous_one(world: World) -> None:
    """The operator can correct a label while the session lasts."""
    _demo_world(world)
    session_id, attempt_id = _decided_attempt(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    world.service.label(session_id, "genuine")
    world.service.label(session_id, "replay")
    assert world.attempts.label_of(attempt_id) is TrueLabel.REPLAY


def test_label_before_the_decision_is_refused(world: World) -> None:
    """Nothing is recorded before the digits step, so there is no attempt to label."""
    _demo_world(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    with pytest.raises(DecisionNotTakenError):
        world.service.label(session_id, "genuine")
    assert world.attempts.outcomes == {}


def test_label_outside_demo_mode_answers_as_an_unknown_session(world: World) -> None:
    """With demo mode off a decided session cannot be labelled, and its existence is hidden."""
    session_id, attempt_id = _decided_attempt(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    with pytest.raises(LabelingDisabledError) as raised:
        world.service.label(session_id, "genuine")
    assert isinstance(raised.value, SessionNotFoundError)
    assert world.attempts.label_of(attempt_id) is None


def test_label_outside_demo_mode_is_refused_before_the_session_is_read(world: World) -> None:
    """An unknown session and a decided one get the same error when demo mode is off."""
    with pytest.raises(LabelingDisabledError):
        world.service.label("no-such-session", "genuine")


def test_unknown_label_is_refused(world: World) -> None:
    """Only the kinds of speaker of `TrueLabel` are accepted, never a name."""
    _demo_world(world)
    session_id, attempt_id = _decided_attempt(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    with pytest.raises(InvalidLabelError):
        world.service.label(session_id, "Mario Rossi")
    assert world.attempts.label_of(attempt_id) is None


def test_label_of_an_unknown_session_is_refused(world: World) -> None:
    """In demo mode, a session that does not exist is reported as such."""
    _demo_world(world)
    with pytest.raises(SessionNotFoundError) as raised:
        world.service.label("no-such-session", "genuine")
    assert not isinstance(raised.value, LabelingDisabledError)


def test_label_of_an_expired_session_is_refused(world: World) -> None:
    """The label must come while the session lasts, since the session holds the attempt id."""
    _demo_world(world)
    session_id, attempt_id = _decided_attempt(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    world.clock.now = START + timedelta(seconds=world.settings.verification.session_ttl_s)
    with pytest.raises(SessionExpiredError):
        world.service.label(session_id, "genuine")
    assert world.attempts.label_of(attempt_id) is None


def test_challenge_waits_for_every_answer(world: World) -> None:
    """The digits come last, after every question has been answered."""
    session_id = _named_session(world, ENROLLED_VOICE)
    with pytest.raises(QuestionsNotDoneError):
        world.service.challenge(session_id)
    world.service.next_question(session_id)
    with pytest.raises(QuestionsNotDoneError):
        world.service.challenge(session_id)


def test_challenge_before_the_name_is_refused(world: World) -> None:
    """A session with no claim has no questions answered, so no challenge."""
    with pytest.raises(QuestionsNotDoneError):
        world.service.challenge(world.service.start("en"))


def test_challenge_is_the_configured_length(world: World) -> None:
    """The challenge is a run of decimal digits of the configured length."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    digits = world.service.challenge(session_id)
    assert len(digits) == world.settings.challenge.digits
    assert digits.isdecimal()


def test_challenge_is_repeated_without_extra_time(world: World) -> None:
    """Asking again returns the same digits and keeps the time limit of the first request."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    digits = _say_digits(world, session_id, DIGITS)
    world.clock.now += timedelta(seconds=world.settings.challenge.timeout_s + 1)
    assert world.service.challenge(session_id) == digits
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT


def test_digits_without_a_challenge_are_refused(world: World) -> None:
    """The digits answer a challenge, which must be asked for first."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    with pytest.raises(NoChallengePendingError):
        world.service.submit_digits(session_id, DIGITS)


def test_digits_are_checked_once(world: World) -> None:
    """After the decision the challenge is used up and nothing can be submitted again."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    world.service.submit_digits(session_id, DIGITS)
    with pytest.raises(DigitsAlreadySubmittedError):
        world.service.submit_digits(session_id, DIGITS)
    with pytest.raises(DigitsAlreadySubmittedError):
        world.service.challenge(session_id)
    assert len(world.attempts.outcomes) == 1


def test_unrecognized_digits_can_be_repeated(world: World) -> None:
    """When no digits are recognized the challenge keeps waiting and nothing is decided."""
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    _say_digits(world, session_id, DIGITS)
    with pytest.raises(DigitsNotRecognizedError):
        world.service.submit_digits(session_id, MUMBLE)
    assert world.service.session(session_id).result is None
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT


def test_silent_digits_keep_the_challenge_waiting(world: World) -> None:
    """A clip with no speech is refused and the digits can still be given."""
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    with pytest.raises(SilentClipError):
        world.service.submit_digits(session_id, to_wav_bytes(silence(1.0)))
    assert not world.attempts.outcomes
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT


def test_stress_raises_the_silent_alarm(world: World) -> None:
    """A genuine session whose clips are all stressed lets the user in with the alarm."""
    threshold = world.settings.prosody.stress_threshold
    world.service = _rebuild(world, stress=ScriptedStressDetector(min(1.0, threshold + 0.1)))
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ALARM


def test_one_stressed_clip_among_calm_ones_raises_no_alarm(world: World) -> None:
    """Stress is averaged over the clips, so a single stressed clip is not enough."""
    stress = ScriptedStressDetector(0.0)
    stress.scripted[_speech(world.settings, DIGITS).samples] = 1.0
    world.service = _rebuild(world, stress=stress)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    result = world.service.submit_digits(session_id, DIGITS)
    stress_scores = world.service.session(session_id).stress_scores
    assert max(stress_scores) > world.settings.prosody.stress_threshold
    assert result.outcome is Outcome.ACCEPT


def test_clip_refused_by_the_spoof_detector_keeps_the_challenge_waiting(world: World) -> None:
    """A clip the detector cannot score is refused; the same challenge can still be answered."""
    spoof = RefusingSpoofDetector()
    world.service = _rebuild(world, spoof=spoof)
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    digits = _say_digits(world, session_id, DIGITS)
    spoof.refusing = True
    with pytest.raises(InvalidClipError):
        world.service.submit_digits(session_id, DIGITS)
    session = world.service.session(session_id)
    assert session.result is None
    assert not world.attempts.outcomes
    assert world.service.challenge(session_id) == digits
    spoof.refusing = False
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT


def test_name_refused_by_the_spoof_detector_is_not_claimed(world: World) -> None:
    """The name clip goes through the same check, and a refused one claims nothing."""
    spoof = RefusingSpoofDetector()
    spoof.refusing = True
    service = _rebuild(world, spoof=spoof)
    session_id = service.start("en")
    with pytest.raises(InvalidClipError):
        service.submit_name(session_id, ENROLLED_VOICE)
    assert not service.session(session_id).name_submitted


def _drift_voiceprint(world: World) -> Embedding:
    """Store a name voiceprint that has drifted slightly away from the enrolled voice.

    The name clip of the enrolled voice then scores high but not perfectly, so an update has
    room to move the voiceprint back towards it.

    Args:
        world: The fixture holding the enrolled user.

    Returns:
        The voiceprint stored.
    """
    encoder = FakeSpeakerEncoder()
    voice = encoder.embed(_speech(world.settings, ENROLLED_VOICE))
    other = encoder.embed(_speech(world.settings, OTHER_VOICE))
    drifted = updated_template(voice, other, 0.3)
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
    assert stored is not None
    world.profiles.update(
        replace(stored, name_embedding_ciphertext=FakeEmbeddingCipher().encrypt(drifted))
    )
    return drifted


def _voiceprint(world: World) -> Embedding:
    """Return the name voiceprint stored for the enrolled user, decrypted.

    Args:
        world: The fixture holding the enrolled user.

    Returns:
        The stored name voiceprint.
    """
    stored = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
    assert stored is not None
    return FakeEmbeddingCipher().decrypt(stored.name_embedding_ciphertext)


def _template_settings(
    world: World,
    enabled: bool | None = None,
    min_score: float | None = None,
    rate: float | None = None,
) -> None:
    """Rebuild the service of `world` with some template update settings changed.

    Args:
        world: The fixture, whose service and settings are replaced.
        enabled: Whether the update is applied; unchanged if omitted.
        min_score: Voice score needed to update; unchanged if omitted.
        rate: Share of the new embedding in the update; unchanged if omitted.
    """
    update = world.settings.speaker.template_update
    update = replace(
        update,
        enabled=update.enabled if enabled is None else enabled,
        min_score=update.min_score if min_score is None else min_score,
        rate=update.rate if rate is None else rate,
    )
    speaker = replace(world.settings.speaker, template_update=update)
    world.settings = replace(world.settings, speaker=speaker)
    world.service = _rebuild(world, settings=world.settings)


def test_high_score_acceptance_updates_the_voiceprint(world: World) -> None:
    """A confident acceptance moves the stored voiceprint towards the name clip, by the rate."""
    drifted = _drift_voiceprint(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    score = world.service.session(session_id).voice_score
    assert score is not None
    assert score >= world.settings.speaker.template_update.min_score
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    name = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    expected = updated_template(drifted, name, world.settings.speaker.template_update.rate)
    updated = _voiceprint(world)
    assert updated.model == drifted.model
    assert updated.values == pytest.approx(expected.values)
    encoder = FakeSpeakerEncoder()
    assert encoder.score(updated, name) > encoder.score(drifted, name)
    assert world.service.session(session_id).name_embedding is None


def test_updated_voiceprint_keeps_the_rest_of_the_profile(world: World) -> None:
    """Only the name voiceprint changes; the answers and the baseline stay as enrolled."""
    _drift_voiceprint(world)
    before = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    world.service.submit_digits(session_id, DIGITS)
    after = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
    assert before is not None
    assert after is not None
    assert after.name_embedding_ciphertext != before.name_embedding_ciphertext
    assert replace(after, name_embedding_ciphertext=before.name_embedding_ciphertext) == before


def test_score_below_the_threshold_leaves_the_voiceprint(world: World) -> None:
    """An acceptance whose name score is under the threshold does not touch the voiceprint."""
    drifted = _drift_voiceprint(world)
    name = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    score = FakeSpeakerEncoder().score(drifted, name)
    _template_settings(world, min_score=score + 0.01)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    assert _voiceprint(world) == drifted


def test_session_rejected_by_the_lock_leaves_the_voiceprint(world: World) -> None:
    """A genuine session rejected because the name was locked meanwhile adapts nothing."""
    drifted = _drift_voiceprint(world)
    genuine = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    score = world.service.session(genuine).voice_score
    assert score is not None
    assert score >= world.settings.speaker.template_update.min_score
    for _ in range(world.settings.lockout.max_failures):
        _fail(world, ENROLLED_VOICE, DIGITS)
    # The failing sessions scripted the shared digits clip to say something else.
    challenge = world.service.session(genuine).challenge
    assert challenge is not None
    world.transcriber.register(_speech(world.settings, DIGITS), " ".join(challenge.digits))
    assert world.service.submit_digits(genuine, DIGITS).outcome is Outcome.REJECT
    assert _voiceprint(world) == drifted
    assert world.service.session(genuine).name_embedding is None


def test_score_at_the_threshold_updates_the_voiceprint(world: World) -> None:
    """The threshold is inclusive: a score equal to it is enough."""
    drifted = _drift_voiceprint(world)
    name = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    _template_settings(world, min_score=FakeSpeakerEncoder().score(drifted, name))
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    assert _voiceprint(world) != drifted


def test_alarm_leaves_the_voiceprint(world: World) -> None:
    """A voice under duress is not a fair sample, so a silent alarm never updates."""
    drifted = _drift_voiceprint(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_WRONG_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ALARM
    assert _voiceprint(world) == drifted


def test_stress_alarm_leaves_the_voiceprint(world: World) -> None:
    """A stressed voice raises the alarm and is not used to update either."""
    drifted = _drift_voiceprint(world)
    world.service = _rebuild(world, stress=ScriptedStressDetector(default=1.0))
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ALARM
    assert _voiceprint(world) == drifted


def test_rejection_leaves_the_voiceprint(world: World) -> None:
    """A rejected attempt never updates, even with a high name score."""
    drifted = _drift_voiceprint(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS, spoken="nothing")
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.REJECT
    assert _voiceprint(world) == drifted
    # The embedding is dropped also when no update is made.
    assert world.service.session(session_id).name_embedding is None


def test_disabled_update_leaves_the_voiceprint(world: World) -> None:
    """With the update turned off, even a confident acceptance keeps the voiceprint."""
    drifted = _drift_voiceprint(world)
    _template_settings(world, enabled=False)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    assert _voiceprint(world) == drifted


def test_rate_zero_keeps_the_voiceprint(world: World) -> None:
    """With no weight on the new clip, the stored voiceprint keeps its values."""
    drifted = _drift_voiceprint(world)
    _template_settings(world, rate=0.0)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    assert _voiceprint(world).values == pytest.approx(drifted.values)


def test_updates_build_on_each_other(world: World) -> None:
    """Each update starts from the voiceprint stored by the previous one."""
    drifted = _drift_voiceprint(world)
    name = FakeSpeakerEncoder().embed(_speech(world.settings, ENROLLED_VOICE))
    rate = world.settings.speaker.template_update.rate
    for _ in range(2):
        session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
        assert world.service.submit_digits(session_id, DIGITS).outcome is Outcome.ACCEPT
    expected = updated_template(updated_template(drifted, name, rate), name, rate)
    assert _voiceprint(world).values == pytest.approx(expected.values)


def test_unknown_name_keeps_no_embedding(world: World) -> None:
    """A dummy session has no voiceprint to update, so it keeps no name embedding."""
    session_id = _named_session(world, UNKNOWN_VOICE)
    assert world.service.session(session_id).name_embedding is None


def test_voiceprint_that_cannot_be_combined_is_left_and_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """A voiceprint the update refuses stays as it was, and the decision is kept."""
    drifted = _drift_voiceprint(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    session = world.service.session(session_id)
    assert session.name_embedding is not None
    # An embedding of another length cannot be averaged with the stored voiceprint.
    session.name_embedding = Embedding(values=(1.0,), model=drifted.model)
    with caplog.at_level(logging.ERROR):
        result = world.service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ACCEPT
    assert _voiceprint(world) == drifted
    assert "cannot be updated" in caplog.text


class FailingUpdateProfileStore(SpyProfileStore):
    """In-memory profile store whose updates fail, as a remote store may when it is down."""

    def update(self, profile: Profile) -> None:
        """Refuse every update."""
        raise StorageError("The store cannot be written.")


def test_voiceprint_that_cannot_be_saved_keeps_the_decision(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """A store that cannot save the update leaves the voiceprint, logs it and keeps the result."""
    drifted = _drift_voiceprint(world)
    profile = world.profiles.get_by_name_key(FakeNameKeyer().name_key(ENROLLED_PHONETIC))
    assert profile is not None
    failing = FailingUpdateProfileStore()
    failing.add(profile)
    world.profiles = failing
    world.service = _rebuild(world)
    session_id = _verify(world, ENROLLED_VOICE, GENUINE_ANSWER, DIGITS)
    with caplog.at_level(logging.ERROR):
        result = world.service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ACCEPT
    assert world.service.session(session_id).result == result
    assert _voiceprint(world) == drifted
    assert "cannot be updated" in caplog.text
    assert world.service.session(session_id).name_embedding is None


class Switch:
    """Demo mode as the admin sees it: a value the tests change while a service runs."""

    def __init__(self, *, on: bool) -> None:
        """Start with demo mode on or off."""
        self.on: bool = on

    def __call__(self) -> bool:
        """Return whether demo mode is on now."""
        return self.on


class SwitchingSpoofDetector(FakeSpoofDetector):
    """Fake spoof detector that changes demo mode while it scores, like an admin meanwhile."""

    def __init__(self, switch: Switch, *, on: bool) -> None:
        """Build the detector.

        Args:
            switch: The demo mode to change.
            on: Value given to it while a clip is scored.
        """
        super().__init__()
        self._switch: Switch = switch
        self._on: bool = on

    def score(self, clip: AudioClip) -> SpoofScore:
        """Change demo mode and delegate the score."""
        self._switch.on = self._on
        return super().score(clip)


def _analyses(world: World, session_id: str, answer: bytes) -> dict[str, ClipAnalysis | None]:
    """Give the same answer to every question and return the analysis of each, by question id."""
    analyses: dict[str, ClipAnalysis | None] = {}
    while world.service.next_question(session_id) is not None:
        question_id = world.service.session(session_id).pending
        assert question_id is not None
        analyses[question_id] = world.service.submit_answer(session_id, answer)
    return analyses


def test_no_step_returns_an_analysis_outside_demo_mode(world: World) -> None:
    """With demo mode off every step stays silent on what it heard and measured."""
    session_id = world.service.start("en")
    assert world.service.submit_name(session_id, ENROLLED_VOICE) is None
    analyses = _analyses(world, session_id, GENUINE_ANSWER)
    assert analyses
    assert set(analyses.values()) == {None}
    _say_digits(world, session_id, DIGITS)
    assert world.service.submit_digits(session_id, DIGITS).analysis is None


def test_name_analysis_gives_the_text_and_the_scores(world: World) -> None:
    """In demo mode the name step returns what it heard and its scores with their thresholds."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = world.service.start("en")
    analysis = world.service.submit_name(session_id, ENROLLED_VOICE)
    verification = world.settings.verification
    assert analysis is not None
    assert analysis == ClipAnalysis(
        heard="Mario Rossi.",
        voice=world.service.session(session_id).voice_score,
        t_low=verification.t_low,
        t_high=verification.t_high,
        t_voice=verification.t_voice,
        spoof=1.0 - world.service.session(session_id).bonafide_probs[0],
        spoof_threshold=1.0 - world.settings.antispoof.threshold,
        stress=world.service.session(session_id).stress_scores[0],
        stress_threshold=world.settings.prosody.stress_threshold,
    )
    assert analysis.voice == pytest.approx(1.0)


def test_analysis_of_an_unknown_name_has_no_voice_score(world: World) -> None:
    """Nothing is compared for a name that is not enrolled, so there is no voice score."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    analysis = world.service.submit_name(world.service.start("en"), UNKNOWN_VOICE)
    assert analysis is not None
    assert analysis.heard == "Luigi Bianchi"
    assert analysis.voice is None
    assert analysis.stress is not None


def test_right_answers_are_shown_with_their_voice_score(world: World) -> None:
    """A right answer carries its voice score; the same words given to a decoy do not match."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = _named_session(world, ENROLLED_VOICE)
    analyses = _analyses(world, session_id, GENUINE_ANSWER)
    session = world.service.session(session_id)
    checks = {check.question_id: check for check in session.answer_checks}
    assert 0 < len(checks) < len(analyses)
    for question_id, analysis in analyses.items():
        assert analysis is not None
        assert analysis.heard == "Rex."
        assert analysis.t_low is None
        assert analysis.t_high is None
        assert analysis.digits_ok is None
        assert analysis.answer_ok is (question_id in checks)
        expected = checks[question_id].voice_score if question_id in checks else None
        assert analysis.voice == expected


def test_wrong_answers_do_not_tell_the_decoys_apart(world: World) -> None:
    """A wrong answer to a real question has the very same analysis as an answer to a decoy."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = _named_session(world, ENROLLED_VOICE)
    analyses = list(_analyses(world, session_id, GENUINE_WRONG_ANSWER).values())
    checks = world.service.session(session_id).answer_checks
    assert 0 < len(checks) < len(analyses)
    assert all(check.voice_score is not None for check in checks)
    assert analyses[0] is not None
    assert analyses[0].answer_ok is False
    assert analyses[0].voice is None
    assert all(analysis == analyses[0] for analysis in analyses)


def test_late_right_answer_is_shown_as_wrong(world: World) -> None:
    """The analysis follows the time limit, as the decision does."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = _named_session(world, ENROLLED_VOICE)
    while world.service.next_question(session_id) is not None:
        world.clock.now += timedelta(seconds=world.settings.questions.answer_timeout_s + 1)
        analysis = world.service.submit_answer(session_id, GENUINE_ANSWER)
        assert analysis is not None
        assert analysis.answer_ok is False
        assert analysis.voice is None


@pytest.mark.parametrize("right", [True, False], ids=["right", "wrong"])
def test_digits_analysis_gives_the_text_heard_not_the_expected_one(
    world: World, *, right: bool
) -> None:
    """The digits step returns the digits it heard and the check, never the challenge."""
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = _named_session(world, ENROLLED_VOICE)
    _answer_all(world, session_id, GENUINE_ANSWER)
    spoken = " ".join(world.service.challenge(session_id)) if right else "one"
    expected = _say_digits(world, session_id, DIGITS, spoken)
    analysis = world.service.submit_digits(session_id, DIGITS).analysis
    assert analysis is not None
    assert analysis.heard == spoken
    assert analysis.digits_ok is right
    assert analysis.answer_ok is None
    assert analysis.voice == pytest.approx(1.0)
    if not right:
        assert expected not in str(vars(analysis))


def test_text_heard_is_neither_stored_nor_logged(
    world: World, caplog: pytest.LogCaptureFixture
) -> None:
    """The text is only in the reply: not in the session, in the log or in a `repr`."""
    caplog.set_level(logging.DEBUG)
    world.service = _rebuild(world, demo_mode=Switch(on=True))
    session_id = world.service.start("en")
    named = world.service.submit_name(session_id, ENROLLED_VOICE)
    _analyses(world, session_id, GENUINE_ANSWER)
    _say_digits(world, session_id, DIGITS, "one two")
    result = world.service.submit_digits(session_id, DIGITS)
    session = world.service.session(session_id)
    assert result.analysis is not None
    assert session.result is not None
    assert session.result.analysis is None
    kept = str(vars(session))
    for text in ("Mario", "Rex", "one two"):
        assert text not in kept
        assert text not in caplog.text
        assert text not in f"{named!r} {named} {result!r} {result}"


@pytest.mark.parametrize("answer", [GENUINE_ANSWER, GENUINE_WRONG_ANSWER], ids=["right", "wrong"])
def test_demo_mode_changes_neither_the_session_nor_the_decision(
    world: World, answer: bytes
) -> None:
    """The same session with demo mode on and off: same questions, limits, work and outcome."""
    runs: list[tuple[object, ...]] = []
    for on in (False, True):
        encoder = SpyEncoder()
        world.service = _rebuild(world, encoder=encoder, demo_mode=Switch(on=on))
        session_id = _named_session(world, ENROLLED_VOICE)
        session = world.service.session(session_id)
        world.service.next_question(session_id)
        deadline = session.answer_deadline
        _answer_all(world, session_id, answer)
        _say_digits(world, session_id, DIGITS)
        result = world.service.submit_digits(session_id, DIGITS)
        assert session.challenge is not None
        assert (result.analysis is not None) is on
        runs.append(
            (
                result.outcome,
                session.asked,
                deadline,
                session.expires_at,
                session.challenge.issued_at,
                session.answer_checks,
                session.stress_scores,
                session.bonafide_probs,
                encoder.embedded,
            )
        )
    assert runs[0] == runs[1]


def test_each_reply_follows_demo_mode_as_it_is_then(world: World) -> None:
    """Demo mode changed during a session applies from the next reply, with no past clips."""
    switch = Switch(on=False)
    world.service = _rebuild(world, demo_mode=switch)
    session_id = world.service.start("en")
    assert world.service.submit_name(session_id, ENROLLED_VOICE) is None
    switch.on = True
    world.service.next_question(session_id)
    shown = world.service.submit_answer(session_id, GENUINE_ANSWER)
    assert shown is not None
    assert shown.heard == "Rex."
    switch.on = False
    assert set(_analyses(world, session_id, GENUINE_ANSWER).values()) == {None}
    _say_digits(world, session_id, DIGITS)
    result = world.service.submit_digits(session_id, DIGITS)
    assert result.outcome is Outcome.ACCEPT
    assert result.analysis is None
    assert result.details is None


def test_demo_mode_turned_off_during_a_clip_shows_nothing(world: World) -> None:
    """A clip still being processed when demo mode goes off gets the plain reply."""
    switch = Switch(on=True)
    world.service = _rebuild(
        world, spoof=SwitchingSpoofDetector(switch, on=False), demo_mode=switch
    )
    session_id = world.service.start("en")
    assert world.service.submit_name(session_id, ENROLLED_VOICE) is None
    while world.service.next_question(session_id) is not None:
        switch.on = True
        assert world.service.submit_answer(session_id, GENUINE_ANSWER) is None
    _say_digits(world, session_id, DIGITS)
    switch.on = True
    result = world.service.submit_digits(session_id, DIGITS)
    assert result.analysis is None
    assert result.details is None
