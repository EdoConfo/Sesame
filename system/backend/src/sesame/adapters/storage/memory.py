"""In-memory profile and attempt stores, for tests and for the fake profile.

Everything lives in the memory of the process and is lost when it stops, so these stores need
no database, no network and no secret. They keep exactly what the Supabase stores keep: name
keys and ciphertexts, never a name or an answer in clear.
"""

import threading
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from itertools import count

from sesame.domain.models import Outcome, Profile, TrueLabel
from sesame.ports.storage import (
    AttemptNotFoundError,
    InvalidStorageArgumentError,
    ProfileExistsError,
    ProfileNotFoundError,
)

# Prefix of attempt identifiers, so that they cannot be mistaken for profile identifiers.
_ATTEMPT_ID_PREFIX = "attempt-"


class MemoryProfileStore:
    """Keeps the enrolled profiles in a dictionary, unique by identifier and by name key."""

    def __init__(self) -> None:
        """Create an empty store."""
        self._profiles: dict[str, Profile] = {}
        # The development server handles requests in worker threads, so a check followed by a
        # write must not interleave with another request.
        self._lock = threading.Lock()

    def add(self, profile: Profile) -> None:
        """Store a newly enrolled profile.

        Args:
            profile: The profile to store.

        Raises:
            ProfileExistsError: If a stored profile has the same `id` or the same `name_key`.
        """
        with self._lock:
            if profile.id in self._profiles:
                raise ProfileExistsError("A profile with this identifier is already stored.")
            self._require_free_name_key(profile)
            self._profiles[profile.id] = profile

    def get_by_name_key(self, name_key: bytes) -> Profile | None:
        """Find the profile enrolled under a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The profile with that name key, or None if the name is not enrolled.
        """
        with self._lock:
            for profile in self._profiles.values():
                if profile.name_key == name_key:
                    return profile
            return None

    def list_profiles(self) -> Sequence[Profile]:
        """List every stored profile, for the admin panel.

        Returns:
            All stored profiles, in enrollment order; empty if none is stored.
        """
        with self._lock:
            return tuple(self._profiles.values())

    def delete(self, profile_id: str) -> None:
        """Remove a profile and its stored answers, which are part of the profile.

        Args:
            profile_id: Identifier of the profile to remove.

        Raises:
            ProfileNotFoundError: If no stored profile has that identifier.
        """
        with self._lock:
            if self._profiles.pop(profile_id, None) is None:
                raise ProfileNotFoundError("No stored profile has this identifier.")

    def update(self, profile: Profile) -> None:
        """Replace a stored profile, such as after a template update.

        Args:
            profile: The new version of the profile, matched to the stored one by `id`.

        Raises:
            ProfileNotFoundError: If no stored profile has the identifier of `profile`.
            ProfileExistsError: If another stored profile has the name key of `profile`.
        """
        with self._lock:
            if profile.id not in self._profiles:
                raise ProfileNotFoundError("No stored profile has this identifier.")
            self._require_free_name_key(profile)
            self._profiles[profile.id] = profile

    def _require_free_name_key(self, profile: Profile) -> None:
        """Check that no other stored profile uses the name key of `profile`.

        Args:
            profile: The profile about to be stored.

        Raises:
            ProfileExistsError: If a profile with another identifier has the same name key.
        """
        for stored in self._profiles.values():
            if stored.id != profile.id and stored.name_key == profile.name_key:
                raise ProfileExistsError("A profile with this name key is already stored.")


@dataclass(slots=True)
class _Attempt:
    """One logged verification attempt.

    Attributes:
        name_key: Keyed hash of the phonetic form of the normalized claimed name.
        outcome: Final decision of the attempt.
        true_label: Ground truth attached in demo mode, or None while it is unknown.
    """

    name_key: bytes
    outcome: Outcome
    true_label: TrueLabel | None = None


