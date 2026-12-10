"""Tests for the identity step of the verification use case, with the fake adapters only."""

import logging
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta

import pytest

from sesame.adapters.asr.fake import FakeTranscriber
from sesame.adapters.audio.fake import FakeAudioDecoder, FakeVoiceActivityDetector
from sesame.adapters.crypto.fake import FakeEmbeddingCipher, FakeNameKeyer
from sesame.adapters.prosody.fake import FakeStressDetector
from sesame.adapters.speaker.fake import FakeSpeakerEncoder
from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.config import Settings, load_settings
from sesame.domain.decoys import questions_for_unknown
from sesame.domain.models import (
    PROSODY_BASELINE_MODEL,
    AudioClip,
    Embedding,
    Profile,
    StoredAnswer,
    StressScore,
)
from sesame.ports.prosody import StressDetectorError
from sesame.services.verification import (
    ClipTooShortError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidPoolError,
    NameAlreadySubmittedError,
    NameLockedError,
    NameNotRecognizedError,
    SessionExpiredError,
    SessionNotFoundError,
    SessionRepository,
    SilentClipError,
    VerificationService,
)
from tests.audio_fixtures import concat, noise, silence, to_wav_bytes, tone

POOL_IDS = tuple(f"q{index:02d}" for index in range(1, 51))
ENROLLED_NAME = "mario rossi"
UNKNOWN_NAME = "luigi bianchi"
START = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
# A tone and a noise have different spectra, so the fake encoder treats them as two speakers.
ENROLLED_VOICE = to_wav_bytes(tone(220.0, 1.0))
OTHER_VOICE = to_wav_bytes(noise(1.0, seed=7))
UNKNOWN_VOICE = to_wav_bytes(tone(330.0, 1.0))
# The same voice saying something the recognizer cannot write down.
MUMBLE = to_wav_bytes(tone(220.0, 1.2))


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
    """

    service: VerificationService
    clock: Clock
    profiles: SpyProfileStore
    attempts: MemoryAttemptStore
    transcriber: FakeTranscriber
    settings: Settings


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


def _profile(settings: Settings, speech: AudioClip) -> Profile:
    """Build the profile of the enrolled user from one clip of their voice.

    Args:
        settings: The default settings.
        speech: Trimmed clip of the user's voice.

    Returns:
        A profile with ten assigned questions, a duress answer to the third one, the voiceprint
        of `speech` and the features of `speech` as calm baseline.
    """
    cipher = FakeEmbeddingCipher()
    features = FakeStressDetector().features(speech)
    baseline = Embedding(
        values=tuple(features[name] for name in sorted(features)), model=PROSODY_BASELINE_MODEL
    )
    assigned = POOL_IDS[: settings.questions.assigned_per_user]
    answers = [
        StoredAnswer(
            question_id=question_id,
            answer_hash=b"hash",
            salt=b"salt",
            embedding_ciphertext=None,
            is_duress=False,
        )
        for question_id in assigned
    ]
    answers.insert(3, replace(answers[2], is_duress=True))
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
    service = VerificationService(
        encoder=FakeSpeakerEncoder(),
        transcriber=transcriber,
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(settings.audio.vad_margin_s),
        stress=FakeStressDetector(),
        profiles=profiles,
        attempts=attempts,
        cipher=FakeEmbeddingCipher(),
        name_keyer=FakeNameKeyer(),
        settings=settings,
        pool_ids=POOL_IDS,
        clock=clock,
    )
    return World(service, clock, profiles, attempts, transcriber, settings)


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
    pool_ids: tuple[str, ...] = POOL_IDS,
    sessions: SessionRepository | None = None,
    encoder: FakeSpeakerEncoder | None = None,
    stress: FakeStressDetector | None = None,
) -> VerificationService:
    """Build a service like the one of `world`, with some of its parts replaced.

    Args:
        world: The fixture whose fakes are reused.
        pool_ids: The question pool of the new service.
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
        name_keyer=FakeNameKeyer(),
        settings=world.settings,
        pool_ids=pool_ids,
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
        _rebuild(world, pool_ids=(*POOL_IDS, POOL_IDS[0]))


def test_pool_smaller_than_the_assigned_set_is_refused(world: World) -> None:
    """An unknown name needs as many stand-in questions as are assigned to each user."""
    with pytest.raises(InvalidPoolError):
        _rebuild(world, pool_ids=POOL_IDS[: world.settings.questions.assigned_per_user - 1])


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
