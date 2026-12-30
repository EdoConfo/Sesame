"""Verification use case: check a claimed identity from the spoken name onwards.

A verification runs in steps, each of them a separate request:

1. `start` opens a session in the user's language;
2. `submit_name` receives the spoken name and surname, finds the claimed profile and scores the
   voice against its name voiceprint;
3. `next_question` and `submit_answer` ask the personal questions one at a time: as many of the
   user's questions as the step-up policy asks for, each paired with a decoy, every answer
   checked against its stored hash, and its voice and its stress scored;
4. `challenge` issues the one-time digit sequence once every question is answered, and
   `submit_digits` checks the spoken digits and takes the single final decision: the scores of
   the session are fused, the lockout of the name key is checked again and updated, and the
   attempt is recorded. A matching voice with every answer wrong signals coercion and raises the
   silent alarm. After an acceptance with a very high voice score on the name, the stored name
   voiceprint is moved slightly towards the name clip, to follow slow changes in the voice;
5. in demo mode only, `label` attaches to the recorded attempt who was really speaking, so that
   error rates can be measured on live accesses (README, Evaluation).

Every clip is checked for spoofing as soon as it arrives, so the decision covers all of them. No
step reveals anything about the claim before the end, except in demo mode, where each step returns
the `ClipAnalysis` of its clip. A name that is not enrolled follows
the same path as an enrolled one: the clip is checked, embedded and measured in the same way, the
lockout is checked on its name key in the same way, and the session goes on as a dummy session
whose stand-in questions come from `decoys.questions_for_unknown`, so that the responses never
tell the two apart (README, Threat model, User enumeration).

Sessions are kept in memory by `SessionRepository` and expire after
`verification.session_ttl_s`, measured on the server. The service never keeps the uploaded audio,
the recognized name or the answers: each clip is reduced to its voice score and stress score as
soon as it arrives, the name only to its keyed hash, and each answer to whether it matched.
"""

import logging
import math
import random
import threading
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta

from sesame.config import Settings
from sesame.domain import challenge as digit_challenge
from sesame.domain import decision, decoys, lockout, scores, stepup
from sesame.domain.challenge import Challenge
from sesame.domain.models import (
    LANGUAGES,
    AudioClip,
    Embedding,
    Language,
    Outcome,
    Profile,
    Question,
    StoredAnswer,
    TrueLabel,
)
from sesame.domain.name_match import normalize_name
from sesame.domain.normalization import normalize_answer, normalize_digits, phonetic_name
from sesame.domain.template import TemplateError, updated_template
from sesame.ports.antispoof import SpoofDetector, SpoofDetectorError
from sesame.ports.asr import Transcriber
from sesame.ports.audio import AudioDecodeError, AudioDecoder, VoiceActivityDetector
from sesame.ports.crypto import AnswerHasher, DecryptionError, EmbeddingCipher, NameKeyer
from sesame.ports.prosody import StressDetector, StressDetectorError
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from sesame.ports.storage import AttemptStore, ProfileStore, StorageError
from sesame.services.analysis import ClipAnalysis

logger = logging.getLogger(__name__)


class VerificationError(Exception):
    """Raised when a verification step cannot be carried out."""


class InvalidLanguageError(VerificationError):
    """Raised when the requested language is not supported."""


class InvalidPoolError(VerificationError):
    """Raised when the question pool repeats an id or cannot hold an assigned and a decoy set."""


class SessionNotFoundError(VerificationError):
    """Raised when no session has the requested identifier."""


class LabelingDisabledError(SessionNotFoundError):
    """Raised when an attempt is labelled while demo mode is off.

    It is a kind of missing session, so outside demo mode the label step answers like an unknown
    session and reveals nothing about the attempt.
    """


class InvalidLabelError(VerificationError):
    """Raised when the label of an attempt is not a value of `TrueLabel`."""


class DecisionNotTakenError(VerificationError):
    """Raised when an attempt is labelled before the final decision of its session."""


class SessionExpiredError(VerificationError):
    """Raised when a session is used after its time limit; the session is removed."""


class NameAlreadySubmittedError(VerificationError):
    """Raised when the name is submitted a second time in the same session."""


class NameNotSubmittedError(VerificationError):
    """Raised when a question is requested before the name of the session was submitted."""


class NoQuestionPendingError(VerificationError):
    """Raised when an answer is submitted while no question is waiting for one."""


class QuestionsNotDoneError(VerificationError):
    """Raised when the digit challenge is requested before every question was answered."""


class NoChallengePendingError(VerificationError):
    """Raised when digits are submitted while no challenge is waiting for them."""


class DigitsAlreadySubmittedError(VerificationError):
    """Raised when the challenge of a session is requested or answered after it was used."""


class InvalidClipError(VerificationError):
    """Raised when an uploaded clip cannot be used: unreadable, too long or not scorable."""


class SilentClipError(InvalidClipError):
    """Raised when an uploaded clip contains no speech."""


class ClipTooShortError(InvalidClipError):
    """Raised when an uploaded clip contains less speech than the configured minimum."""


class NameNotRecognizedError(VerificationError):
    """Raised when no name is recognized in the clip; the name can be submitted again."""


class AnswerNotRecognizedError(VerificationError):
    """Raised when no words are recognized in an answer; it can be given again in time."""


class DigitsNotRecognizedError(VerificationError):
    """Raised when no digits are recognized in the clip; they can be repeated again in time."""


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


