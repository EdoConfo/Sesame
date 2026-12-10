"""Verification use case: check a claimed identity from the spoken name onwards.

A verification runs in steps, each of them a separate request:

1. `start` opens a session in the user's language;
2. `submit_name` receives the spoken name and surname, finds the claimed profile and scores the
   voice against its name voiceprint;
3. the personal questions and the digit challenge follow, and the decision is taken only at the
   end.

No step reveals anything about the claim before the end. A name that is not enrolled follows
the same path as an enrolled one: the clip is checked, embedded and measured in the same way, the
lockout is checked on its name key in the same way, and the session goes on as a dummy session
whose stand-in questions come from `decoys.questions_for_unknown`, so that the responses never
tell the two apart (README, Threat model, User enumeration).

Sessions are kept in memory by `SessionRepository` and expire after
`verification.session_ttl_s`, measured on the server. The service never keeps the uploaded audio
or the recognized name: each clip is reduced to its voice score and stress score as soon as it
arrives, and the name only to its keyed hash.
"""

import logging
import math
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sesame.config import Settings
from sesame.domain import decoys, lockout
from sesame.domain.models import LANGUAGES, AudioClip, Embedding, Language, Profile
from sesame.domain.name_match import normalize_name
from sesame.ports.asr import Transcriber
from sesame.ports.audio import AudioDecodeError, AudioDecoder, VoiceActivityDetector
from sesame.ports.crypto import DecryptionError, EmbeddingCipher, NameKeyer
from sesame.ports.prosody import StressDetector, StressDetectorError
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from sesame.ports.storage import AttemptStore, ProfileStore

logger = logging.getLogger(__name__)


class VerificationError(Exception):
    """Raised when a verification step cannot be carried out."""


class InvalidLanguageError(VerificationError):
    """Raised when the requested language is not supported."""


class InvalidPoolError(VerificationError):
    """Raised when the question pool repeats an id or is smaller than the assigned set."""


class SessionNotFoundError(VerificationError):
    """Raised when no session has the requested identifier."""


class SessionExpiredError(VerificationError):
    """Raised when a session is used after its time limit; the session is removed."""


class NameAlreadySubmittedError(VerificationError):
    """Raised when the name is submitted a second time in the same session."""


class InvalidClipError(VerificationError):
    """Raised when an uploaded clip cannot be used: unreadable, too long or not scorable."""


class SilentClipError(InvalidClipError):
    """Raised when an uploaded clip contains no speech."""


class ClipTooShortError(InvalidClipError):
    """Raised when an uploaded clip contains less speech than the configured minimum."""


class NameNotRecognizedError(VerificationError):
    """Raised when no name is recognized in the clip; the name can be submitted again."""


class NameLockedError(VerificationError):
    """Raised when the claimed name is locked after repeated failures.

    Enrolled and unknown names are locked alike, so the lock reveals nothing about enrollment.

    Attributes:
        locked_until: Timezone-aware end of the lock.
    """

    def __init__(self, locked_until: datetime) -> None:
        """Build the error.

        Args:
            locked_until: Timezone-aware end of the lock.
        """
        super().__init__(f"The name is locked until {locked_until.isoformat()}.")
        self.locked_until: datetime = locked_until


def utc_now() -> datetime:
    """Return the current time on the server, with the UTC time zone.

    Returns:
        The current timezone-aware time.
    """
    return datetime.now(UTC)


@dataclass
class VerificationSession:
    """State of one verification in progress, with no audio and no name in clear.

    Attributes:
        id: Identifier of the session, passed to every later step.
        language: Language chosen at the start, used to transcribe every clip.
        expires_at: Timezone-aware time after which the session can no longer be used.
        name_key: Keyed hash of the normalized claimed name, or None before the name step.
        profile: The claimed profile, or None before the name step and for a name that is not
            enrolled (a dummy session).
        question_ids: The user's assigned questions, or the stand-in set derived from the name
            key for a dummy session; empty before the name step.
        voice_score: Score of the name clip against the name voiceprint, on the scale of the
            speaker encoder; None before the name step, for a dummy session, and when the
            stored voiceprint could not be used.
        baseline: Calm prosodic features of the claimed user, rebuilt from the stored
            baseline; None when there is no usable baseline.
        stress_scores: Stress score of every clip received so far, each in [0, 1].
    """

    id: str
    language: Language
    expires_at: datetime
    name_key: bytes | None = field(default=None, repr=False)
    profile: Profile | None = field(default=None, repr=False)
    question_ids: tuple[str, ...] = field(default=(), repr=False)
    voice_score: float | None = field(default=None, repr=False)
    baseline: Mapping[str, float] | None = field(default=None, repr=False)
    stress_scores: list[float] = field(default_factory=list[float], repr=False)

    @property
    def name_submitted(self) -> bool:
        """Whether the name step is done."""
        return self.name_key is not None


