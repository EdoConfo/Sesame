"""Storage contracts for enrolled profiles, verification attempts and lockouts.

Every store is keyed by the `name_key`, the keyed hash (HMAC) of the phonetic form of the
normalized claimed name (`normalization.phonetic_name(name_match.normalize_name(...))`), and
never receives a name in clear: the services compute the key before calling a store. The
only copy of the name is the encrypted `Profile.name_ciphertext`, which the store keeps as
opaque bytes and which only the admin panel decrypts.

Implementations raise `StorageError`, or one of its subclasses, for every failure, so that
callers never depend on the errors of a particular backend. Arguments that break the contract
raise the subclass `InvalidStorageArgumentError`, so that a caller mistake can be told apart from
a failure of the store itself.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Protocol

from sesame.domain.models import Outcome, Profile, TrueLabel


class StorageError(Exception):
    """Raised when a store cannot complete an operation."""


class InvalidStorageArgumentError(StorageError):
    """Raised when a caller passes an argument that the contract does not allow."""


class ProfileExistsError(StorageError):
    """Raised when a profile would share its identifier or name key with a stored one."""


class ProfileNotFoundError(StorageError):
    """Raised when no stored profile has the requested identifier."""


class AttemptNotFoundError(StorageError):
    """Raised when no recorded attempt has the requested identifier."""


class ProfileStore(Protocol):
    """Keeps the enrolled profiles, unique by identifier and by name key."""

    def add(self, profile: Profile) -> None:
        """Store a newly enrolled profile.

        Args:
            profile: The profile to store.

        Raises:
            ProfileExistsError: If a stored profile has the same `id` or the same `name_key`.
            StorageError: If the store cannot be written.
        """
        ...

    def get_by_name_key(self, name_key: bytes) -> Profile | None:
        """Find the profile enrolled under a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The profile with that name key, or None if the name is not enrolled.

        Raises:
            StorageError: If the store cannot be read.
        """
        ...

    def list_profiles(self) -> Sequence[Profile]:
        """List every stored profile, for the admin panel.

        The store returns the names only as `name_ciphertext`: the admin panel decrypts them to
        show them.

        Returns:
            All stored profiles, in no particular order; empty if none is stored.

        Raises:
            StorageError: If the store cannot be read.
        """
        ...

    def delete(self, profile_id: str) -> None:
        """Remove a profile and its stored answers.

        Attempts and lockout state are keyed by name key, not by profile, so they are kept:
        removing a profile must not reset the lock of a name that is being attacked.

        Args:
            profile_id: Identifier of the profile to remove.

        Raises:
            ProfileNotFoundError: If no stored profile has that identifier.
            StorageError: If the store cannot be written.
        """
        ...

    def update(self, profile: Profile) -> None:
        """Replace a stored profile, such as after a template update.

        Args:
            profile: The new version of the profile, matched to the stored one by `id`.

        Raises:
            ProfileNotFoundError: If no stored profile has the identifier of `profile`.
            ProfileExistsError: If another stored profile has the name key of `profile`.
            StorageError: If the store cannot be written.
        """
        ...


class AttemptStore(Protocol):
    """Logs verification attempts and keeps the lockout state of each claimed name.

    Attempts and lockouts are keyed by the name key, not by profile, so that names that are not
    enrolled are logged and locked out like the others and the store does not reveal which
    names are enrolled.
    """

    def record(self, name_key: bytes, outcome: Outcome) -> str:
        """Log the final outcome of a verification attempt.

        Recording an attempt does not change the failure count: the lockout logic decides it and
        saves it with `set_lock`.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            outcome: Final decision of the attempt.

        Returns:
            Identifier of the new attempt, unique in the store.

        Raises:
            StorageError: If the store cannot be written.
        """
        ...

    def set_label(self, attempt_id: str, true_label: TrueLabel) -> None:
        """Attach the ground truth to an attempt, in demo mode only, to measure error rates.

        Args:
            attempt_id: Identifier returned by `record`.
            true_label: `TrueLabel.GENUINE` when the claimed person was really speaking,
                otherwise the kind of attack. Never a name.

        Raises:
            AttemptNotFoundError: If no recorded attempt has that identifier.
            StorageError: If the store cannot be written.
        """
        ...

    def failures(self, name_key: bytes) -> int:
        """Read the failure count of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The count last saved with `set_lock`, at least 0; 0 if none was saved.

        Raises:
            StorageError: If the store cannot be read.
        """
        ...

    def set_lock(self, name_key: bytes, failures: int, locked_until: datetime | None) -> None:
        """Save the lockout state of a claimed name, replacing the previous one.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            failures: Failed attempts counted by the lockout logic, at least 0.
            locked_until: Timezone-aware end of the lock, or None if the name is not locked.

        Raises:
            InvalidStorageArgumentError: If `failures` is negative or `locked_until` is not
                timezone-aware.
            StorageError: If the store cannot be written.
        """
        ...

    def locked_until(self, name_key: bytes) -> datetime | None:
        """Read the end of the lock of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The timezone-aware end of the lock last saved with `set_lock`, or None if none was
            saved or the name is not locked. The time may already be past: comparing it with
            the current time is up to the caller.

        Raises:
            StorageError: If the store cannot be read.
        """
        ...
