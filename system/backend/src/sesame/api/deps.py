"""Dependency wiring: build the adapters and the services from the settings.

This is the only module of the API that imports adapters. It reads the profile from the
settings and builds one instance of every port, then the services on top of them. The result
is a `Container` stored on the app at startup; routers reach the services through the FastAPI
dependencies defined here, never by building anything themselves.

The real adapters are imported only when the real profile is built: their libraries come from
optional extras, so the fake profile and the OpenAPI export work without them.

The Whisper engine can be switched from the admin panel while the server runs. The real profile
therefore loads every engine that can run on this machine at startup, and sends each
transcription to the engine of the current settings.

The verification service keeps the settings it is built with, while thresholds and demo mode
change at runtime in the admin service. It is therefore rebuilt whenever the admin service
replaces its settings, on the same session repository, so the sessions in progress survive.

On Intel Macs, torch and faster-whisper each bundle their own OpenMP runtime. The real profile
therefore allows the duplicate runtime there and loads Whisper before any torch model, the only
order in which both run in one process.
"""

import logging
import os
import platform
import random
import threading
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import dataclass

from fastapi import Request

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
from sesame.config import AsrEngine, Settings, StorageBackend, load_question_pool
from sesame.domain.models import AudioClip, Language, Question, Transcript
from sesame.ports.antispoof import SpoofDetector, SpoofDetectorError
from sesame.ports.asr import Transcriber
from sesame.ports.audio import AudioDecoder, VoiceActivityDetector
from sesame.ports.crypto import AnswerHasher, EmbeddingCipher, NameCipher, NameKeyer
from sesame.ports.prosody import StressDetector
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from sesame.ports.storage import AttemptStore, ProfileStore, StorageError
from sesame.services.admin import AdminService
from sesame.services.enrollment import EnrollmentService
from sesame.services.verification import SessionRepository, VerificationService

logger = logging.getLogger(__name__)

# mlx-whisper is installed only on Apple Silicon, as the marker in pyproject.toml says.
_MLX_SYSTEM = "Darwin"
_MLX_MACHINE = "arm64"
# Joins the names of the loaded transcribers into the name of the routing transcriber.
_NAME_SEPARATOR = "+"
# Intel Macs run torch 2.2, whose OpenMP runtime clashes with the one of ctranslate2.
_INTEL_MAC_SYSTEM = "Darwin"
_INTEL_MAC_MACHINE = "x86_64"
# Variable of the Intel OpenMP runtime that lets a second copy of it start instead of aborting.
_DUPLICATE_OPENMP_VARIABLE = "KMP_DUPLICATE_LIB_OK"
_DUPLICATE_OPENMP_ALLOWED = "TRUE"


class WiringError(Exception):
    """Raised when the adapters of the configured profile cannot be built."""


class ContainerMissingError(WiringError):
    """Raised when a request arrives before the app has built its container."""


class EngineNotLoadedError(WiringError):
    """Raised when a transcription asks for a Whisper engine that was not loaded at startup."""


