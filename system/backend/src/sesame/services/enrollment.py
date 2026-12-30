"""Enrollment use case: build a user's profile from their name, voice takes and spoken answers.

An enrollment runs in steps, each of them a separate request:

1. `start` takes the claimed name and the language and assigns the personal questions, whose
   texts it returns in that language;
2. `add_name_take` receives each recording of the name and surname, between the minimum and
   the maximum number of takes set in the configuration;
3. `add_answer` receives the spoken answer to each assigned question;
4. `finish` builds the name voiceprint and the calm prosodic baseline, encrypts them and stores
   the profile.

Until `finish`, `replace_name_take` and `replace_answer` record again a take or an answer already
sent: the new clip goes through the same checks, and the old one is dropped only once the new
one is accepted.

The service never keeps a name, an answer or an uploaded file in clear. The name is reduced to
its keyed hash and its encryption as soon as the enrollment starts, each answer is hashed as
soon as it is transcribed, and each clip is reduced to its prosodic features (and, for answers,
its voice embedding) as soon as it arrives. The only audio held between requests are the
trimmed name takes, which the speaker encoder needs all together to build the voiceprint: they
are dropped when the enrollment finishes or is cancelled, or once it is older than
`enrollment.ttl_s`, so that an abandoned enrollment does not keep them until the process stops.

In demo mode the steps that receive a clip also return its `ClipAnalysis`. An enrollment only
transcribes the answers: it scores no voice, no spoofing and no stress, and the takes of the name
are not transcribed, so every other value of the analysis is None.
"""

import logging
import math
import random
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from sesame.config import Settings
from sesame.domain import questions
from sesame.domain.models import (
    LANGUAGES,
    PROSODY_BASELINE_MODEL,
    AudioClip,
    Embedding,
    Language,
    Profile,
    Question,
    StoredAnswer,
)
from sesame.domain.name_match import normalize_name
from sesame.domain.normalization import normalize_answer, phonetic_name
from sesame.ports.asr import Transcriber
from sesame.ports.audio import AudioDecodeError, AudioDecoder, VoiceActivityDetector
from sesame.ports.crypto import AnswerHasher, EmbeddingCipher, NameCipher, NameKeyer
from sesame.ports.prosody import StressDetector, StressDetectorError
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from sesame.ports.storage import ProfileExistsError, ProfileStore, StorageError
from sesame.services.analysis import ClipAnalysis

logger = logging.getLogger(__name__)


class EnrollmentError(Exception):
    """Raised when an enrollment step cannot be carried out."""


class InvalidNameError(EnrollmentError):
    """Raised when the claimed name is empty once normalized."""


class InvalidLanguageError(EnrollmentError):
    """Raised when the requested language is not supported."""


class DuplicateNameError(EnrollmentError):
    """Raised when a profile is already enrolled under the same name key."""


class EnrollmentNotFoundError(EnrollmentError):
    """Raised when no enrollment in progress has the requested identifier."""


class InvalidClipError(EnrollmentError):
    """Raised when an uploaded clip cannot be used: unreadable, too long or not scorable."""


class SilentClipError(InvalidClipError):
    """Raised when an uploaded clip contains no speech."""


class ClipTooShortError(InvalidClipError):
    """Raised when an uploaded clip contains less speech than the configured minimum."""


class TooManyTakesError(EnrollmentError):
    """Raised when a name take is added after the configured maximum was reached."""


class TakeNotFoundError(EnrollmentError):
    """Raised when a name take that was never sent is replaced."""


class UnknownQuestionError(EnrollmentError):
    """Raised when an answer is given to a question that was not assigned."""


class AnswerExistsError(EnrollmentError):
    """Raised when a question already has an answer."""


class AnswerNotFoundError(EnrollmentError):
    """Raised when an answer that was never sent is replaced."""


class EmptyAnswerError(EnrollmentError):
    """Raised when no words are recognized in a spoken answer."""


class IncompleteEnrollmentError(EnrollmentError):
    """Raised when an enrollment is finished with too few takes or unanswered questions."""


