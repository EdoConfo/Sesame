"""Contract suite for the storage ports.

An adapter runs the suite by subclassing `ProfileStoreContract` or `AttemptStoreContract` in
its own test module and overriding `make_adapter`; the classes here are not collected on their
own, since they have no adapter to test. Every test builds a new, empty store.

The profiles hold made-up bytes in place of name keys and ciphertexts: a store keeps them as
opaque bytes and never decrypts them.
"""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest

from sesame.domain.models import Outcome, Profile, StoredAnswer, TrueLabel
from sesame.ports.storage import (
    AttemptNotFoundError,
    AttemptStore,
    InvalidStorageArgumentError,
    ProfileExistsError,
    ProfileNotFoundError,
    ProfileStore,
)

ALICE_KEY = b"name-key-alice"
BOB_KEY = b"name-key-bob"
# A claimed name that no profile is enrolled under.
UNKNOWN_KEY = b"name-key-not-enrolled"
LOCK_END = datetime(2026, 12, 9, 15, 30, tzinfo=UTC)
# The same instant seen from Rome, to check that a store keeps the offset meaningful.
ROME = timezone(timedelta(hours=1))
FAILURES = 3


def _answer(question_id: str, *, is_duress: bool = False) -> StoredAnswer:
    """Build a stored answer with placeholder hash, salt and ciphertext.

    Args:
        question_id: Identifier of the question answered.
        is_duress: True for the duress answer.

    Returns:
        The stored answer.
    """
    return StoredAnswer(
        question_id=question_id,
        answer_hash=b"hash-" + question_id.encode(),
        salt=b"salt-" + question_id.encode(),
        embedding_ciphertext=b"embedding-" + question_id.encode(),
        is_duress=is_duress,
    )


def _profile(profile_id: str, name_key: bytes) -> Profile:
    """Build a profile with placeholder ciphertexts.

    Args:
        profile_id: Identifier of the profile.
        name_key: Keyed hash of the claimed name.

    Returns:
        The profile, with one regular and one duress answer.
    """
    return Profile(
        id=profile_id,
        name_key=name_key,
        name_ciphertext=b"name-" + name_key,
        language="en",
        name_embedding_ciphertext=b"voiceprint-" + name_key,
        prosody_baseline_ciphertext=b"baseline-" + name_key,
        embedding_model="test-encoder",
        answers=(_answer("q01"), _answer("q01", is_duress=True)),
    )


ALICE = _profile("profile-alice", ALICE_KEY)
BOB = _profile("profile-bob", BOB_KEY)


class ProfileStoreContract:
    """Checks every `ProfileStore` must pass."""

    def make_adapter(self) -> ProfileStore:
        """Build an empty store under test; adapters override this method.

        Returns:
            The store.
        """
        raise NotImplementedError

    def test_added_profile_is_found_by_name_key(self) -> None:
        """A profile is found again, unchanged, from its name key."""
        store = self.make_adapter()
        store.add(ALICE)

        assert store.get_by_name_key(ALICE_KEY) == ALICE

    def test_unknown_name_key_finds_nothing(self) -> None:
        """A name that is not enrolled gives None, not an error."""
        store = self.make_adapter()
        store.add(ALICE)

        assert store.get_by_name_key(UNKNOWN_KEY) is None

    def test_duplicate_name_key_is_refused(self) -> None:
        """Two profiles cannot be enrolled under the same claimed name."""
        store = self.make_adapter()
        store.add(ALICE)

        with pytest.raises(ProfileExistsError):
            store.add(replace(BOB, name_key=ALICE_KEY))

        assert store.get_by_name_key(ALICE_KEY) == ALICE

    def test_duplicate_identifier_is_refused(self) -> None:
        """Two profiles cannot share an identifier, even under different names."""
        store = self.make_adapter()
        store.add(ALICE)

        with pytest.raises(ProfileExistsError):
            store.add(replace(BOB, id=ALICE.id))

        assert store.get_by_name_key(BOB_KEY) is None

    def test_list_is_empty_at_first(self) -> None:
        """A new store holds no profile."""
        assert list(self.make_adapter().list_profiles()) == []

    def test_list_holds_every_profile(self) -> None:
        """Every added profile is listed once, in any order."""
        store = self.make_adapter()
        store.add(ALICE)
        store.add(BOB)

        listed = store.list_profiles()

        assert len(listed) == 2
        assert {profile.id for profile in listed} == {ALICE.id, BOB.id}

    def test_update_replaces_the_profile(self) -> None:
        """After an update the new version is the one found and listed."""
        store = self.make_adapter()
        store.add(ALICE)
        updated = replace(ALICE, name_embedding_ciphertext=b"updated-voiceprint")

        store.update(updated)

        assert store.get_by_name_key(ALICE_KEY) == updated
        assert list(store.list_profiles()) == [updated]

    def test_update_of_unknown_profile_is_refused(self) -> None:
        """Only a stored profile can be updated."""
        store = self.make_adapter()

        with pytest.raises(ProfileNotFoundError):
            store.update(ALICE)

    def test_update_to_a_taken_name_key_is_refused(self) -> None:
        """An update cannot move a profile onto the name of another one."""
        store = self.make_adapter()
        store.add(ALICE)
        store.add(BOB)

        with pytest.raises(ProfileExistsError):
            store.update(replace(BOB, name_key=ALICE_KEY))

        assert store.get_by_name_key(BOB_KEY) == BOB

    def test_delete_removes_the_profile(self) -> None:
        """A deleted profile is no longer found or listed; the others stay."""
        store = self.make_adapter()
        store.add(ALICE)
        store.add(BOB)

        store.delete(ALICE.id)

        assert store.get_by_name_key(ALICE_KEY) is None
        assert list(store.list_profiles()) == [BOB]

    def test_deleted_name_can_be_enrolled_again(self) -> None:
        """Deleting a profile frees its name key and its identifier."""
        store = self.make_adapter()
        store.add(ALICE)
        store.delete(ALICE.id)

        store.add(ALICE)

        assert store.get_by_name_key(ALICE_KEY) == ALICE

    def test_delete_of_unknown_profile_is_refused(self) -> None:
        """Deleting a profile that is not stored is an error, not a silent no-op."""
        store = self.make_adapter()

        with pytest.raises(ProfileNotFoundError):
            store.delete(ALICE.id)