class EngineRoutedTranscriber:
    """Sends each transcription to the Whisper engine named by the current settings.

    Every engine is loaded before the first request, so switching engines never loads a model
    while a user waits for an answer.

    Attributes:
        name: Names of the loaded transcribers joined by `+`, used in logs; the protocol needs a
            fixed name, while the engine in use can change at every transcription.
    """

    def __init__(
        self, transcribers: Mapping[AsrEngine, Transcriber], engine: Callable[[], AsrEngine]
    ) -> None:
        """Route between transcribers that are already loaded.

        Args:
            transcribers: One loaded transcriber per engine that can run on this machine.
            engine: Returns the engine of the current settings; called at every transcription.
        """
        self._transcribers: dict[AsrEngine, Transcriber] = dict(transcribers)
        self._engine: Callable[[], AsrEngine] = engine
        self.name: str = _NAME_SEPARATOR.join(
            transcriber.name for transcriber in self._transcribers.values()
        )

    def transcribe(self, clip: AudioClip, language: Language) -> Transcript:
        """Transcribe a clip with the engine of the current settings.

        Args:
            clip: Mono audio at the configured rate (16 kHz by default).
            language: Language the user is expected to speak.

        Returns:
            The transcript of the engine in use, as its transcriber returns it.

        Raises:
            EngineNotLoadedError: If the engine in use was not loaded at startup.
        """
        return self._current().transcribe(clip, language)

    @property
    def name_in_use(self) -> str:
        """Name of the transcriber of the engine in use now.

        Raises:
            EngineNotLoadedError: If the engine in use was not loaded at startup.
        """
        return self._current().name

    def _current(self) -> Transcriber:
        """Return the loaded transcriber of the engine in use.

        Raises:
            EngineNotLoadedError: If the engine in use was not loaded at startup.
        """
        engine = self._engine()
        transcriber = self._transcribers.get(engine)
        if transcriber is None:
            # No fallback to another engine: its transcripts would differ from the chosen one.
            raise EngineNotLoadedError(f"Whisper engine '{engine}' was not loaded at startup.")
        return transcriber


@dataclass(frozen=True)
class Adapters:
    """One implementation of every port, shared by all the services.

    Attributes:
        decoder: Decodes uploaded audio files into mono clips.
        vad: Finds and trims speech in a clip.
        encoder: Turns speech into voiceprints.
        transcriber: Turns speech into text with word timestamps.
        spoof_detector: Scores how likely a clip is bona fide.
        stress_detector: Compares the prosody of a clip with the calm baseline.
        embedding_cipher: Encrypts voiceprints and prosodic baselines.
        answer_hasher: Hashes expected answers with a salt.
        name_keyer: Reduces claimed names to keyed hashes used for lookup.
        name_cipher: Encrypts claimed names for the admin list.
        profiles: Store of the enrolled profiles.
        attempts: Store of the verification attempts and of the lockout state.
    """

    decoder: AudioDecoder
    vad: VoiceActivityDetector
    encoder: SpeakerEncoder
    transcriber: Transcriber
    spoof_detector: SpoofDetector
    stress_detector: StressDetector
    embedding_cipher: EmbeddingCipher
    answer_hasher: AnswerHasher
    name_keyer: NameKeyer
    name_cipher: NameCipher
    profiles: ProfileStore
    attempts: AttemptStore


@dataclass(frozen=True)
class ModelNames:
    """Names of the models in use, as each adapter calls its own.

    Attributes:
        speaker: Speaker encoder.
        asr: Speech recognizer of the engine in use.
        antispoof: Anti-spoofing detector.
        prosody: Stress detector.
    """

    speaker: str
    asr: str
    antispoof: str
    prosody: str


class VerificationServiceHolder:
    """Keeps the verification service in step with the settings of the admin service.

    The service reads thresholds and demo mode from the settings it is built with, and the admin
    service replaces its settings at every runtime change. The holder builds a new service the
    first time it is asked after such a change, on the same session repository and the same
    source of randomness, so a verification in progress goes on with the new settings. A request
    already running finishes on the service it was given; only two steps of one session sent at
    the very moment of a change could run on two services at once, which a single client that
    waits for each answer never does.
    """

    def __init__(
        self, build: Callable[[Settings], VerificationService], admin: AdminService
    ) -> None:
        """Build the first service from the current settings.

        Args:
            build: Builds a verification service for the given settings.
            admin: Admin use case holding the current settings.

        Raises:
            InvalidPoolError: If the question pool cannot hold an assigned and a decoy set.
        """
        self._build: Callable[[Settings], VerificationService] = build
        self._admin: AdminService = admin
        # Two requests arriving after a change must not both rebuild the service.
        self._lock: threading.Lock = threading.Lock()
        self._settings: Settings = admin.settings
        self._service: VerificationService = build(self._settings)

    def current(self) -> VerificationService:
        """Return the service built on the current settings, rebuilding it after a change.

        Returns:
            The verification service of the settings the admin service holds now.
        """
        settings = self._admin.settings
        with self._lock:
            # The admin service replaces the frozen settings instead of changing them, so an
            # identity check is enough to see a change.
            if settings is not self._settings:
                self._service = self._build(settings)
                self._settings = settings
                logger.info("Rebuilt the verification service on the new settings.")
            return self._service