@dataclass(frozen=True)
class AnswerCheck:
    """Outcome of one answer to a real question, with no answer and no audio.

    Answers to decoys are not recorded: they are processed like the others but never scored.

    Attributes:
        question_id: The question answered.
        correct: Whether the answer matched the stored one within the time limit; always False
            in a dummy session.
        voice_score: Score of the answer clip against the enrolled embedding of that answer, or
            the name voiceprint when it has none, on the scale of the speaker encoder; None in a
            dummy session and when no stored embedding could be used.
    """

    question_id: str
    correct: bool
    voice_score: float | None = field(repr=False)


@dataclass(frozen=True)
class Details:
    """Scores, thresholds and checks behind a decision, shown only in demo mode.

    Attributes:
        voice: Identity score of the voice over the session, normalized, in [0, 1]; 0 when no
            clip could be scored against a voiceprint.
        answers_ok: Real questions answered correctly and in time.
        answers_asked: Real questions asked.
        duress: Whether coercion was signalled: every answer wrong with a matching voice.
        digits_ok: Whether the digits matched the challenge within its time limit.
        spoof: Highest spoof probability over the clips of the session, in [0, 1].
        stress: Mean stress score over the clips of the session, in [0, 1].
        fused: Fused identity score, in [0, 1].
        t_final: Fused identity score needed to accept, in [0, 1].
        t_voice: Voice score needed to accept, checked on its own before the fusion, in [0, 1].
        spoof_threshold: Spoof probability above which the session is rejected, in [0, 1].
        stress_threshold: Stress score above which the silent alarm is raised, in [0, 1].
    """

    voice: float
    answers_ok: int
    answers_asked: int
    duress: bool
    digits_ok: bool
    spoof: float
    stress: float
    fused: float
    t_final: float
    t_voice: float
    spoof_threshold: float
    stress_threshold: float


@dataclass(frozen=True)
class Result:
    """Final result of a verification.

    `Outcome.ALARM` must be shown to the user exactly as `Outcome.ACCEPT`: only the outcome
    value tells them apart, so that the alarm stays silent.

    Attributes:
        outcome: The final decision.
        details: The scores, thresholds and checks behind it when demo mode is on, None
            otherwise.
        analysis: The analysis of the digits clip when demo mode is on, None otherwise; never
            kept in the session, since it holds the text heard.
    """

    outcome: Outcome
    details: Details | None = field(repr=False)
    analysis: ClipAnalysis | None = field(default=None, repr=False)