@dataclass(frozen=True, slots=True)
class _LockState:
    """Lockout state of one claimed name, as last saved.

    Attributes:
        failures: Failed attempts counted by the lockout logic, at least 0.
        locked_until: Timezone-aware end of the lock, or None if the name is not locked.
    """

    failures: int
    locked_until: datetime | None


class MemoryAttemptStore:
    """Logs verification attempts and keeps the lockout state of each claimed name in memory.

    Like every attempt store, it keys attempts and lockouts by name key only, so names that are
    not enrolled are logged and locked out like the others.
    """

    def __init__(self) -> None:
        """Create an empty store."""
        self._attempts: dict[str, _Attempt] = {}
        self._locks: dict[bytes, _LockState] = {}
        # Sequential identifiers keep tests repeatable, unlike random ones.
        self._next_number = count(1)
        # The development server handles requests in worker threads.
        self._lock = threading.Lock()

    def record(self, name_key: bytes, outcome: Outcome) -> str:
        """Log the final outcome of a verification attempt.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            outcome: Final decision of the attempt.

        Returns:
            Identifier of the new attempt, unique in the store.
        """
        with self._lock:
            attempt_id = f"{_ATTEMPT_ID_PREFIX}{next(self._next_number)}"
            self._attempts[attempt_id] = _Attempt(name_key=name_key, outcome=outcome)
            return attempt_id

    def set_label(self, attempt_id: str, true_label: TrueLabel) -> None:
        """Attach the ground truth to an attempt, in demo mode only, to measure error rates.

        Args:
            attempt_id: Identifier returned by `record`.
            true_label: The ground truth of the attempt.

        Raises:
            AttemptNotFoundError: If no recorded attempt has that identifier.
        """
        with self._lock:
            attempt = self._attempts.get(attempt_id)
            if attempt is None:
                raise AttemptNotFoundError("No recorded attempt has this identifier.")
            attempt.true_label = true_label

    def label_of(self, attempt_id: str) -> TrueLabel | None:
        """Read the ground truth attached to an attempt.

        Not part of the port, since the services never read labels back: it lets tests see
        what `set_label` stored.

        Args:
            attempt_id: Identifier returned by `record`.

        Returns:
            The label last set with `set_label`, or None if none was set.

        Raises:
            AttemptNotFoundError: If no recorded attempt has that identifier.
        """
        with self._lock:
            attempt = self._attempts.get(attempt_id)
            if attempt is None:
                raise AttemptNotFoundError("No recorded attempt has this identifier.")
            return attempt.true_label

    def failures(self, name_key: bytes) -> int:
        """Read the failure count of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The count last saved with `set_lock`, at least 0; 0 if none was saved.
        """
        with self._lock:
            state = self._locks.get(name_key)
            return 0 if state is None else state.failures

    def set_lock(self, name_key: bytes, failures: int, locked_until: datetime | None) -> None:
        """Save the lockout state of a claimed name, replacing the previous one.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            failures: Failed attempts counted by the lockout logic, at least 0.
            locked_until: Timezone-aware end of the lock, or None if the name is not locked.

        Raises:
            InvalidStorageArgumentError: If `failures` is negative or `locked_until` is not
                timezone-aware.
        """
        if failures < 0:
            raise InvalidStorageArgumentError(f"failures must be at least 0, got {failures}")
        # A naive time would be read in the local zone of whichever machine compares it.
        if locked_until is not None and locked_until.utcoffset() is None:
            raise InvalidStorageArgumentError("locked_until must be timezone-aware")
        with self._lock:
            self._locks[name_key] = _LockState(failures=failures, locked_until=locked_until)

    def locked_until(self, name_key: bytes) -> datetime | None:
        """Read the end of the lock of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The timezone-aware end of the lock last saved with `set_lock`, or None if none was
            saved or the name is not locked.
        """
        with self._lock:
            state = self._locks.get(name_key)
            return None if state is None else state.locked_until
