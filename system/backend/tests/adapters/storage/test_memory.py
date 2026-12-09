"""Tests for the in-memory stores: the contract suite plus their own behaviour."""

import pytest

from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.domain.models import Outcome, TrueLabel
from sesame.ports.storage import AttemptNotFoundError, AttemptStore, ProfileStore
from tests.contracts.test_storage import (
    ALICE,
    ALICE_KEY,
    BOB,
    AttemptStoreContract,
    ProfileStoreContract,
)


class TestMemoryProfileStore(ProfileStoreContract):
    """The in-memory profile store passes the contract suite."""

    def make_adapter(self) -> ProfileStore:
        """Build an empty in-memory profile store.

        Returns:
            The store.
        """
        return MemoryProfileStore()


class TestMemoryAttemptStore(AttemptStoreContract):
    """The in-memory attempt store passes the contract suite."""

    def make_adapter(self) -> AttemptStore:
        """Build an empty in-memory attempt store.

        Returns:
            The store.
        """
        return MemoryAttemptStore()


def test_profiles_are_listed_in_enrollment_order() -> None:
    """The in-memory store lists profiles in the order they were added."""
    store = MemoryProfileStore()
    store.add(BOB)
    store.add(ALICE)

    assert list(store.list_profiles()) == [BOB, ALICE]


def test_instances_do_not_share_profiles() -> None:
    """Each store starts empty, so tests cannot leak profiles into each other."""
    MemoryProfileStore().add(ALICE)

    assert MemoryProfileStore().get_by_name_key(ALICE_KEY) is None


def test_attempt_identifiers_are_repeatable() -> None:
    """Identifiers follow a sequence, so two runs of a test see the same values."""
    first = MemoryAttemptStore()
    second = MemoryAttemptStore()

    assert [first.record(ALICE_KEY, Outcome.ACCEPT) for _ in range(2)] == [
        second.record(ALICE_KEY, Outcome.ACCEPT) for _ in range(2)
    ]


def test_new_attempt_has_no_label() -> None:
    """The ground truth is unknown until it is set."""
    store = MemoryAttemptStore()

    assert store.label_of(store.record(ALICE_KEY, Outcome.REJECT)) is None


def test_label_is_stored_on_its_attempt_only() -> None:
    """The label goes to the attempt it was set on, and the last one set wins."""
    store = MemoryAttemptStore()
    labelled = store.record(ALICE_KEY, Outcome.ACCEPT)
    other = store.record(ALICE_KEY, Outcome.ACCEPT)

    store.set_label(labelled, TrueLabel.GENUINE)
    store.set_label(labelled, TrueLabel.REPLAY)

    assert store.label_of(labelled) is TrueLabel.REPLAY
    assert store.label_of(other) is None


def test_label_of_unknown_attempt_is_refused() -> None:
    """Reading the label of an attempt that was never recorded is an error."""
    with pytest.raises(AttemptNotFoundError):
        MemoryAttemptStore().label_of("no-such-attempt")