@dataclass(frozen=True)
class Container:
    """Everything the routers need, built once when the app starts.

    The settings are not kept here: thresholds, demo mode and the Whisper engine change at runtime
    in the admin service, so `get_settings` is the only way to read them.

    Attributes:
        adapters: The adapters of the configured profile.
        admin: Admin use case; it holds the settings, runtime changes included.
        enrollment: Enrollment use case; it keeps the enrollments in progress in memory.
        verifications: Holds the verification use case on the current settings.
    """

    adapters: Adapters
    admin: AdminService
    enrollment: EnrollmentService
    verifications: VerificationServiceHolder

    @property
    def verification(self) -> VerificationService:
        """Verification use case on the current settings; it keeps the sessions in memory."""
        return self.verifications.current()


def models_in_use(adapters: Adapters) -> ModelNames:
    """Read the names of the models in use now, after any switch of the Whisper engine.

    Args:
        adapters: The adapters of the configured profile.

    Returns:
        The name of each model.

    Raises:
        EngineNotLoadedError: If the Whisper engine in use was not loaded at startup.
    """
    transcriber = adapters.transcriber
    return ModelNames(
        speaker=adapters.encoder.name,
        # The routing transcriber is named after every engine it holds, not the one in use.
        asr=(
            transcriber.name_in_use
            if isinstance(transcriber, EngineRoutedTranscriber)
            else transcriber.name
        ),
        antispoof=adapters.spoof_detector.name,
        prosody=adapters.stress_detector.name,
    )


def available_engines() -> tuple[AsrEngine, ...]:
    """List the Whisper engines that can run on this machine.

    Returns:
        `faster_whisper` everywhere, plus `mlx_whisper` on Apple Silicon.
    """
    if platform.system() == _MLX_SYSTEM and platform.machine() == _MLX_MACHINE:
        return ("faster_whisper", "mlx_whisper")
    return ("faster_whisper",)


def allow_duplicate_openmp(environ: MutableMapping[str, str]) -> bool:
    """Let a second OpenMP runtime start on Intel Macs, unless the variable is already set.

    torch and ctranslate2 (faster-whisper) each bundle their own `libiomp5`, and on Intel Macs
    the second one to start aborts the process with OMP error #15. The runtime reads the
    variable when it starts, so this must run before the first model is loaded. Newer torch
    builds on Windows and Apple Silicon do not clash, so nothing changes there.

    Args:
        environ: Environment to update, `os.environ` for the server process.

    Returns:
        Whether the variable was set here; `False` on other machines or if it was already set.
    """
    if platform.system() != _INTEL_MAC_SYSTEM or platform.machine() != _INTEL_MAC_MACHINE:
        return False
    if _DUPLICATE_OPENMP_VARIABLE in environ:
        return False
    environ[_DUPLICATE_OPENMP_VARIABLE] = _DUPLICATE_OPENMP_ALLOWED
    logger.info("Allowed a duplicate OpenMP runtime on this Intel Mac.")
    return True


def build_fake_adapters(settings: Settings) -> Adapters:
    """Build the deterministic fake adapters and the in-memory stores.

    They need no model, no key and no network, so the API runs offline. The same fake
    transcriber stands for every Whisper engine, so switching engines changes nothing here.

    Args:
        settings: Loaded settings; only the audio limits are read.

    Returns:
        A fresh set of adapters with empty stores.
    """
    return Adapters(
        decoder=FakeAudioDecoder(),
        vad=FakeVoiceActivityDetector(margin_s=settings.audio.vad_margin_s),
        encoder=FakeSpeakerEncoder(),
        transcriber=FakeTranscriber(),
        spoof_detector=FakeSpoofDetector(),
        stress_detector=FakeStressDetector(),
        embedding_cipher=FakeEmbeddingCipher(),
        answer_hasher=FakeAnswerHasher(),
        name_keyer=FakeNameKeyer(),
        name_cipher=FakeNameCipher(),
        profiles=MemoryProfileStore(),
        attempts=MemoryAttemptStore(),
    )


