"""Admin use case: manage enrolled users and the runtime options of the system.

The admin panel lists and deletes users, reads the step-up and decision thresholds, changes
them, turns demo mode on or off and switches the Whisper engine. Every runtime change only
replaces the settings held in memory by this service: the configuration file is never
rewritten, so a restart goes back to the values in the file.

The admin is not authenticated: the panel is meant for the local demo only.
"""

import logging
import threading
from collections.abc import Collection, Sequence
from dataclasses import dataclass, replace

from sesame.config import (
    AsrEngine,
    ConfigError,
    Settings,
    with_demo_mode,
    with_thresholds,
)
from sesame.domain.models import Language
from sesame.ports.crypto import NameCipher
from sesame.ports.storage import ProfileStore

logger = logging.getLogger(__name__)


class AdminError(Exception):
    """Raised when an admin request cannot be carried out."""


class InvalidThresholdsError(AdminError):
    """Raised when new thresholds are not finite or `t_low` exceeds `t_high`."""


class EngineUnavailableError(AdminError):
    """Raised when the requested Whisper engine cannot run on this machine."""


@dataclass(frozen=True)
class EnrolledUser:
    """An enrolled user as shown in the admin list.

    Attributes:
        id: Identifier of the profile, used to delete it.
        name: Normalized claimed name, decrypted only to be shown.
        language: The user's preferred language.
    """

    id: str
    name: str
    language: Language


@dataclass(frozen=True)
class Thresholds:
    """Thresholds of the step-up and of the final decision.

    Attributes:
        t_low: Identity score on the name below which the most questions are asked.
        t_high: Identity score on the name at or above which the fewest questions are asked.
        t_final: Fused identity score needed to accept.
        t_voice: Voice score needed to accept, checked on its own before the fusion, in (0, 1].
    """

    t_low: float
    t_high: float
    t_final: float
    t_voice: float


class AdminService:
    """Manages enrolled users and the runtime options, kept in memory only."""

    def __init__(
        self,
        settings: Settings,
        profiles: ProfileStore,
        name_cipher: NameCipher,
        available_engines: Collection[AsrEngine],
    ) -> None:
        """Create the service on top of the loaded settings and the stores.

        Args:
            settings: Settings loaded from the configuration file, the starting point of
                every runtime change.
            profiles: Store of the enrolled profiles.
            name_cipher: Cipher of the claimed names, to show them in the list.
            available_engines: Whisper engines that can run on this machine; the wiring
                knows them because `mlx_whisper` exists only on Apple Silicon.
        """
        self._settings: Settings = settings
        self._profiles: ProfileStore = profiles
        self._name_cipher: NameCipher = name_cipher
        self._available_engines: frozenset[AsrEngine] = frozenset(available_engines)
        # Admin requests may arrive on different worker threads: each change reads the
        # current settings and replaces them, which must not interleave.
        self._lock: threading.Lock = threading.Lock()

    @property
    def settings(self) -> Settings:
        """Return the current settings, runtime changes included."""
        with self._lock:
            return self._settings

    def list_users(self) -> Sequence[EnrolledUser]:
        """List the enrolled users with their names decrypted for display.

        Returns:
            One entry per stored profile, sorted by name; empty if nobody is enrolled.

        Raises:
            DecryptionError: If a stored name cannot be decrypted with the current key.
            StorageError: If the profiles cannot be read.
        """
        users = [
            EnrolledUser(
                id=profile.id,
                name=self._name_cipher.decrypt_name(profile.name_ciphertext),
                language=profile.language,
            )
            for profile in self._profiles.list_profiles()
        ]
        # Sort by name, then identifier, so the panel shows a stable order whatever the store.
        return tuple(sorted(users, key=lambda user: (user.name, user.id)))

    def delete_user(self, profile_id: str) -> None:
        """Delete an enrolled user, profile and answers.

        Attempts and lockout state are kept by the store, so deleting a user does not reset
        the lock of a name that is being attacked.

        Args:
            profile_id: Identifier of the profile to delete.

        Raises:
            ProfileNotFoundError: If no stored profile has that identifier.
            StorageError: If the store cannot be written.
        """
        self._profiles.delete(profile_id)
        logger.info("Deleted profile %s.", profile_id)

    def thresholds(self) -> Thresholds:
        """Read the current step-up and decision thresholds.

        Returns:
            The thresholds in use, runtime changes included.
        """
        verification = self.settings.verification
        return Thresholds(
            t_low=verification.t_low,
            t_high=verification.t_high,
            t_final=verification.t_final,
            t_voice=verification.t_voice,
        )

    def set_thresholds(
        self,
        *,
        t_low: float | None = None,
        t_high: float | None = None,
        t_final: float | None = None,
        t_voice: float | None = None,
    ) -> Thresholds:
        """Change some of the thresholds, in memory only.

        Thresholds left as None keep their current value. If the new values are invalid,
        nothing changes.

        Args:
            t_low: New lower step-up threshold.
            t_high: New upper step-up threshold.
            t_final: New threshold on the fused identity score.
            t_voice: New threshold on the voice score alone, in (0, 1].

        Returns:
            The thresholds in use after the change.

        Raises:
            InvalidThresholdsError: If a value is not finite, `t_low` would exceed `t_high`,
                `t_voice` is outside (0, 1], or the answers and digits weights alone would
                reach `t_final`.
        """
        with self._lock:
            try:
                self._settings = with_thresholds(
                    self._settings,
                    t_low=t_low,
                    t_high=t_high,
                    t_final=t_final,
                    t_voice=t_voice,
                )
            except ConfigError as error:
                raise InvalidThresholdsError(str(error)) from error
        logger.info("Thresholds changed at runtime.")
        return self.thresholds()

    def set_demo_mode(self, enabled: bool) -> None:
        """Turn demo mode on or off, in memory only.

        Args:
            enabled: Whether responses show scores, thresholds and checks.
        """
        with self._lock:
            self._settings = with_demo_mode(self._settings, enabled)
        logger.info("Demo mode turned %s.", "on" if enabled else "off")

    def available_engines(self) -> Sequence[AsrEngine]:
        """List the Whisper engines that can run on this machine.

        Returns:
            The available engines, sorted by name.
        """
        return tuple(sorted(self._available_engines))

    def switch_engine(self, engine: str) -> AsrEngine:
        """Switch the Whisper engine used for new transcriptions, in memory only.

        Args:
            engine: Name of the engine, one of `available_engines()`.

        Returns:
            The engine now in use.

        Raises:
            EngineUnavailableError: If the engine is unknown or cannot run on this machine.
        """
        chosen = self._find_available(engine)
        with self._lock:
            self._settings = replace(self._settings, asr=replace(self._settings.asr, engine=chosen))
        logger.info("Whisper engine switched to %s.", chosen)
        return chosen

    def _find_available(self, engine: str) -> AsrEngine:
        """Return the available engine with the given name.

        Raises:
            EngineUnavailableError: If no available engine has that name.
        """
        for option in self._available_engines:
            if option == engine:
                return option
        raise EngineUnavailableError(f"Whisper engine '{engine}' is not available here.")