class SessionRepository:
    """Keeps the verification sessions in memory and enforces their time limit.

    Expired sessions are removed when they are next looked up and whenever a session is added,
    so that abandoned sessions do not pile up.
    """

    def __init__(self) -> None:
        """Build an empty repository."""
        self._sessions: dict[str, VerificationSession] = {}
        # Requests may arrive on different worker threads.
        self._lock: threading.Lock = threading.Lock()

    def add(self, session: VerificationSession, now: datetime) -> None:
        """Store a new session and drop the expired ones.

        Args:
            session: The session to store, with an identifier not used before.
            now: Current time on the server, timezone-aware.
        """
        with self._lock:
            expired = [key for key, kept in self._sessions.items() if kept.expires_at <= now]
            for key in expired:
                del self._sessions[key]
            self._sessions[session.id] = session

    def get(self, session_id: str, now: datetime) -> VerificationSession:
        """Return a session that has not expired.

        Args:
            session_id: Identifier of the session.
            now: Current time on the server, timezone-aware.

        Returns:
            The session; changes made to it are kept.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired; it is removed.
        """
        with self._lock:
            session = self._sessions.get(session_id)
            if session is None:
                raise SessionNotFoundError(f"No verification session with id {session_id}.")
            if session.expires_at <= now:
                del self._sessions[session_id]
                raise SessionExpiredError(f"Verification session {session_id} has expired.")
            return session

    def remove(self, session_id: str) -> None:
        """Remove a session, if it is still stored.

        Args:
            session_id: Identifier of the session.
        """
        with self._lock:
            self._sessions.pop(session_id, None)

    def __len__(self) -> int:
        """Return the number of sessions stored, expired ones included until removed."""
        with self._lock:
            return len(self._sessions)


@dataclass(frozen=True)
class _Clip:
    """An uploaded clip after pre-processing, with its voice embedding and prosody.

    Attributes:
        speech: The decoded clip with silence removed.
        embedding: Voice embedding of `speech`.
        features: Prosodic features of `speech`.
    """

    speech: AudioClip = field(repr=False)
    embedding: Embedding = field(repr=False)
    features: Mapping[str, float] = field(repr=False)