class AttemptStoreContract:
    """Checks every `AttemptStore` must pass."""

    def make_adapter(self) -> AttemptStore:
        """Build an empty store under test; adapters override this method.

        Returns:
            The store.
        """
        raise NotImplementedError

    def test_record_gives_unique_identifiers(self) -> None:
        """Every attempt gets its own identifier, also for the same name and outcome."""
        store = self.make_adapter()

        ids = [store.record(ALICE_KEY, Outcome.REJECT) for _ in range(3)]

        assert all(attempt_id.strip() for attempt_id in ids)
        assert len(set(ids)) == len(ids)

    @pytest.mark.parametrize("outcome", list(Outcome))
    def test_names_that_are_not_enrolled_are_recorded(self, outcome: Outcome) -> None:
        """The store logs any name key, so it does not reveal which names are enrolled."""
        store = self.make_adapter()

        assert store.record(UNKNOWN_KEY, outcome).strip()

    def test_record_does_not_change_failures(self) -> None:
        """Only the lockout logic decides the failure count, through `set_lock`."""
        store = self.make_adapter()
        store.record(ALICE_KEY, Outcome.REJECT)

        assert store.failures(ALICE_KEY) == 0

    @pytest.mark.parametrize("label", list(TrueLabel))
    def test_label_is_set_on_a_recorded_attempt(self, label: TrueLabel) -> None:
        """Any ground truth can be attached to a recorded attempt, and set again."""
        store = self.make_adapter()
        attempt_id = store.record(ALICE_KEY, Outcome.ACCEPT)

        store.set_label(attempt_id, TrueLabel.GENUINE)
        store.set_label(attempt_id, label)

    def test_label_on_unknown_attempt_is_refused(self) -> None:
        """A label needs an attempt recorded by the same store."""
        store = self.make_adapter()
        store.record(ALICE_KEY, Outcome.ACCEPT)

        with pytest.raises(AttemptNotFoundError):
            store.set_label("no-such-attempt", TrueLabel.IMPOSTOR)

    def test_unknown_name_has_no_failures_and_no_lock(self) -> None:
        """A name never seen starts with no failure and no lock."""
        store = self.make_adapter()

        assert store.failures(UNKNOWN_KEY) == 0
        assert store.locked_until(UNKNOWN_KEY) is None

    def test_lock_is_read_back(self) -> None:
        """The saved count and lock end are read back as they were saved."""
        store = self.make_adapter()

        store.set_lock(ALICE_KEY, FAILURES, LOCK_END)

        assert store.failures(ALICE_KEY) == FAILURES
        assert store.locked_until(ALICE_KEY) == LOCK_END

    def test_lock_end_stays_timezone_aware(self) -> None:
        """A lock end saved in any time zone comes back aware and at the same instant."""
        store = self.make_adapter()

        store.set_lock(ALICE_KEY, FAILURES, LOCK_END.astimezone(ROME))
        read = store.locked_until(ALICE_KEY)

        assert read is not None
        assert read.utcoffset() is not None
        assert read == LOCK_END

    def test_lock_is_kept_per_name_key(self) -> None:
        """Locking one name, enrolled or not, leaves the others untouched."""
        store = self.make_adapter()

        store.set_lock(UNKNOWN_KEY, FAILURES, LOCK_END)

        assert store.failures(UNKNOWN_KEY) == FAILURES
        assert store.locked_until(UNKNOWN_KEY) == LOCK_END
        assert store.failures(ALICE_KEY) == 0
        assert store.locked_until(ALICE_KEY) is None

    def test_set_lock_replaces_the_previous_state(self) -> None:
        """A new state, such as a reset after an accept, replaces the old one."""
        store = self.make_adapter()
        store.set_lock(ALICE_KEY, FAILURES, LOCK_END)

        store.set_lock(ALICE_KEY, 0, None)

        assert store.failures(ALICE_KEY) == 0
        assert store.locked_until(ALICE_KEY) is None

    def test_negative_failures_are_refused(self) -> None:
        """A failure count below 0 breaks the contract."""
        store = self.make_adapter()

        with pytest.raises(InvalidStorageArgumentError):
            store.set_lock(ALICE_KEY, -1, None)

        assert store.failures(ALICE_KEY) == 0

    def test_naive_lock_end_is_refused(self) -> None:
        """A lock end without a time zone breaks the contract."""
        store = self.make_adapter()

        with pytest.raises(InvalidStorageArgumentError):
            store.set_lock(ALICE_KEY, FAILURES, LOCK_END.replace(tzinfo=None))

        assert store.locked_until(ALICE_KEY) is None