def build_speaker_encoder(settings: Settings) -> SpeakerEncoder:
    """Load the speaker model named by `speaker.encoder`.

    Args:
        settings: Loaded settings; the weights are read from `paths.models_dir`.

    Returns:
        The ECAPA-TDNN or the GMM-UBM encoder.

    Raises:
        SpeakerEncoderError: If the weights or the UBM are missing or invalid.
    """
    if settings.speaker.encoder == "gmm_ubm":
        from sesame.adapters.speaker.gmm_ubm import GmmUbmSpeakerEncoder, default_ubm_path

        return GmmUbmSpeakerEncoder(default_ubm_path(settings.paths))
    from sesame.adapters.speaker.ecapa import EcapaSpeakerEncoder

    return EcapaSpeakerEncoder(settings.paths)


def build_transcriber(settings: Settings, engine: AsrEngine) -> Transcriber:
    """Load the Whisper model with the given engine.

    There is no fallback: if the engine cannot run here, the error says so instead of silently
    switching to another engine, whose results would differ.

    Args:
        settings: Loaded settings; the model is `asr.model`, read from `paths.models_dir`.
        engine: Whisper implementation to load.

    Returns:
        The faster-whisper or the mlx-whisper transcriber.

    Raises:
        EngineUnavailableError: If the engine is `mlx_whisper` and this is not an Apple Silicon Mac.
        FileNotFoundError: If the Whisper weights are missing.
    """
    if engine == "mlx_whisper":
        from sesame.adapters.asr.mlx_whisper import MlxWhisperTranscriber

        return MlxWhisperTranscriber(settings.asr, settings.paths)
    from sesame.adapters.asr.faster_whisper import FasterWhisperTranscriber

    return FasterWhisperTranscriber(settings.asr, settings.paths)


def engines_to_load(configured: AsrEngine) -> tuple[AsrEngine, ...]:
    """List the Whisper engines to load at startup, the configured one first.

    The configured engine is always included, even where it cannot run, so that loading it
    stops the app with the adapter's error instead of silently using another engine.

    Args:
        configured: The engine named by `asr.engine` in the settings.

    Returns:
        The configured engine, then the other engines available on this machine.
    """
    others: tuple[AsrEngine, ...] = tuple(
        engine for engine in available_engines() if engine != configured
    )
    return (configured, *others)


def build_transcribers(settings: Settings) -> dict[AsrEngine, Transcriber]:
    """Load one transcriber per Whisper engine the admin panel can switch to.

    Args:
        settings: Loaded settings; the configured engine is `asr.engine`.

    Returns:
        The loaded transcribers, by engine.

    Raises:
        EngineUnavailableError: If the configured engine cannot run on this machine.
        FileNotFoundError: If the Whisper weights of an engine are missing.
    """
    return {
        engine: build_transcriber(settings, engine)
        for engine in engines_to_load(settings.asr.engine)
    }


def build_stores(backend: StorageBackend) -> tuple[ProfileStore, AttemptStore]:
    """Build the profile and attempt stores of the backend named by `storage.backend`.

    Args:
        backend: `memory` for stores lost when the server stops, `supabase` for the database.

    Returns:
        The profile store and the attempt store.

    Raises:
        StorageError: If the Supabase variables are missing or the client cannot be built.
    """
    if backend == "memory":
        return MemoryProfileStore(), MemoryAttemptStore()
    from sesame.adapters.storage.supabase_attempts import SupabaseAttemptStore
    from sesame.adapters.storage.supabase_profiles import SupabaseProfileStore

    return SupabaseProfileStore.from_environment(), SupabaseAttemptStore.from_environment()