@dataclass(frozen=True)
class AssignedQuestion:
    """A question assigned to an enrollment, as it is shown to the user.

    Attributes:
        id: Identifier of the question in the pool.
        text: The question in the language of the enrollment.
    """

    id: str
    text: str


@dataclass(frozen=True)
class EnrollmentStarted:
    """Result of starting an enrollment.

    Attributes:
        enrollment_id: Identifier of the enrollment, passed to every later step.
        question_ids: Identifiers of the questions the user must answer, in the order drawn.
        questions: The same questions with their texts in the language of the enrollment, in
            the same order.
    """

    enrollment_id: str
    question_ids: tuple[str, ...]
    questions: tuple[AssignedQuestion, ...]


@dataclass(frozen=True)
class NameTakeAccepted:
    """Result of adding or replacing a name take.

    Attributes:
        name_takes: Number of name takes recorded so far.
        analysis: The analysis of the clip when demo mode is on, None otherwise.
    """

    name_takes: int
    analysis: ClipAnalysis | None = field(default=None, repr=False)


@dataclass(frozen=True)
class _Clip:
    """An uploaded clip after pre-processing, with its prosodic features.

    Attributes:
        speech: The decoded clip with silence removed.
        features: Prosodic features of `speech`.
    """

    speech: AudioClip = field(repr=False)
    features: Mapping[str, float] = field(repr=False)


@dataclass(frozen=True)
class _Answer:
    """An accepted answer, with the prosodic features of its clip but not the clip itself.

    Attributes:
        stored: The hashed answer and its encrypted voice embedding, as the profile keeps them.
        features: Prosodic features of the clip, for the calm baseline.
    """

    stored: StoredAnswer = field(repr=False)
    features: Mapping[str, float] = field(repr=False)


@dataclass
class _Enrollment:
    """State of one enrollment in progress, with no name, answer or upload in clear.

    Attributes:
        name_key: Keyed hash of the phonetic form of the normalized claimed name.
        name_ciphertext: Encrypted normalized claimed name.
        language: The user's preferred language.
        question_ids: The assigned questions, in the order drawn.
        started_at: Reading of the service clock when the enrollment started, in seconds.
        name_takes: Trimmed recordings of the name with their features, in the order they were
            first sent, kept until the voiceprint is built.
        answers: The accepted answers so far with their features, keyed by question.
    """

    name_key: bytes = field(repr=False)
    name_ciphertext: bytes = field(repr=False)
    language: Language
    question_ids: tuple[str, ...]
    started_at: float
    # Each clip is held together with its features, so that replacing it also takes the old
    # features out of the calm baseline.
    name_takes: list[_Clip] = field(default_factory=list[_Clip], repr=False)
    answers: dict[str, _Answer] = field(default_factory=dict[str, _Answer], repr=False)


