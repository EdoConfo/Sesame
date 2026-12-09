"""Dependency wiring: build the adapters and the services from the settings.

This is the only module of the API that imports adapters. It reads the profile from the
settings and builds one instance of every port, then the services on top of them. The result
is a `Container` stored on the app at startup; routers reach the services through the FastAPI
dependencies defined here, never by building anything themselves.
"""

import logging
import platform
import random
from collections.abc import Sequence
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
from sesame.config import AsrEngine, Settings, load_question_pool
from sesame.ports.antispoof import SpoofDetector
from sesame.ports.asr import Transcriber
from sesame.ports.audio import AudioDecoder, VoiceActivityDetector
from sesame.ports.crypto import AnswerHasher, EmbeddingCipher, NameCipher, NameKeyer
from sesame.ports.prosody import StressDetector
from sesame.ports.speaker import SpeakerEncoder
from sesame.ports.storage import AttemptStore, ProfileStore
from sesame.services.admin import AdminService
from sesame.services.enrollment import EnrollmentService

logger = logging.getLogger(__name__)

# mlx-whisper is installed only on Apple Silicon, as the marker in pyproject.toml says.
_MLX_SYSTEM = "Darwin"
_MLX_MACHINE = "arm64"


class WiringError(Exception):
    """Raised when the adapters of the configured profile cannot be built."""


class ContainerMissingError(WiringError):
    """Raised when a request arrives before the app has built its container."""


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
class Container:
    """Everything the routers need, built once when the app starts.

    The settings are not kept here: thresholds, demo mode and the Whisper engine change at runtime
    in the admin service, so `get_settings` is the only way to read them.

    Attributes:
        adapters: The adapters of the configured profile.
        admin: Admin use case; it holds the settings, runtime changes included.
        enrollment: Enrollment use case; it keeps the enrollments in progress in memory.
    """

    adapters: Adapters
    admin: AdminService
    enrollment: EnrollmentService


def available_engines() -> tuple[AsrEngine, ...]:
    """List the Whisper engines that can run on this machine.

    Returns:
        `faster_whisper` everywhere, plus `mlx_whisper` on Apple Silicon.
    """
    if platform.system() == _MLX_SYSTEM and platform.machine() == _MLX_MACHINE:
        return ("faster_whisper", "mlx_whisper")
    return ("faster_whisper",)


def build_fake_adapters(settings: Settings) -> Adapters:
    """Build the deterministic fake adapters and the in-memory stores.

    They need no model, no key and no network, so the API runs offline.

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


def build_adapters(settings: Settings) -> Adapters:
    """Build the adapters of the profile named in the settings.

    Args:
        settings: Loaded settings.

    Returns:
        The adapters of the configured profile.

    Raises:
        WiringError: If the profile is `real`, which cannot be wired yet.
    """
    if settings.profile == "fake":
        return build_fake_adapters(settings)
    # TODO(#64): build the real adapters (models and Supabase) for the real profile.
    raise WiringError("The real profile is not available yet; set profile: fake.")


def build_enrollment_service(
    settings: Settings, adapters: Adapters, pool_ids: Sequence[str]
) -> EnrollmentService:
    """Build the enrollment use case on top of the adapters.

    The service keeps the settings it is given: it reads only the audio limits and the
    numbers of takes and questions, none of which the admin panel changes at runtime.

    Args:
        settings: Loaded settings.
        adapters: The adapters of the configured profile.
        pool_ids: Identifiers of the questions in the pool, without repetitions.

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
        pool_ids=pool_ids,
    )


def build_container(settings: Settings) -> Container:
    """Build the adapters and the services from the settings.

    Args:
        settings: Loaded settings.

    Returns:
        The container used by every request of the app.

    Raises:
        WiringError: If the adapters of the configured profile cannot be built.
        ConfigError: If the question pool cannot be loaded or does not match the settings.
    """
    adapters = build_adapters(settings)
    pool = load_question_pool(settings.questions.pool_size)
    admin = AdminService(
        settings=settings,
        profiles=adapters.profiles,
        name_cipher=adapters.name_cipher,
        available_engines=available_engines(),
    )
    enrollment = build_enrollment_service(
        settings, adapters, tuple(question.id for question in pool)
    )
    logger.info("Wired the %s profile.", settings.profile)
    return Container(adapters=adapters, admin=admin, enrollment=enrollment)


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