def _build_real_adapters_unchecked(settings: Settings, engine: Callable[[], AsrEngine]) -> Adapters:
    """Build the real adapters, letting the errors of each adapter through.

    Args:
        settings: Loaded settings.
        engine: Returns the Whisper engine of the current settings.

    Returns:
        The real adapters, every model loaded.
    """
    from sesame.adapters.antispoof.aasist import AasistSpoofDetector
    from sesame.adapters.audio.decoder import SoundfileAudioDecoder
    from sesame.adapters.audio.silero import SileroVoiceActivityDetector
    from sesame.adapters.crypto.fernet_scrypt import (
        FernetEmbeddingCipher,
        FernetNameCipher,
        HmacNameKeyer,
        ScryptAnswerHasher,
        load_encryption_key,
    )
    from sesame.adapters.prosody.egemaps import EgemapsStressDetector

    # The key is read first: without it nothing can be stored, so there is no point in waiting
    # for the models to load.
    key = load_encryption_key()
    profiles, attempts = build_stores(settings.storage.backend)
    allow_duplicate_openmp(os.environ)
    # Whisper is loaded before Silero, ECAPA and AASIST: on Intel Macs, building the
    # faster-whisper model after any torch model ends in a segmentation fault.
    transcribers = build_transcribers(settings)
    return Adapters(
        decoder=SoundfileAudioDecoder(),
        vad=SileroVoiceActivityDetector(settings.paths, settings.audio.vad_margin_s),
        encoder=build_speaker_encoder(settings),
        transcriber=EngineRoutedTranscriber(transcribers, engine),
        spoof_detector=AasistSpoofDetector(settings.paths, settings.audio),
        stress_detector=EgemapsStressDetector(),
        embedding_cipher=FernetEmbeddingCipher(key),
        answer_hasher=ScryptAnswerHasher(settings.security.scrypt),
        name_keyer=HmacNameKeyer(key),
        name_cipher=FernetNameCipher(key),
        profiles=profiles,
        attempts=attempts,
    )


def _adapter_errors() -> tuple[type[Exception], ...]:
    """List the errors the real adapters raise when something they load is missing.

    Returns:
        The error classes, each worded by its adapter to name what is missing and how to get it.

    Raises:
        ImportError: If the library of an adapter is not installed.
    """
    from sesame.adapters.asr.mlx_whisper import EngineUnavailableError
    from sesame.adapters.crypto.fernet_scrypt import KeyMissingError

    return (
        EngineUnavailableError,
        FileNotFoundError,
        KeyMissingError,
        SpeakerEncoderError,
        SpoofDetectorError,
        StorageError,
    )


def _missing_library(error: ImportError) -> WiringError:
    """Turn a failed import of an adapter library into a startup error.

    Args:
        error: The error of the import.

    Returns:
        The error to raise, naming the library and the command that installs it.
    """
    return WiringError(
        f"A library of the real profile is not installed ({error.name}): run "
        "`uv sync --all-extras` in system/backend."
    )


def build_real_adapters(settings: Settings, engine: Callable[[], AsrEngine]) -> Adapters:
    """Build the adapters on the real models, the real cryptography and the configured storage.

    Every model is loaded here, once, so a missing file stops the app at startup instead of
    failing the first verification. Every Whisper engine available here is loaded too, and the
    transcriber uses the one `engine` returns at each transcription.

    Args:
        settings: Loaded settings: speaker encoder, Whisper engine and storage backend.
        engine: Returns the Whisper engine of the current settings, runtime changes included.

    Returns:
        The real adapters.

    Raises:
        WiringError: If a library, a model, the encryption key or the database settings are
            missing; the message names what is missing and how to get it.
    """
    try:
        expected = _adapter_errors()
    except ImportError as error:
        raise _missing_library(error) from error
    try:
        adapters = _build_real_adapters_unchecked(settings, engine)
    except ImportError as error:
        raise _missing_library(error) from error
    except expected as error:
        # The adapters word their messages for this moment: they name the missing model or
        # variable and the command that provides it, and never include a key.
        raise WiringError(str(error)) from error
    logger.info(
        "Loaded the real adapters: %s encoder, %s engines, %s storage.",
        settings.speaker.encoder,
        ", ".join(engines_to_load(settings.asr.engine)),
        settings.storage.backend,
    )
    return adapters