@dataclass
class VerificationSession:
    """State of one verification in progress, with no audio and no name in clear.

    Attributes:
        id: Identifier of the session, passed to every later step.
        language: Language chosen at the start, used to transcribe every clip.
        expires_at: Timezone-aware time after which the session can no longer be used.
        name_key: Keyed hash of the phonetic form of the normalized claimed name, or None
            before the name step.
        profile: The claimed profile, or None before the name step and for a name that is not
            enrolled (a dummy session).
        question_ids: The user's assigned questions, or the stand-in set derived from the name
            key for a dummy session; empty before the name step.
        voice_score: Score of the name clip against the name voiceprint, on the scale of the
            speaker encoder; None before the name step, for a dummy session, and when the
            stored voiceprint could not be used.
        name_embedding: Voice embedding of the name clip, kept in memory only to update the
            name voiceprint after the decision; None before the name step, for a dummy session
            and once the decision is taken.
        baseline: Calm prosodic features of the claimed user, rebuilt from the stored
            baseline; None when there is no usable baseline.
        stress_scores: Stress score of every clip received so far, each in [0, 1].
        asked: Every question of the session, real ones and decoys, in the order they are
            asked; empty before the name step.
        next_position: Position in `asked` of the next question to serve.
        pending: The question served and waiting for its answer, or None.
        answer_deadline: Timezone-aware time after which the answer to `pending` is late, or
            None when no question is waiting.
        answer_checks: Outcome of every answer to a real question, in the order received.
        bonafide_probs: Bona fide probability of every clip received so far, each in [0, 1].
        challenge: The digit challenge issued, or None before `challenge` is called.
        used_challenges: Ids of the challenges already answered, so that none is used twice.
        result: The final result without the analysis of the digits clip, or None before the
            decision.
        attempt_id: Identifier of the attempt recorded with the decision, or None before it
            and when the name was locked before a decision other than a silent alarm, which
            records no attempt; kept so that the attempt can be labelled afterwards in demo
            mode.
    """

    id: str
    language: Language
    expires_at: datetime
    name_key: bytes | None = field(default=None, repr=False)
    profile: Profile | None = field(default=None, repr=False)
    question_ids: tuple[str, ...] = field(default=(), repr=False)
    voice_score: float | None = field(default=None, repr=False)
    name_embedding: Embedding | None = field(default=None, repr=False)
    baseline: Mapping[str, float] | None = field(default=None, repr=False)
    stress_scores: list[float] = field(default_factory=list[float], repr=False)
    asked: tuple[str, ...] = field(default=(), repr=False)
    next_position: int = field(default=0, repr=False)
    pending: str | None = field(default=None, repr=False)
    answer_deadline: datetime | None = field(default=None, repr=False)
    answer_checks: list[AnswerCheck] = field(default_factory=list[AnswerCheck], repr=False)
    bonafide_probs: list[float] = field(default_factory=list[float], repr=False)
    challenge: Challenge | None = field(default=None, repr=False)
    used_challenges: set[str] = field(default_factory=set[str], repr=False)
    result: Result | None = field(default=None, repr=False)
    attempt_id: str | None = field(default=None, repr=False)

    @property
    def name_submitted(self) -> bool:
        """Whether the name step is done."""
        return self.name_key is not None

    @property
    def questions_done(self) -> bool:
        """Whether every question of the session has been served and answered."""
        return (
            self.name_submitted and self.pending is None and self.next_position >= len(self.asked)
        )

    @property
    def digits_submitted(self) -> bool:
        """Whether the digits of the challenge were checked, which uses the challenge up."""
        return self.challenge is not None and self.challenge.id in self.used_challenges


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
        bonafide_prob: Probability that `speech` is a live voice, in [0, 1].
    """

    speech: AudioClip = field(repr=False)
    embedding: Embedding = field(repr=False)
    features: Mapping[str, float] = field(repr=False)
    bonafide_prob: float = field(repr=False)


class VerificationService:
    """Runs verifications step by step, keeping the sessions in a `SessionRepository`."""

    def __init__(
        self,
        encoder: SpeakerEncoder,
        transcriber: Transcriber,
        decoder: AudioDecoder,
        vad: VoiceActivityDetector,
        stress: StressDetector,
        spoof: SpoofDetector,
        profiles: ProfileStore,
        attempts: AttemptStore,
        cipher: EmbeddingCipher,
        hasher: AnswerHasher,
        name_keyer: NameKeyer,
        settings: Settings,
        pool: Sequence[Question],
        rng: random.Random,
        sessions: SessionRepository | None = None,
        clock: Callable[[], datetime] = utc_now,
        demo_mode: Callable[[], bool] | None = None,
    ) -> None:
        """Create the service on top of the ports and the settings.

        Args:
            encoder: Speaker encoder that embeds and scores the name and answer clips.
            transcriber: Recognizer that writes down the spoken name and answers.
            decoder: Decoder of the uploaded audio files.
            vad: Voice activity detector that removes the silence from every clip.
            stress: Prosodic stress detector applied to every clip.
            spoof: Anti-spoofing detector applied to every clip.
            profiles: Store of the enrolled profiles.
            attempts: Store of the attempts and of the lockout state of each name; the attempt
                and the new lockout state are saved there at the end of every verification.
            cipher: Cipher of the voiceprints and of the prosodic baseline.
            hasher: Hasher that checks the normalized answers against the stored hashes.
            name_keyer: Keyed hash of the phonetic form of the normalized name, used for
                lookup and lockout.
            settings: Loaded settings: audio limits, session time limit, step-up thresholds,
                questions, digit challenge, fusion, anti-spoofing, stress, lockout and demo
                mode.
            pool: The questions of the pool, without repeated ids: their texts are shown to the
                user, and the decoys and the stand-in questions of an unknown name are drawn
                from them.
            rng: Source of randomness for the questions asked; `random.SystemRandom()` in the
                running system, a seeded `random.Random` in tests.
            sessions: Repository of the sessions; a new empty one if omitted.
            clock: Source of the current timezone-aware time on the server.
            demo_mode: Tells whether demo mode is on now, runtime changes included; the value in
                `settings` if omitted.

        Raises:
            InvalidPoolError: If the pool repeats an id or holds fewer than twice the questions
                assigned to each user, which are needed for the assigned set and its decoys.
        """
        pool_ids = [question.id for question in pool]
        if len(set(pool_ids)) != len(pool_ids):
            raise InvalidPoolError("The question pool repeats an id.")
        # Every assigned question is paired with a decoy of its own, so the pool must hold both
        # sets without overlap.
        needed = 2 * settings.questions.assigned_per_user
        if len(pool_ids) < needed:
            raise InvalidPoolError(
                f"The question pool holds {len(pool_ids)} questions, fewer than the {needed} "
                "needed for the assigned questions of a user and their decoys."
            )
        self._encoder: SpeakerEncoder = encoder
        self._transcriber: Transcriber = transcriber
        self._decoder: AudioDecoder = decoder
        self._vad: VoiceActivityDetector = vad
        self._stress: StressDetector = stress
        self._spoof: SpoofDetector = spoof
        self._profiles: ProfileStore = profiles
        self._attempts: AttemptStore = attempts
        self._cipher: EmbeddingCipher = cipher
        self._hasher: AnswerHasher = hasher
        self._name_keyer: NameKeyer = name_keyer
        self._settings: Settings = settings
        self._pool_ids: tuple[str, ...] = tuple(pool_ids)
        self._questions: dict[str, Question] = {question.id: question for question in pool}
        self._rng: random.Random = rng
        # Checked in place of the stored hashes for decoys and dummy sessions, so that every
        # answer costs the same number of hash checks and its timing tells nothing apart.
        self._dummy_salt: bytes = hasher.new_salt()
        self._dummy_hash: bytes = hasher.hash("", self._dummy_salt)
        self._sessions: SessionRepository = SessionRepository() if sessions is None else sessions
        self._clock: Callable[[], datetime] = clock
        # Read when a reply is built rather than when its request arrives: a clip takes seconds to
        # process, and nothing may be shown once the admin has turned demo mode off.
        self._demo_mode: Callable[[], bool] = (
            (lambda: settings.demo_mode) if demo_mode is None else demo_mode
        )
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

    def submit_name(self, session_id: str, clip: bytes) -> ClipAnalysis | None:
        """Receive the spoken name and surname, find the claim and score the voice.

        The lockout is checked on the name key as soon as it is known, before the clip is
        embedded or measured and before the profile is read. The clip is embedded and measured
        before the claim is looked up, so a clip that cannot be used fails in the same way
        whatever name it holds. An unknown name goes on as a dummy session with stand-in
        questions. The questions of the session are chosen here: as many pairs as the step-up
        policy asks for from the voice score, the most when there is no score. Outside
        demo mode nothing is returned: the outcome is revealed only at the end.

        Args:
            session_id: Identifier returned by `start`.
            clip: The uploaded audio file, in any format the decoder reads.

        Returns:
            The analysis of the clip when demo mode is on, None otherwise.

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
        # Reduced to how the name sounds, as at enrollment, so that a small transcription error
        # ("rosi" for "rossi") still gives the key of the enrolled profile.
        heard = self._transcriber.transcribe(speech, session.language).text
        name = phonetic_name(normalize_name(heard))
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
        asked = self._choose_questions(name_key, question_ids, voice_score)
        with self._lock:
            # Checked again under the lock: two uploads for the same session may have been
            # processed at once, and only the first one counts.
            session = self._open_session(session_id)
            session.name_key = name_key
            session.profile = profile
            session.question_ids = tuple(question_ids)
            session.voice_score = voice_score
            session.name_embedding = None if profile is None else prepared.embedding
            session.baseline = baseline
            session.stress_scores.append(stress_score)
            session.bonafide_probs.append(prepared.bonafide_prob)
            session.asked = tuple(asked)
        logger.info("Verification session %s: name submitted.", session_id)
        analysis = self._analysis(heard, voice_score, prepared.bonafide_prob, stress_score)
        if analysis is None:
            return None
        verification = self._settings.verification
        return replace(analysis, t_low=verification.t_low, t_high=verification.t_high)

    def next_question(self, session_id: str) -> str | None:
        """Serve the next question of the session and start its time limit.

        A question already served and not yet answered is returned again with its time limit
        unchanged, so asking again gives no extra time. Real questions and decoys are served
        alike, so nothing tells them apart.

        Args:
            session_id: Identifier returned by `start`.

        Returns:
            The text of the question in the language of the session, or None when every
            question has been answered.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            NameNotSubmittedError: If the name of the session has not been submitted yet.
        """
        now = self._clock()
        with self._lock:
            session = self._sessions.get(session_id, now)
            if not session.name_submitted:
                raise NameNotSubmittedError("The name must be submitted before the questions.")
            if session.pending is None:
                if session.next_position >= len(session.asked):
                    return None
                session.pending = session.asked[session.next_position]
                session.next_position += 1
                session.answer_deadline = now + timedelta(
                    seconds=self._settings.questions.answer_timeout_s
                )
            question = self._questions[session.pending]
        return question.text_en if session.language == "en" else question.text_it

    def submit_answer(self, session_id: str, clip: bytes) -> ClipAnalysis | None:
        """Receive the spoken answer to the question served last and check it.

        The time of arrival is taken on the server before the clip is processed; an answer that
        arrives after the time limit counts as wrong. The answer is transcribed, normalized and
        checked against the stored one. The voice of the clip is scored against the enrolled
        embedding of that answer and its stress against the calm baseline. Decoys go through
        the same steps but are not recorded. Outside demo mode nothing is returned, right or
        wrong: the outcome is revealed only at the end. In demo mode the analysis tells whether
        the answer was right, but not whether a wrong one was given to a decoy.

        Args:
            session_id: Identifier returned by `start`.
            clip: The uploaded audio file, in any format the decoder reads.

        Returns:
            The analysis of the clip when demo mode is on, None otherwise.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            NoQuestionPendingError: If no question is waiting for an answer.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
                The question keeps waiting, with its time limit unchanged.
            AnswerNotRecognizedError: If no words are recognized in the clip; the question
                keeps waiting, with its time limit unchanged.
        """
        arrived = self._clock()
        session, question_id, on_time = self._pending_question(session_id, arrived)
        speech = self._speech(clip)
        heard = self._transcriber.transcribe(speech, session.language).text
        answer = normalize_answer(heard, session.language)
        if not answer:
            raise AnswerNotRecognizedError("No words were recognized in the answer.")
        prepared = self._analyse(speech)
        profile = session.profile
        is_real = question_id in session.question_ids
        stored = _stored_answer(profile, question_id) if is_real else None
        correct = self._matches(answer, stored) and on_time
        voice_score = (
            self._answer_voice_score(profile, stored, prepared.embedding)
            if profile is not None and is_real
            else None
        )
        stress_score, baseline = self._stress_score(prepared.speech, profile, session.baseline)
        with self._lock:
            session = self._sessions.get(session_id, self._clock())
            # Checked again under the lock: two uploads for the same question may have been
            # processed at once, and only the first one counts.
            if session.pending != question_id:
                raise NoQuestionPendingError("No question is waiting for an answer.")
            session.pending = None
            session.answer_deadline = None
            session.baseline = baseline
            session.stress_scores.append(stress_score)
            session.bonafide_probs.append(prepared.bonafide_prob)
            if is_real:
                session.answer_checks.append(
                    AnswerCheck(
                        question_id=question_id,
                        correct=correct,
                        voice_score=voice_score,
                    )
                )
        # Neither the answer, its outcome nor the kind of question is logged.
        logger.info("Verification session %s: answer received.", session_id)
        # Only the answers to real questions have a voice score, so showing it next to a wrong
        # answer would tell the decoys apart: they are the wrong answers without one.
        return self._analysis(
            heard,
            voice_score if correct else None,
            prepared.bonafide_prob,
            stress_score,
            answer_ok=correct,
        )

    def challenge(self, session_id: str) -> str:
        """Issue the one-time digit sequence of the session and start its time limit.

        The digits are drawn once per session. A challenge already issued and not yet answered
        is returned again with its time limit unchanged, so asking again gives no extra time
        and no new digits to try.

        Args:
            session_id: Identifier returned by `start`.

        Returns:
            The digits to repeat, as a string of `0`-`9` characters.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            DigitsAlreadySubmittedError: If the digits of the session were already checked.
            QuestionsNotDoneError: If a question of the session is still to be served or
                answered.
        """
        now = self._clock()
        with self._lock:
            session = self._sessions.get(session_id, now)
            if session.digits_submitted:
                raise DigitsAlreadySubmittedError("The digits of this session were already given.")
            if not session.questions_done:
                raise QuestionsNotDoneError("Every question must be answered before the digits.")
            if session.challenge is None:
                session.challenge = digit_challenge.issue(self._settings.challenge.digits, now)
                logger.info("Verification session %s: challenge issued.", session_id)
            return session.challenge.digits

    def submit_digits(self, session_id: str, clip: bytes) -> Result:
        """Receive the spoken digits, check them and take the final decision.

        The time of arrival is taken on the server before the clip is processed; digits that
        arrive after the time limit count as wrong. The clip is transcribed and checked against
        the challenge, which is used up whatever the result; its voice is scored against the
        name voiceprint, its stress against the calm baseline and it is checked for spoofing,
        like every clip before it. The evidence of the whole session is then fused and
        decided, the lockout state of the name key is updated, and the attempt is recorded,
        for enrolled and unknown names alike. If the name was locked meanwhile by other
        sessions on it, the verification is rejected and neither the lockout state nor any
        attempt is saved, unless the decision is a silent alarm, which is concluded as usual.
        Last, an acceptance with a high enough voice score on the name moves the stored name
        voiceprint towards the name clip; a voiceprint that cannot be updated is logged and left
        as it was, without changing the result.

        Args:
            session_id: Identifier returned by `start`.
            clip: The uploaded audio file, in any format the decoder reads.

        Returns:
            The final result; its details and the analysis of the clip are filled only when demo
            mode is on.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            DigitsAlreadySubmittedError: If the digits of the session were already checked.
            NoChallengePendingError: If no challenge was issued.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
                The challenge keeps waiting, with its time limit unchanged.
            DigitsNotRecognizedError: If no words are recognized in the clip; the challenge
                keeps waiting, with its time limit unchanged.
            StorageError: If the lockout state or the attempt cannot be saved.
        """
        arrived = self._clock()
        session, issued, name_key = self._pending_challenge(session_id, arrived)
        speech = self._speech(clip)
        heard = self._transcriber.transcribe(speech, session.language).text
        spoken = normalize_digits(heard, session.language)
        if not spoken:
            raise DigitsNotRecognizedError("No digits were recognized in the clip.")
        prepared = self._analyse(speech)
        profile = session.profile
        voice_score = None if profile is None else self._voice_score(profile, prepared.embedding)
        stress_score, baseline = self._stress_score(prepared.speech, profile, session.baseline)
        with self._lock:
            session = self._sessions.get(session_id, self._clock())
            # Checked again under the lock: two uploads of the digits may have been processed at
            # once, and only the first one counts.
            if session.digits_submitted:
                raise DigitsAlreadySubmittedError("The digits of this session were already given.")
            digits_ok = digit_challenge.check(
                issued, spoken, arrived, self._settings.challenge.timeout_s, session.used_challenges
            )
            session.baseline = baseline
            session.stress_scores.append(stress_score)
            session.bonafide_probs.append(prepared.bonafide_prob)
            evidence = self._evidence(session, voice_score, digits_ok)
        decided, details = self._decide(evidence)
        outcome, attempt_id = self._conclude(name_key, decided)
        result = Result(outcome=outcome, details=details if self._demo_mode() else None)
        with self._lock:
            session.result = result
            session.attempt_id = attempt_id
        if attempt_id is None:
            logger.info(
                "Verification session %s: name locked before the decision, rejected.", session_id
            )
        else:
            logger.info(
                "Verification session %s: decision taken, attempt %s recorded.",
                session_id,
                attempt_id,
            )
        # The final outcome, not the one decided from the evidence: a session rejected because
        # the name was locked meanwhile must not adapt the voiceprint.
        self._update_template(session, outcome)
        # Added to the reply only: the result kept in the session must not hold the text heard.
        return replace(
            result,
            analysis=self._analysis(
                heard, voice_score, prepared.bonafide_prob, stress_score, digits_ok=digits_ok
            ),
        )

    def label(self, session_id: str, true_label: str) -> None:
        """Attach who was really speaking to the attempt of a decided session, in demo mode only.

        The operator calls it after the decision, so that FAR, FRR and EER can be computed from
        live accesses. A later label replaces the earlier one, so a mistake can be corrected
        while the session lasts. Demo mode is checked first, so that outside it nothing about
        the session is revealed.

        Args:
            session_id: Identifier returned by `start`.
            true_label: `genuine` when the claimed person was really speaking, otherwise the
                kind of attack: `impostor`, `replay` or `clone`. Never a name.

        Raises:
            LabelingDisabledError: If demo mode is off.
            InvalidLabelError: If `true_label` is not one of the values of `TrueLabel`.
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            DecisionNotTakenError: If the final decision of the session has not been taken,
                or the session was rejected because its name was locked meanwhile, which
                records no attempt to label.
            AttemptNotFoundError: If the store no longer holds the attempt of the session.
            StorageError: If the label cannot be saved.
        """
        if not self._demo_mode():
            raise LabelingDisabledError("Attempts can be labelled only in demo mode.")
        try:
            label = TrueLabel(true_label)
        except ValueError as error:
            raise InvalidLabelError("The label is not a known kind of speaker.") from error
        with self._lock:
            attempt_id = self._sessions.get(session_id, self._clock()).attempt_id
        if attempt_id is None:
            raise DecisionNotTakenError("The decision of this session has not been taken yet.")
        self._attempts.set_label(attempt_id, label)
        # The label itself is left out of the log, like every other piece of the evidence.
        logger.info("Verification session %s: attempt %s labelled.", session_id, attempt_id)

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

    def _analysis(
        self,
        heard: str,
        voice_score: float | None,
        bonafide_prob: float,
        stress_score: float,
        *,
        answer_ok: bool | None = None,
        digits_ok: bool | None = None,
    ) -> ClipAnalysis | None:
        """Gather what a step computed on its clip, only while demo mode is on.

        Args:
            heard: Text recognized in the clip.
            voice_score: Score of the voice, on the scale of the speaker encoder, or None.
            bonafide_prob: Probability that the clip is a live voice, in [0, 1].
            stress_score: Stress score of the clip, in [0, 1].
            answer_ok: Whether the answer was right and in time, or None in the other steps.
            digits_ok: Whether the digits were right and in time, or None in the other steps.

        Returns:
            The analysis with the thresholds in use, or None when demo mode is off.
        """
        if not self._demo_mode():
            return None
        return ClipAnalysis(
            heard=heard,
            voice=voice_score,
            t_voice=self._settings.verification.t_voice,
            spoof=1.0 - bonafide_prob,
            spoof_threshold=self._spoof_threshold,
            stress=stress_score,
            stress_threshold=self._settings.prosody.stress_threshold,
            answer_ok=answer_ok,
            digits_ok=digits_ok,
        )

    @property
    def _spoof_threshold(self) -> float:
        """Spoof probability above which a session is rejected, in [0, 1]."""
        # The setting is a bona fide probability below which a clip is spoofed, while the
        # decision compares spoof probabilities, so the threshold is turned around.
        return 1.0 - self._settings.antispoof.threshold

    def _choose_questions(
        self, name_key: bytes, assigned: Sequence[str], voice_score: float | None
    ) -> list[str]:
        """Choose the questions of one session, real ones and decoys, in the order asked.

        Without a voice score, for an unknown name or an unusable voiceprint, the most
        questions are asked, as for a very low score, so the count does not tell these cases
        apart from a doubtful voice.

        Args:
            name_key: Keyed hash of the claimed name.
            assigned: The assigned questions of the user, or the stand-in set of an unknown
                name.
            voice_score: Score of the name clip, or None.

        Returns:
            Twice as many question ids as real questions to ask, shuffled.
        """
        questions = self._settings.questions
        if voice_score is None:
            count = questions.max_asked
        else:
            verification = self._settings.verification
            count = stepup.questions_to_ask(
                voice_score,
                verification.t_low,
                verification.t_high,
                questions.min_asked,
                questions.max_asked,
            )
        decoy_ids = decoys.decoys_for_name(name_key, assigned, self._pool_ids, len(assigned))
        pairs = decoys.pair_questions(name_key, assigned, decoy_ids)
        return decoys.select_questions(pairs, min(count, len(pairs)), self._rng)

    def _pending_question(
        self, session_id: str, arrived: datetime
    ) -> tuple[VerificationSession, str, bool]:
        """Return the question waiting for an answer and whether the answer is in time.

        Args:
            session_id: Identifier returned by `start`.
            arrived: Time the answer arrived on the server, timezone-aware.

        Returns:
            The session, the id of the question waiting and True if `arrived` is within its
            time limit.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            NoQuestionPendingError: If no question is waiting for an answer.
        """
        with self._lock:
            session = self._sessions.get(session_id, arrived)
            if session.pending is None or session.answer_deadline is None:
                raise NoQuestionPendingError("No question is waiting for an answer.")
            return session, session.pending, arrived <= session.answer_deadline

    def _pending_challenge(
        self, session_id: str, arrived: datetime
    ) -> tuple[VerificationSession, Challenge, bytes]:
        """Return the challenge waiting for its digits, with the session and its name key.

        Args:
            session_id: Identifier returned by `start`.
            arrived: Time the digits arrived on the server, timezone-aware.

        Returns:
            The session, its challenge and the keyed hash of its claimed name.

        Raises:
            SessionNotFoundError: If no session has that identifier.
            SessionExpiredError: If the session has expired.
            DigitsAlreadySubmittedError: If the digits of the session were already checked.
            NoChallengePendingError: If no challenge was issued.
        """
        with self._lock:
            session = self._sessions.get(session_id, arrived)
            if session.digits_submitted:
                raise DigitsAlreadySubmittedError("The digits of this session were already given.")
            if session.challenge is None or session.name_key is None:
                raise NoChallengePendingError("No challenge is waiting for its digits.")
            return session, session.challenge, session.name_key

    def _evidence(
        self, session: VerificationSession, digits_voice: float | None, digits_ok: bool
    ) -> decision.Evidence:
        """Gather the evidence of a session for the final decision.

        Args:
            session: The session, with every clip received.
            digits_voice: Score of the digits clip against the name voiceprint, or None.
            digits_ok: Whether the digits matched the challenge within its time limit.

        Returns:
            The normalized evidence of the session.
        """
        raw_voice = [
            score
            for score in (
                session.voice_score,
                *(check.voice_score for check in session.answer_checks),
                digits_voice,
            )
            if score is not None
        ]
        # Each clip is normalized before the scores are averaged, so that no single clip
        # dominates the voice evidence (README, Decision logic). A session with no voice score,
        # such as an unknown name, has no evidence of the voice at all.
        normalized = [self._normalize_voice(score) for score in raw_voice]
        voice = math.fsum(normalized) / len(normalized) if normalized else 0.0
        # Spoofing is a hard check, so a single spoofed clip is enough to reject; stress is only
        # a supporting signal, so it is averaged over the clips to keep one noisy clip from
        # raising the alarm.
        spoof = max(1.0 - probability for probability in session.bonafide_probs)
        stress = math.fsum(session.stress_scores) / len(session.stress_scores)
        return decision.Evidence(
            voice=min(1.0, voice),
            answers_ok=sum(check.correct for check in session.answer_checks),
            answers_asked=len(session.answer_checks),
            digits_ok=digits_ok,
            spoof=spoof,
            stress=min(1.0, stress),
        )

    def _normalize_voice(self, score: float) -> float:
        """Bring a raw voice score to [0, 1] with the configured normalization.

        Args:
            score: Score on the scale of the speaker encoder.

        Returns:
            The normalized score, in [0, 1].
        """
        verification = self._settings.verification
        params = verification.norm_params.voice
        if verification.normalization == "zscore":
            return scores.zscore(score, params.mean, params.std)
        return scores.minmax(score, params.min, params.max)

    def _decide(self, evidence: decision.Evidence) -> tuple[Outcome, Details]:
        """Take the final decision from the evidence and the configured thresholds.

        Args:
            evidence: The normalized evidence of the session.

        Returns:
            The outcome and the scores, thresholds and checks behind it.
        """
        verification = self._settings.verification
        weights = decision.FusionWeights(
            voice=verification.weights.voice,
            answers=verification.weights.answers,
            digits=verification.weights.digits,
        )
        spoof_threshold = self._spoof_threshold
        stress_threshold = self._settings.prosody.stress_threshold
        outcome = decision.decide(
            evidence,
            weights,
            verification.t_final,
            verification.t_voice,
            spoof_threshold,
            stress_threshold,
        )
        details = Details(
            voice=evidence.voice,
            answers_ok=evidence.answers_ok,
            answers_asked=evidence.answers_asked,
            duress=decision.coercion_signalled(evidence, verification.t_voice),
            digits_ok=evidence.digits_ok,
            spoof=evidence.spoof,
            stress=evidence.stress,
            fused=decision.fuse(evidence, weights),
            t_final=verification.t_final,
            t_voice=verification.t_voice,
            spoof_threshold=spoof_threshold,
            stress_threshold=stress_threshold,
        )
        return outcome, details

    def _conclude(self, name_key: bytes, outcome: Outcome) -> tuple[Outcome, str | None]:
        """Update the lockout state of the claimed name and record the attempt.

        The lock is checked again first, enrolled and unknown names alike: sessions opened on
        the same name before it was locked would otherwise all reach a decision, and parallel
        sessions could try the name more than `lockout.max_failures` times in a row. Such a
        session is rejected, even one the evidence would accept, without touching the lockout
        state and without recording an attempt, since it is a try the lock should have stopped.
        A silent alarm is the one exception and goes through as on a name that is not locked:
        turning it into a rejection would refuse a coerced user and lose the alarm (README,
        Threat model, Coercion). This has a limit: the alarm needs a matching voice and the
        right digits but no right answer, so someone with a cloned voice that passes the
        spoofing check and no answers can still get in with a session opened before the lock,
        and the alarm clears the lock; the alarm still reports that access.

        Args:
            name_key: Keyed hash of the claimed name, enrolled or not.
            outcome: The decision taken from the evidence of the session.

        Returns:
            The final outcome and the identifier of the recorded attempt, or `Outcome.REJECT`
            and None if the name was locked meanwhile and the outcome is not a silent alarm.

        Raises:
            StorageError: If the lockout state or the attempt cannot be read or saved.
        """
        settings = self._settings.lockout
        # Checked, read, updated and saved under the lock: two sessions on the same name ending
        # at once would otherwise both read the same count, and one failure would be lost or a
        # session would miss the lock set by the other.
        with self._lock:
            if outcome is not Outcome.ALARM and self._is_locked(name_key):
                return Outcome.REJECT, None
            failures, locked_until = lockout.next_lock_state(
                self._attempts.failures(name_key),
                outcome,
                self._clock(),
                settings.max_failures,
                settings.duration_min,
            )
            # The lock is saved before the attempt, since it is what stops the next try.
            self._attempts.set_lock(name_key, failures, locked_until)
        return outcome, self._attempts.record(name_key, outcome)

    def _update_template(self, session: VerificationSession, outcome: Outcome) -> None:
        """Move the stored name voiceprint towards the name clip after a confident acceptance.

        The update is applied only when it is enabled, the outcome is `Outcome.ACCEPT` and the
        voice score of the name clip is at least `speaker.template_update.min_score`. The new
        voiceprint is encrypted as before and saved with `ProfileStore.update`. A voiceprint
        that cannot be decrypted, combined or saved is logged and left unchanged: the decision
        is already taken and recorded, and must not be lost because of it. The name clip
        embedding is removed from the session whether or not the update is applied.

        Args:
            session: The concluded session, with its claimed profile and name clip embedding.
            outcome: The final decision of the session.
        """
        settings = self._settings.speaker.template_update
        # Taken out of the session first, so that the embedding, which is biometric data, stays
        # in memory no longer than needed, whichever way this method ends.
        with self._lock:
            profile = session.profile
            probe = session.name_embedding
            score = session.voice_score
            session.name_embedding = None
        # An alarm means the user may be under duress or stressed, so the voice is not a fair
        # sample of it; a rejection may come from an impostor. Only a clean, confident
        # acceptance is trusted to adapt the voiceprint.
        if (
            not settings.enabled
            or outcome is not Outcome.ACCEPT
            or profile is None
            or probe is None
            or score is None
            or score < settings.min_score
        ):
            return
        # Read, updated and saved under the lock: two sessions of the same user ending at once
        # would otherwise both start from the same voiceprint, and one update would be lost.
        with self._lock:
            try:
                # Read again rather than taken from the session: another session may have
                # updated the voiceprint since this one submitted the name.
                stored = self._profiles.get_by_name_key(profile.name_key)
                if stored is None or stored.id != profile.id:
                    logger.warning("Profile %s: removed before its voiceprint update.", profile.id)
                    return
                current = self._cipher.decrypt(stored.name_embedding_ciphertext)
                updated = updated_template(current, probe, settings.rate)
                self._profiles.update(
                    replace(stored, name_embedding_ciphertext=self._cipher.encrypt(updated))
                )
            except (DecryptionError, TemplateError, StorageError):
                logger.error("Profile %s: the name voiceprint cannot be updated.", profile.id)
                return
        logger.info("Profile %s: name voiceprint updated.", profile.id)

    def _matches(self, answer: str, stored: StoredAnswer | None) -> bool:
        """Check a normalized answer against a stored one, or against a dummy hash.

        The dummy hash is checked when there is nothing stored, so that every answer costs one
        hash check whether its question is real or a decoy.

        Args:
            answer: The answer given, normalized.
            stored: The stored answer to check against, or None.

        Returns:
            True if `stored` is given and the answer hashes to it; False otherwise.
        """
        if stored is None:
            self._hasher.verify(answer, self._dummy_salt, self._dummy_hash)
            return False
        return self._hasher.verify(answer, stored.salt, stored.answer_hash)

    def _answer_voice_score(
        self, profile: Profile, stored: StoredAnswer | None, probe: Embedding
    ) -> float | None:
        """Score an answer clip against the enrolled embedding of that answer.

        The name voiceprint is used instead when the answer has no stored embedding or it
        cannot be used, so that every real answer still adds a voice check.

        Args:
            profile: The claimed profile.
            stored: The stored answer to the question, or None.
            probe: Voice embedding of the answer clip.

        Returns:
            The score on the scale of the speaker encoder, or None if neither the answer
            embedding nor the name voiceprint can be used.
        """
        if stored is not None and stored.embedding_ciphertext is not None:
            try:
                enrolled = self._cipher.decrypt(stored.embedding_ciphertext)
                return self._encoder.score(enrolled, probe)
            except (DecryptionError, SpeakerEncoderError):
                logger.error(
                    "Profile %s: the answer embedding of question %s cannot be used.",
                    profile.id,
                    stored.question_id,
                )
        return self._voice_score(profile, probe)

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

    def _is_locked(self, name_key: bytes) -> bool:
        """Tell whether a claimed name is locked now, enrolled or not.

        Args:
            name_key: Keyed hash of the claimed name.

        Returns:
            True while the lock of the name lasts.

        Raises:
            StorageError: If the lockout state cannot be read.
        """
        return lockout.is_locked(self._attempts.locked_until(name_key), self._clock())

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
        """Compute the voice embedding, the prosodic features and the spoof score of a clip.

        Called before the claim is looked up, for enrolled and unknown names alike, so that a
        clip the models reject fails the same way whatever name it holds.

        Args:
            speech: The decoded clip with silence removed.

        Returns:
            The clip with its voice embedding, its prosodic features and its bona fide
            probability.

        Raises:
            InvalidClipError: If the clip cannot be embedded, measured or checked for spoofing.
        """
        try:
            embedding = self._encoder.embed(speech)
        except SpeakerEncoderError as error:
            raise InvalidClipError("No voice embedding can be computed from the clip.") from error
        try:
            features = self._stress.features(speech)
        except StressDetectorError as error:
            raise InvalidClipError("The prosody of the clip cannot be measured.") from error
        try:
            bonafide_prob = self._spoof.score(speech).bonafide_prob
        except SpoofDetectorError as error:
            raise InvalidClipError("The clip cannot be checked for spoofing.") from error
        return _Clip(
            speech=speech, embedding=embedding, features=features, bonafide_prob=bonafide_prob
        )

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


def _stored_answer(profile: Profile | None, question_id: str) -> StoredAnswer | None:
    """Find the stored answer to one question.

    Args:
        profile: The claimed profile, or None for a dummy session.
        question_id: The question answered.

    Returns:
        The stored answer, or None when the profile has none.
    """
    for answer in () if profile is None else profile.answers:
        if answer.question_id == question_id:
            return answer
    return None


def _assigned_questions(profile: Profile) -> list[str]:
    """List the questions assigned to a user, in the order they are stored.

    Args:
        profile: The enrolled profile.

    Returns:
        The question ids of its answers, each once, since a profile has one answer per question.
    """
    return [answer.question_id for answer in profile.answers]