class EnrollmentService:
    """Enrolls users step by step, keeping the enrollments in progress in memory."""

    def __init__(
        self,
        encoder: SpeakerEncoder,
        transcriber: Transcriber,
        decoder: AudioDecoder,
        vad: VoiceActivityDetector,
        stress: StressDetector,
        store: ProfileStore,
        cipher: EmbeddingCipher,
        hasher: AnswerHasher,
        name_keyer: NameKeyer,
        name_cipher: NameCipher,
        settings: Settings,
        rng: random.Random,
        pool: Sequence[Question],
        clock: Callable[[], float] = time.monotonic,
        demo_mode: Callable[[], bool] | None = None,
    ) -> None:
        """Create the service on top of the ports and the settings.

        Args:
            encoder: Speaker encoder that builds the name voiceprint and the answer embeddings.
            transcriber: Recognizer that writes down the spoken answers.
            decoder: Decoder of the uploaded audio files.
            vad: Voice activity detector that removes the silence from every clip.
            stress: Prosodic feature extractor used for the calm baseline.
            store: Store of the enrolled profiles.
            cipher: Cipher of the voiceprints and of the prosodic baseline.
            hasher: Hasher of the normalized answers.
            name_keyer: Keyed hash of the phonetic form of the normalized name, used for
                lookup and uniqueness.
            name_cipher: Cipher of the normalized name, used by the admin list.
            settings: Loaded settings: audio limits, number of takes and of questions.
            rng: Source of randomness for the question assignment; `random.SystemRandom()` in
                the running system, a seeded `random.Random` in tests.
            pool: The questions of the pool, without repeated ids: they are assigned by id, and
                their texts are returned in the language of each enrollment.
            clock: Source of the current time, in seconds, used for the expiry of the
                enrollments in progress; a monotonic clock, so that a change of the system time
                neither expires nor extends them.
            demo_mode: Tells whether demo mode is on now, runtime changes included; the value in
                `settings` if omitted.
        """
        self._encoder: SpeakerEncoder = encoder
        self._transcriber: Transcriber = transcriber
        self._decoder: AudioDecoder = decoder
        self._vad: VoiceActivityDetector = vad
        self._stress: StressDetector = stress
        self._store: ProfileStore = store
        self._cipher: EmbeddingCipher = cipher
        self._hasher: AnswerHasher = hasher
        self._name_keyer: NameKeyer = name_keyer
        self._name_cipher: NameCipher = name_cipher
        self._settings: Settings = settings
        self._rng: random.Random = rng
        self._pool_ids: tuple[str, ...] = tuple(question.id for question in pool)
        self._questions: dict[str, Question] = {question.id: question for question in pool}
        self._clock: Callable[[], float] = clock
        # Read when a reply is built rather than when its request arrives: a clip takes seconds to
        # process, and nothing may be shown once the admin has turned demo mode off.
        self._demo_mode: Callable[[], bool] = (
            (lambda: settings.demo_mode) if demo_mode is None else demo_mode
        )
        self._enrollments: dict[str, _Enrollment] = {}
        # Requests may arrive on different worker threads: the enrollments in progress and the
        # shared random generator must not be changed by two of them at once.
        self._lock: threading.Lock = threading.Lock()

    def start(self, name: str, language: str) -> EnrollmentStarted:
        """Start an enrollment and assign its questions.

        Args:
            name: Name and surname as typed by the user; only its normalized form is used.
            language: The user's preferred language, `"en"` or `"it"`.

        Returns:
            The identifier of the enrollment and the questions to answer, with their texts in
            the chosen language.

        Raises:
            InvalidNameError: If the name is empty once normalized.
            InvalidLanguageError: If the language is not supported.
            DuplicateNameError: If a profile is already enrolled under a name with the same
                phonetic form.
            QuestionPoolError: If the pool cannot serve the configured number of questions.
            StorageError: If the profiles cannot be read.
        """
        normalized = normalize_name(name)
        # The key is built from how the name sounds, as at verification, so that a small
        # transcription error there ("rosi" for "rossi") still finds this profile.
        phonetic = phonetic_name(normalized)
        if not phonetic:
            raise InvalidNameError("The name is empty once normalized.")
        chosen = _language(language)
        name_key = self._name_keyer.name_key(phonetic)
        if self._store.get_by_name_key(name_key) is not None:
            raise DuplicateNameError("A profile is already enrolled under this name.")
        enrollment_id = str(uuid.uuid4())
        with self._lock:
            self._drop_expired()
            question_ids = tuple(
                questions.assign(
                    self._pool_ids, self._settings.questions.assigned_per_user, self._rng
                )
            )
            self._enrollments[enrollment_id] = _Enrollment(
                name_key=name_key,
                name_ciphertext=self._name_cipher.encrypt_name(normalized),
                language=chosen,
                question_ids=question_ids,
                started_at=self._clock(),
            )
        logger.info("Enrollment %s started with %d questions.", enrollment_id, len(question_ids))
        return EnrollmentStarted(
            enrollment_id=enrollment_id,
            question_ids=question_ids,
            questions=tuple(
                AssignedQuestion(id=question_id, text=_text(self._questions[question_id], chosen))
                for question_id in question_ids
            ),
        )

    def add_name_take(self, enrollment_id: str, data: bytes) -> NameTakeAccepted:
        """Add one recording of the name and surname.

        Args:
            enrollment_id: Identifier returned by `start`.
            data: The uploaded audio file, in any format the decoder reads.

        Returns:
            The number of name takes recorded so far, this one included, with the analysis of
            the clip in demo mode.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            TooManyTakesError: If the maximum number of takes was already reached.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
        """
        self._check_room_for_take(enrollment_id)
        clip = self._prepare(data)
        with self._lock:
            enrollment = self._find(enrollment_id)
            if len(enrollment.name_takes) >= self._settings.speaker.enrollment_takes.max:
                raise TooManyTakesError("The maximum number of name takes was reached.")
            enrollment.name_takes.append(clip)
            takes = len(enrollment.name_takes)
        logger.info("Enrollment %s: name take %d added.", enrollment_id, takes)
        return NameTakeAccepted(name_takes=takes, analysis=self._analysis())

    def replace_name_take(self, enrollment_id: str, take: int, data: bytes) -> NameTakeAccepted:
        """Record again a name take already sent, dropping the old one.

        The old take stays in place until the new one is accepted, so a rejected clip changes
        nothing. When two requests replace the same take at once, the last one accepted stays.

        Args:
            enrollment_id: Identifier returned by `start`.
            take: Position of the take to replace, counted from 1 in the order of sending.
            data: The uploaded audio file, in any format the decoder reads.

        Returns:
            The number of name takes recorded so far, which does not change, with the analysis
            of the new clip in demo mode.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            TakeNotFoundError: If no take was sent at that position.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
        """
        with self._lock:
            self._check_take_sent(self._find(enrollment_id), take)
        clip = self._prepare(data)
        with self._lock:
            # Looked up again: the enrollment may have finished or expired during the analysis.
            enrollment = self._find(enrollment_id)
            self._check_take_sent(enrollment, take)
            enrollment.name_takes[take - 1] = clip
            takes = len(enrollment.name_takes)
        logger.info("Enrollment %s: name take %d replaced.", enrollment_id, take)
        return NameTakeAccepted(name_takes=takes, analysis=self._analysis())

    def add_answer(self, enrollment_id: str, question_id: str, data: bytes) -> ClipAnalysis | None:
        """Add the spoken answer to an assigned question.

        The answer is transcribed, normalized and hashed with a fresh salt, and its voice
        embedding is encrypted; neither the transcript nor the audio is kept.

        Args:
            enrollment_id: Identifier returned by `start`.
            question_id: One of the questions assigned by `start`.
            data: The uploaded audio file, in any format the decoder reads.

        Returns:
            The analysis of the clip when demo mode is on, None otherwise.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            UnknownQuestionError: If the question was not assigned to this enrollment.
            AnswerExistsError: If the question already has an answer.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
            EmptyAnswerError: If no words are recognized in the answer.
        """
        language = self._check_answer_allowed(enrollment_id, question_id)
        answer, heard = self._prepare_answer(question_id, language, data)
        with self._lock:
            enrollment = self._find(enrollment_id)
            self._check_new_answer(enrollment, question_id)
            enrollment.answers[question_id] = answer
        logger.info("Enrollment %s: answer added to question %s.", enrollment_id, question_id)
        return self._analysis(heard)

    def replace_answer(
        self, enrollment_id: str, question_id: str, data: bytes
    ) -> ClipAnalysis | None:
        """Record again an answer already sent, dropping the old hash and voice embedding.

        The new answer is processed as in `add_answer`, with a fresh salt. The old one stays in
        place until the new one is accepted, so a rejected clip changes nothing. When two
        requests replace the same answer at once, the last one accepted stays.

        Args:
            enrollment_id: Identifier returned by `start`.
            question_id: One of the questions already answered in this enrollment.
            data: The uploaded audio file, in any format the decoder reads.

        Returns:
            The analysis of the clip when demo mode is on, None otherwise.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            UnknownQuestionError: If the question was not assigned to this enrollment.
            AnswerNotFoundError: If the question has no answer yet.
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
            EmptyAnswerError: If no words are recognized in the answer.
        """
        with self._lock:
            enrollment = self._find(enrollment_id)
            self._check_answer_sent(enrollment, question_id)
            language = enrollment.language
        answer, heard = self._prepare_answer(question_id, language, data)
        with self._lock:
            # Looked up again: the enrollment may have finished or expired during the analysis.
            enrollment = self._find(enrollment_id)
            self._check_answer_sent(enrollment, question_id)
            enrollment.answers[question_id] = answer
        logger.info("Enrollment %s: answer to question %s replaced.", enrollment_id, question_id)
        return self._analysis(heard)

    def finish(self, enrollment_id: str) -> str:
        """Build the voiceprint and the calm baseline, encrypt them and store the profile.

        The enrollment is taken out of the enrollments in progress before the voiceprint is
        built, so a second call made meanwhile, such as a double submission, finds nothing
        instead of storing the profile twice. It is put back only when the voiceprint cannot be
        built or the store fails, so that the step can be retried; it is dropped for good once
        the profile is stored or when its name turns out to be taken.

        Args:
            enrollment_id: Identifier returned by `start`.

        Returns:
            The identifier of the stored profile.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            IncompleteEnrollmentError: If there are fewer name takes than the configured
                minimum, or an assigned question has no answer.
            InvalidClipError: If the encoder cannot build a voiceprint from the takes.
            DuplicateNameError: If a profile was enrolled under the same name meanwhile.
            StorageError: If the profile cannot be stored.
        """
        with self._lock:
            enrollment = self._find(enrollment_id)
            self._check_complete(enrollment)
            del self._enrollments[enrollment_id]
        try:
            profile_id = self._store_profile(enrollment)
        except ProfileExistsError as error:
            _drop_clips(enrollment)
            raise DuplicateNameError("A profile is already enrolled under this name.") from error
        except (InvalidClipError, StorageError):
            with self._lock:
                self._enrollments[enrollment_id] = enrollment
            raise
        _drop_clips(enrollment)
        logger.info("Enrollment %s finished as profile %s.", enrollment_id, profile_id)
        return profile_id

    def _store_profile(self, enrollment: _Enrollment) -> str:
        """Build the profile of a complete enrollment and store it.

        Args:
            enrollment: An enrollment that passed `_check_complete`, no longer in progress.

        Returns:
            The identifier of the stored profile.

        Raises:
            InvalidClipError: If the encoder cannot build a voiceprint from the takes.
            ProfileExistsError: If a profile is already stored under the same name key.
            StorageError: If the profile cannot be stored.
        """
        try:
            voiceprint = self._encoder.enroll(tuple(take.speech for take in enrollment.name_takes))
        except SpeakerEncoderError as error:
            raise InvalidClipError("The name takes cannot be turned into a voiceprint.") from error
        features = [take.features for take in enrollment.name_takes]
        features.extend(answer.features for answer in enrollment.answers.values())
        profile = Profile(
            id=str(uuid.uuid4()),
            name_key=enrollment.name_key,
            name_ciphertext=enrollment.name_ciphertext,
            language=enrollment.language,
            name_embedding_ciphertext=self._cipher.encrypt(voiceprint),
            prosody_baseline_ciphertext=self._cipher.encrypt(_baseline(features)),
            embedding_model=self._encoder.name,
            # In the order the questions were assigned, whatever order they were answered in.
            answers=tuple(
                enrollment.answers[question_id].stored for question_id in enrollment.question_ids
            ),
        )
        self._store.add(profile)
        return profile.id

    def cancel(self, enrollment_id: str) -> None:
        """Abandon an enrollment, dropping its name takes and answers.

        Args:
            enrollment_id: Identifier returned by `start`.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
        """
        with self._lock:
            enrollment = self._find(enrollment_id)
            del self._enrollments[enrollment_id]
        _drop_clips(enrollment)
        logger.info("Enrollment %s cancelled.", enrollment_id)

    def _drop_expired(self) -> None:
        """Drop every enrollment older than `enrollment.ttl_s`; the caller holds the lock."""
        # Checked at every request rather than by a timer: the service has no thread of its
        # own, and an expired enrollment is dropped at the latest with the next request.
        now = self._clock()
        expired = [
            enrollment_id
            for enrollment_id, enrollment in self._enrollments.items()
            if now - enrollment.started_at > self._settings.enrollment.ttl_s
        ]
        for enrollment_id in expired:
            _drop_clips(self._enrollments.pop(enrollment_id))
            logger.info("Enrollment %s expired.", enrollment_id)

    def _find(self, enrollment_id: str) -> _Enrollment:
        """Return an enrollment in progress that has not expired; the caller holds the lock.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier, including
                one that expired.
        """
        self._drop_expired()
        enrollment = self._enrollments.get(enrollment_id)
        if enrollment is None:
            raise EnrollmentNotFoundError(f"No enrollment in progress with id {enrollment_id}.")
        return enrollment

    def _check_room_for_take(self, enrollment_id: str) -> None:
        """Fail early, before any processing, when a take cannot be added.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            TooManyTakesError: If the maximum number of takes was already reached.
        """
        with self._lock:
            enrollment = self._find(enrollment_id)
            if len(enrollment.name_takes) >= self._settings.speaker.enrollment_takes.max:
                raise TooManyTakesError("The maximum number of name takes was reached.")

    def _check_answer_allowed(self, enrollment_id: str, question_id: str) -> Language:
        """Fail early, before any processing, when an answer cannot be added.

        Returns:
            The language of the enrollment, in which the answer is transcribed.

        Raises:
            EnrollmentNotFoundError: If no enrollment in progress has that identifier.
            UnknownQuestionError: If the question was not assigned to this enrollment.
            AnswerExistsError: If the question already has an answer.
        """
        with self._lock:
            enrollment = self._find(enrollment_id)
            self._check_new_answer(enrollment, question_id)
            return enrollment.language

    @staticmethod
    def _check_new_answer(enrollment: _Enrollment, question_id: str) -> None:
        """Check that an answer may be added to an enrollment; the caller holds the lock.

        Raises:
            UnknownQuestionError: If the question was not assigned to this enrollment.
            AnswerExistsError: If the question already has an answer.
        """
        if question_id not in enrollment.question_ids:
            raise UnknownQuestionError(f"Question {question_id} was not assigned.")
        if question_id in enrollment.answers:
            raise AnswerExistsError(f"Question {question_id} already has an answer.")

    @staticmethod
    def _check_take_sent(enrollment: _Enrollment, take: int) -> None:
        """Check that a name take may be replaced; the caller holds the lock.

        Raises:
            TakeNotFoundError: If no take was sent at that position, counted from 1.
        """
        # The lower bound matters too: a list index of -1 would reach the last take.
        if not 1 <= take <= len(enrollment.name_takes):
            raise TakeNotFoundError(f"Name take {take} was never sent.")

    @staticmethod
    def _check_answer_sent(enrollment: _Enrollment, question_id: str) -> None:
        """Check that an answer may be replaced; the caller holds the lock.

        Raises:
            UnknownQuestionError: If the question was not assigned to this enrollment.
            AnswerNotFoundError: If the question has no answer yet.
        """
        if question_id not in enrollment.question_ids:
            raise UnknownQuestionError(f"Question {question_id} was not assigned.")
        if question_id not in enrollment.answers:
            raise AnswerNotFoundError(f"Question {question_id} has no answer to replace.")

    def _check_complete(self, enrollment: _Enrollment) -> None:
        """Check that an enrollment has everything a profile needs; the caller holds the lock.

        Raises:
            IncompleteEnrollmentError: If there are too few name takes or an assigned question
                has no answer.
        """
        minimum = self._settings.speaker.enrollment_takes.min
        if len(enrollment.name_takes) < minimum:
            raise IncompleteEnrollmentError(
                f"At least {minimum} name takes are needed, got {len(enrollment.name_takes)}."
            )
        missing = [
            question_id
            for question_id in enrollment.question_ids
            if question_id not in enrollment.answers
        ]
        if missing:
            raise IncompleteEnrollmentError(f"Questions without an answer: {', '.join(missing)}.")

    def _analysis(self, heard: str | None = None) -> ClipAnalysis | None:
        """Gather what a step computed on its clip, only while demo mode is on.

        Args:
            heard: Text recognized in the clip, or None when it is not transcribed.

        Returns:
            The analysis, or None when demo mode is off.
        """
        return ClipAnalysis(heard=heard) if self._demo_mode() else None

    def _prepare(self, data: bytes) -> _Clip:
        """Decode an upload, check its length, remove its silence and measure its prosody.

        Args:
            data: The uploaded audio file.

        Returns:
            The trimmed speech and its prosodic features; the upload itself is not kept.

        Raises:
            InvalidClipError: If the file is unreadable, too long or its prosody cannot be
                measured.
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
        speech = self._vad.trim(decoded)
        try:
            features = self._stress.features(speech)
        except StressDetectorError as error:
            raise InvalidClipError("The prosody of the clip cannot be measured.") from error
        return _Clip(speech=speech, features=features)

    def _prepare_answer(
        self, question_id: str, language: Language, data: bytes
    ) -> tuple[_Answer, str]:
        """Check an answer upload and reduce it to its hash, voice embedding and features.

        Args:
            question_id: The question answered.
            language: Language in which the answer is transcribed and normalized.
            data: The uploaded audio file.

        Returns:
            The answer hashed with a fresh salt, which keeps neither the transcript nor the
            audio, and the text heard, only for the reply in demo mode.

        Raises:
            InvalidClipError: If the clip is unreadable, too long or cannot be analysed;
                `SilentClipError` or `ClipTooShortError` if it holds no or too little speech.
            EmptyAnswerError: If no words are recognized in the answer.
        """
        clip = self._prepare(data)
        heard = self._transcriber.transcribe(clip.speech, language).text
        normalized = normalize_answer(heard, language)
        if not normalized:
            raise EmptyAnswerError("No words were recognized in the answer.")
        salt = self._hasher.new_salt()
        stored = StoredAnswer(
            question_id=question_id,
            answer_hash=self._hasher.hash(normalized, salt),
            salt=salt,
            embedding_ciphertext=self._cipher.encrypt(self._embed(clip.speech)),
        )
        return _Answer(stored=stored, features=clip.features), heard

    def _embed(self, speech: AudioClip) -> Embedding:
        """Compute the voice embedding of a trimmed clip.

        Raises:
            InvalidClipError: If the encoder cannot embed the clip.
        """
        try:
            return self._encoder.embed(speech)
        except SpeakerEncoderError as error:
            raise InvalidClipError("No voice embedding can be computed from the clip.") from error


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


def _text(question: Question, language: Language) -> str:
    """Return the text of a question in the given language.

    Args:
        question: A question of the pool.
        language: A supported language code.

    Returns:
        The question as the user reads it in `language`.
    """
    return question.text_en if language == "en" else question.text_it


def _drop_clips(enrollment: _Enrollment) -> None:
    """Drop the name takes and answers of an enrollment that is no longer in progress.

    Args:
        enrollment: The enrollment, already removed from the enrollments in progress.
    """
    enrollment.name_takes.clear()
    enrollment.answers.clear()


def _baseline(features: Sequence[Mapping[str, float]]) -> Embedding:
    """Average the prosodic features of the calm clips into the stored baseline.

    The baseline is stored as an `Embedding`, which has no feature names: its values follow
    the sorted feature names, so verification rebuilds the mapping from
    `sorted(stress.features(clip))` in the same order.

    Args:
        features: Features of every accepted clip, at least one, all with the same names.

    Returns:
        The per-feature mean, in sorted feature-name order, with model `PROSODY_BASELINE_MODEL`.
    """
    names = sorted(features[0])
    means = tuple(math.fsum(clip[name] for clip in features) / len(features) for name in names)
    return Embedding(values=means, model=PROSODY_BASELINE_MODEL)