class VerificationService:
    """Runs verifications step by step, keeping the sessions in a `SessionRepository`."""

    def __init__(
        self,
        encoder: SpeakerEncoder,
        transcriber: Transcriber,
        decoder: AudioDecoder,
        vad: VoiceActivityDetector,
        stress: StressDetector,
        profiles: ProfileStore,
        attempts: AttemptStore,
        cipher: EmbeddingCipher,
        name_keyer: NameKeyer,
        settings: Settings,
        pool_ids: Sequence[str],
        sessions: SessionRepository | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        """Create the service on top of the ports and the settings.

        Args:
            encoder: Speaker encoder that embeds and scores the name clip.
            transcriber: Recognizer that writes down the spoken name.
            decoder: Decoder of the uploaded audio files.
            vad: Voice activity detector that removes the silence from every clip.
            stress: Prosodic stress detector applied to every clip.
            profiles: Store of the enrolled profiles.
            attempts: Store of the attempts and of the lockout state of each name.
            cipher: Cipher of the voiceprints and of the prosodic baseline.
            name_keyer: Keyed hash of the normalized name, used for lookup and lockout.
            settings: Loaded settings: audio limits, session time limit, lockout, questions.
            pool_ids: Identifiers of the questions in the pool, without repetitions, from
                which the stand-in questions of an unknown name are derived.
            sessions: Repository of the sessions; a new empty one if omitted.
            clock: Source of the current timezone-aware time on the server.

        Raises:
            InvalidPoolError: If the pool repeats an id or holds fewer questions than are
                assigned to each user.
        """
        if len(set(pool_ids)) != len(pool_ids):
            raise InvalidPoolError("The question pool repeats an id.")
        if len(pool_ids) < settings.questions.assigned_per_user:
            raise InvalidPoolError(
                f"The question pool holds {len(pool_ids)} questions, fewer than the "
                f"{settings.questions.assigned_per_user} assigned to each user."
            )
        self._encoder: SpeakerEncoder = encoder
        self._transcriber: Transcriber = transcriber
        self._decoder: AudioDecoder = decoder
        self._vad: VoiceActivityDetector = vad
        self._stress: StressDetector = stress
        self._profiles: ProfileStore = profiles
        self._attempts: AttemptStore = attempts
        self._cipher: EmbeddingCipher = cipher
        self._name_keyer: NameKeyer = name_keyer
        self._settings: Settings = settings
        self._pool_ids: tuple[str, ...] = tuple(pool_ids)
        self._sessions: SessionRepository = SessionRepository() if sessions is None else sessions
        self._clock: Callable[[], datetime] = clock
        # Requests may arrive on different worker threads: a session must not be updated by two
        # of them at once.
        self._lock: threading.Lock = threading.Lock()

    def start(self, language: str) -> str:
        """Open a verification session.

        Args:
            language: Language the user will speak, `"en"` or `"it"`.

        Returns:
            The identifier of the new session.

        Raises:
            InvalidLanguageError: If the language is not supported.
        """
        chosen = _language(language)
        now = self._clock()
        session = VerificationSession(
            id=str(uuid.uuid4()),
            language=chosen,
            expires_at=now + timedelta(seconds=self._settings.verification.session_ttl_s),
        )
        self._sessions.add(session, now)
        logger.info("Verification session %s started.", session.id)
        return session.id

    def submit_name(self, session_id: str, clip: bytes) -> None:
        """Receive the spoken name and surname, find the claim and score the voice.

        The lockout is checked on the name key as soon as it is known, before the clip is
        embedded or measured and before the profile is read. The clip is embedded and measured
        before the claim is looked up, so a clip that cannot be used fails in the same way
        whatever name it holds. An unknown name goes on as a dummy session with stand-in
        questions. Nothing is returned: the outcome is revealed only at the end.

        Args:
            session_id: Identifier returned by `start`.
            clip: The uploaded audio file, in any format the decoder reads.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            NameAlreadySubmittedError: If the name of this session was already submitted.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
            NameNotRecognizedError: If no name is recognized in the clip.
            NameLockedError: If the claimed name is locked.
            StorageError: If the lockout state or the profiles cannot be read.
        """
        session = self._open_session(session_id)
        speech = self._speech(clip)
        name = normalize_name(self._transcriber.transcribe(speech, session.language).text)
        if not name:
            raise NameNotRecognizedError("No name was recognized in the clip.")
        name_key = self._name_keyer.name_key(name)
        self._check_lock(name_key)
        prepared = self._analyse(speech)
        profile = self._profiles.get_by_name_key(name_key)
        if profile is None:
            question_ids = decoys.questions_for_unknown(
                name_key, self._pool_ids, self._settings.questions.assigned_per_user
            )
            voice_score: float | None = None
            baseline: Mapping[str, float] | None = None
        else:
            question_ids = _assigned_questions(profile)
            voice_score = self._voice_score(profile, prepared.embedding)
            baseline = self._baseline(profile, prepared.features)
        stress_score, baseline = self._stress_score(prepared.speech, profile, baseline)
        with self._lock:
            # Checked again under the lock: two uploads for the same session may have been
            # processed at once, and only the first one counts.
            session = self._open_session(session_id)
            session.name_key = name_key
            session.profile = profile
            session.question_ids = tuple(question_ids)
            session.voice_score = voice_score
            session.baseline = baseline
            session.stress_scores.append(stress_score)
        logger.info("Verification session %s: name submitted.", session_id)

    def session(self, session_id: str) -> VerificationSession:
        """Return the state of a session, for the later steps of the verification.

        Args:
            session_id: Identifier returned by `start`.

        Returns:
            The session.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
        """
        return self._sessions.get(session_id, self._clock())

    def _open_session(self, session_id: str) -> VerificationSession:
        """Return a live session whose name has not been submitted yet.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            NameAlreadySubmittedError: If the name of the session was already submitted.
        """
        session = self._sessions.get(session_id, self._clock())
        if session.name_submitted:
            raise NameAlreadySubmittedError("The name of this session was already submitted.")
        return session

    def _check_lock(self, name_key: bytes) -> None:
        """Refuse a claimed name that is locked, enrolled or not.

        Raises:
            NameLockedError: If the name is locked.
            StorageError: If the lockout state cannot be read.
        """
        locked_until = self._attempts.locked_until(name_key)
        if locked_until is not None and lockout.is_locked(locked_until, self._clock()):
            raise NameLockedError(locked_until)

    def _speech(self, data: bytes) -> AudioClip:
        """Decode an upload, check its length and remove its silence.

        Args:
            data: The uploaded audio file.

        Returns:
            The decoded clip with silence removed; the upload itself is not kept.

        Raises:
            InvalidClipError: If the file is unreadable or too long.
            SilentClipError: If the clip contains no speech.
            ClipTooShortError: If the clip contains less speech than the configured minimum.
        """
        audio = self._settings.audio
        try:
            decoded = self._decoder.decode(data, audio.sample_rate_hz)
        except AudioDecodeError as error:
            raise InvalidClipError("The uploaded audio cannot be decoded.") from error
        if decoded.duration_s > audio.max_clip_s:
            raise InvalidClipError(f"Clips must be at most {audio.max_clip_s} s long.")
        segments = self._vad.speech_segments(decoded)
        if not segments:
            raise SilentClipError("No speech was found in the clip.")
        # Measured on the segments rather than the trimmed clip, whose silence margins would
        # let a clip with too little speech pass.
        if math.fsum(end - start for start, end in segments) < audio.min_speech_s:
            raise ClipTooShortError(f"Clips need at least {audio.min_speech_s} s of speech.")
        return self._vad.trim(decoded)

    def _analyse(self, speech: AudioClip) -> _Clip:
        """Compute the voice embedding and the prosodic features of a trimmed clip.

        Called before the claim is looked up, for enrolled and unknown names alike, so that a
        clip the models reject fails the same way whatever name it holds.

        Args:
            speech: The decoded clip with silence removed.

        Returns:
            The clip with its voice embedding and its prosodic features.

        Raises:
            InvalidClipError: If the clip cannot be embedded or measured.
        """
        try:
            embedding = self._encoder.embed(speech)
        except SpeakerEncoderError as error:
            raise InvalidClipError("No voice embedding can be computed from the clip.") from error
        try:
            features = self._stress.features(speech)
        except StressDetectorError as error:
            raise InvalidClipError("The prosody of the clip cannot be measured.") from error
        return _Clip(speech=speech, embedding=embedding, features=features)

    def _voice_score(self, profile: Profile, probe: Embedding) -> float | None:
        """Score the name clip against the stored name voiceprint.

        A voiceprint that cannot be decrypted or was made by another model is a fault of the
        server, not of the speaker: it is logged and the session goes on without a voice score,
        rather than failing in a way that only enrolled names could.

        Args:
            profile: The claimed profile.
            probe: Voice embedding of the name clip.

        Returns:
            The score on the scale of the speaker encoder, or None if the voiceprint cannot be
            used.
        """
        try:
            enrolled = self._cipher.decrypt(profile.name_embedding_ciphertext)
            return self._encoder.score(enrolled, probe)
        except (DecryptionError, SpeakerEncoderError):
            logger.error("Profile %s: the name voiceprint cannot be used.", profile.id)
            return None

    def _baseline(
        self, profile: Profile, features: Mapping[str, float]
    ) -> Mapping[str, float] | None:
        """Rebuild the calm prosodic baseline of the claimed user as a feature mapping.

        The stored baseline is an `Embedding` whose values follow the sorted feature names, so
        the names are taken, sorted, from the features of the clip just measured.

        Args:
            profile: The claimed profile.
            features: Prosodic features of the name clip.

        Returns:
            The baseline by feature name, or None if it cannot be decrypted or does not hold
            one value per feature.
        """
        try:
            stored = self._cipher.decrypt(profile.prosody_baseline_ciphertext)
        except DecryptionError:
            logger.error("Profile %s: the prosodic baseline cannot be decrypted.", profile.id)
            return None
        names = sorted(features)
        if stored.dim != len(names):
            logger.error("Profile %s: the prosodic baseline does not match.", profile.id)
            return None
        return dict(zip(names, stored.values, strict=True))

    def _stress_score(
        self, speech: AudioClip, profile: Profile | None, baseline: Mapping[str, float] | None
    ) -> tuple[float, Mapping[str, float] | None]:
        """Score the stress of a clip against the baseline, or alone without one.

        A baseline the detector refuses is a fault of the stored profile, not of the clip: it is
        logged and dropped, and the clip is scored alone as for an unknown name, rather than
        failing in a way that only enrolled names could.

        Args:
            speech: The trimmed clip.
            profile: The claimed profile, named in the log if its baseline is refused, or None
                for a name that is not enrolled.
            baseline: Calm prosodic features of the claimed user, or None.

        Returns:
            The stress score, in [0, 1], and the baseline it was scored against, None if the
            clip was scored alone.

        Raises:
            InvalidClipError: If the prosody of the clip cannot be measured.
        """
        if profile is not None and baseline is not None:
            try:
                return self._stress.score(speech, baseline).value, baseline
            except StressDetectorError:
                logger.error(
                    "Profile %s: the prosodic baseline was refused by the stress detector.",
                    profile.id,
                )
        try:
            return self._stress.score(speech, None).value, None
        except StressDetectorError as error:
            raise InvalidClipError("The prosody of the clip cannot be measured.") from error


def _language(language: str) -> Language:
    """Return a supported language code.

    Raises:
        InvalidLanguageError: If the code is not one of `LANGUAGES`.
    """
    # The language comes from a request, so the Literal type is not enforced on it.
    for option in LANGUAGES:
        if option == language:
            return option
    raise InvalidLanguageError(f"Language must be one of {LANGUAGES}, got {language!r}.")


def _assigned_questions(profile: Profile) -> list[str]:
    """List the questions assigned to a user, each once, in the order they are stored.

    Args:
        profile: The enrolled profile.

    Returns:
        The question ids of its answers, the duress answer adding no question of its own.
    """
    return list(dict.fromkeys(answer.question_id for answer in profile.answers))