def build_adapters(settings: Settings, engine: Callable[[], AsrEngine] | None = None) -> Adapters:
    """Build the adapters of the profile named in the settings.

    Args:
        settings: Loaded settings.
        engine: Returns the Whisper engine of the current settings; when omitted, the engine
            stays the one of `settings`.

    Returns:
        The adapters of the configured profile.

    Raises:
        WiringError: If the profile is `real` and one of its adapters cannot be built.
    """
    if settings.profile == "real":
        configured = settings.asr.engine
        return build_real_adapters(settings, engine or (lambda: configured))
    return build_fake_adapters(settings)


def build_enrollment_service(
    settings: Settings,
    adapters: Adapters,
    pool: Sequence[Question],
    demo_mode: Callable[[], bool] | None = None,
) -> EnrollmentService:
    """Build the enrollment use case on top of the adapters.

    The service keeps the settings it is given: it reads only the audio limits and the
    numbers of takes and questions, none of which the admin panel changes at runtime. Demo mode
    does change, so it is read through `demo_mode`.

    Args:
        settings: Loaded settings.
        adapters: The adapters of the configured profile.
        pool: The questions of the pool, as loaded at startup.
        demo_mode: Tells whether demo mode is on now; the value in `settings` if omitted.

    Returns:
        The enrollment service, with no enrollment in progress.
    """
    return EnrollmentService(
        encoder=adapters.encoder,
        transcriber=adapters.transcriber,
        decoder=adapters.decoder,
        vad=adapters.vad,
        stress=adapters.stress_detector,
        store=adapters.profiles,
        cipher=adapters.embedding_cipher,
        hasher=adapters.answer_hasher,
        name_keyer=adapters.name_keyer,
        name_cipher=adapters.name_cipher,
        settings=settings,
        # Questions are assigned from the operating system's randomness, so the questions of a
        # user cannot be predicted from earlier enrollments.
        rng=random.SystemRandom(),
        pool=pool,
        demo_mode=demo_mode,
    )


def build_verification_service(
    settings: Settings,
    adapters: Adapters,
    pool: Sequence[Question],
    sessions: SessionRepository,
    rng: random.Random,
    demo_mode: Callable[[], bool] | None = None,
) -> VerificationService:
    """Build the verification use case on top of the adapters.

    Args:
        settings: Settings to use, runtime changes included.
        adapters: The adapters of the configured profile.
        pool: The questions of the pool, as loaded at startup.
        sessions: Repository of the sessions, shared by every service built for the app.
        rng: Source of randomness for the questions asked.
        demo_mode: Tells whether demo mode is on now, even for a request that started before a
            change; the value in `settings` if omitted.

    Returns:
        The verification service.

    Raises:
        InvalidPoolError: If the pool cannot hold an assigned and a decoy set of questions.
    """
    return VerificationService(
        encoder=adapters.encoder,
        transcriber=adapters.transcriber,
        decoder=adapters.decoder,
        vad=adapters.vad,
        stress=adapters.stress_detector,
        spoof=adapters.spoof_detector,
        profiles=adapters.profiles,
        attempts=adapters.attempts,
        cipher=adapters.embedding_cipher,
        hasher=adapters.answer_hasher,
        name_keyer=adapters.name_keyer,
        settings=settings,
        pool=pool,
        rng=rng,
        sessions=sessions,
        demo_mode=demo_mode,
    )


def build_verification_holder(
    adapters: Adapters, admin: AdminService, pool: Sequence[Question]
) -> VerificationServiceHolder:
    """Build the holder of the verification use case, on the settings of the admin service.

    Args:
        adapters: The adapters of the configured profile.
        admin: Admin use case holding the current settings.
        pool: The questions of the pool, as loaded at startup.

    Returns:
        The holder, with a service built on the current settings and no session in progress.

    Raises:
        InvalidPoolError: If the pool cannot hold an assigned and a decoy set of questions.
    """
    sessions = SessionRepository()
    # Questions and decoys are drawn from the operating system's randomness, so the questions
    # asked cannot be predicted from earlier verifications.
    rng = random.SystemRandom()

    def build(settings: Settings) -> VerificationService:
        return build_verification_service(
            settings, adapters, pool, sessions, rng, lambda: admin.settings.demo_mode
        )

    return VerificationServiceHolder(build, admin)


def build_container(settings: Settings) -> Container:
    """Build the adapters and the services from the settings.

    Args:
        settings: Loaded settings.

    Returns:
        The container used by every request of the app.

    Raises:
        WiringError: If the adapters of the configured profile cannot be built.
        ConfigError: If the question pool cannot be loaded or does not match the settings.
        InvalidPoolError: If the question pool cannot hold an assigned and a decoy set.
    """

    def current_engine() -> AsrEngine:
        # The admin service holds the runtime changes, the engine included. It needs the stores,
        # so it is built after the adapters; this runs only during a transcription, by then.
        return admin.settings.asr.engine

    adapters = build_adapters(settings, current_engine)
    pool = load_question_pool(settings.questions.pool_size)
    admin = AdminService(
        settings=settings,
        profiles=adapters.profiles,
        name_cipher=adapters.name_cipher,
        available_engines=available_engines(),
    )
    enrollment = build_enrollment_service(
        settings, adapters, pool, lambda: admin.settings.demo_mode
    )
    verifications = build_verification_holder(adapters, admin, pool)
    logger.info("Wired the %s profile.", settings.profile)
    return Container(
        adapters=adapters, admin=admin, enrollment=enrollment, verifications=verifications
    )


def get_container(request: Request) -> Container:
    """Return the container built at startup, as a FastAPI dependency.

    Args:
        request: The incoming request, whose app holds the container.

    Returns:
        The container of the app.

    Raises:
        ContainerMissingError: If the app has not been started yet.
    """
    container: object = getattr(request.app.state, "container", None)
    if not isinstance(container, Container):
        raise ContainerMissingError("The app received a request before it was started.")
    return container


def get_settings(request: Request) -> Settings:
    """Return the current settings, runtime changes from the admin panel included.

    Args:
        request: The incoming request.

    Returns:
        The settings in use.

    Raises:
        ContainerMissingError: If the app has not been started yet.
    """
    return get_container(request).admin.settings


def get_model_names(request: Request) -> ModelNames:
    """Return the names of the models in use, as a FastAPI dependency.

    Args:
        request: The incoming request.

    Returns:
        The name of each model, after any switch of the Whisper engine.

    Raises:
        ContainerMissingError: If the app has not been started yet.
        EngineNotLoadedError: If the Whisper engine in use was not loaded at startup.
    """
    return models_in_use(get_container(request).adapters)


def get_admin_service(request: Request) -> AdminService:
    """Return the admin use case, as a FastAPI dependency.

    Args:
        request: The incoming request.

    Returns:
        The admin service of the app.

    Raises:
        ContainerMissingError: If the app has not been started yet.
    """
    return get_container(request).admin


def get_enrollment_service(request: Request) -> EnrollmentService:
    """Return the enrollment use case, as a FastAPI dependency.

    Args:
        request: The incoming request.

    Returns:
        The enrollment service of the app.

    Raises:
        ContainerMissingError: If the app has not been started yet.
    """
    return get_container(request).enrollment


def get_verification_service(request: Request) -> VerificationService:
    """Return the verification use case on the current settings, as a FastAPI dependency.

    Args:
        request: The incoming request.

    Returns:
        The verification service of the app, built on the settings in use.

    Raises:
        ContainerMissingError: If the app has not been started yet.
    """
    return get_container(request).verification
