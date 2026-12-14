"""Tests for the Supabase profile store.

The offline tests check the environment, the arguments, the reading of rows and the error
handling without reaching a database: the client points to a closed local port. The contract
suite runs against the real Supabase project, marked `model` (it needs the network and
`SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`); run it with `uv run pytest -m model`. It deletes
every row it adds.
"""

import hashlib
import os
import secrets
import uuid
from collections.abc import Iterator, Sequence
from dataclasses import replace
from typing import Any

import pytest
from supabase import Client, ClientOptions, create_client

from sesame.adapters.storage.supabase_profiles import (
    SERVICE_ROLE_KEY_ENV_VAR,
    URL_ENV_VAR,
    SupabaseProfileStore,
    _to_profile,  # pyright: ignore[reportPrivateUsage]
    connect_from_environment,
)
from sesame.adapters.storage.supabase_profiles import (
    _answer_row as _written_answer_row,  # pyright: ignore[reportPrivateUsage]
)
from sesame.domain.models import Profile, StoredAnswer
from sesame.ports.storage import (
    InvalidStorageArgumentError,
    ProfileNotFoundError,
    ProfileStore,
    StorageError,
)
from tests.contracts.test_storage import ALICE, ALICE_KEY, ProfileStoreContract

# Nothing listens on port 1 of the local machine, so every request fails at once, offline.
UNREACHABLE_URL = "http://127.0.0.1:1"
FAKE_KEY = "not-a-real-service-role-key"
PROFILE_UUID = "00000000-0000-4000-8000-000000000000"


def _unreachable_store() -> SupabaseProfileStore:
    """Build a store whose client cannot reach any database.

    Returns:
        The store.
    """
    # Retries only make a refused connection fail more slowly.
    options = ClientOptions(postgrest_client_retry=False)
    return SupabaseProfileStore(create_client(UNREACHABLE_URL, FAKE_KEY, options))


def _hex(value: bytes) -> str:
    """Write bytes as PostgREST sends a bytea value.

    Args:
        value: The bytes.

    Returns:
        The bytea literal in hex format.
    """
    return "\\x" + value.hex()


def _answer_row(answer: StoredAnswer) -> dict[str, Any]:
    """Write an answer as PostgREST returns it.

    Args:
        answer: The answer.

    Returns:
        The row.
    """
    embedding = answer.embedding_ciphertext
    return {
        "question_id": answer.question_id,
        "answer_hash": _hex(answer.answer_hash),
        "salt": _hex(answer.salt),
        "embedding_ciphertext": None if embedding is None else _hex(embedding),
    }


def _profile_row(profile: Profile, answers: Sequence[StoredAnswer]) -> dict[str, Any]:
    """Write a profile as PostgREST returns it, with its embedded answers.

    Args:
        profile: The profile.
        answers: The answers to embed, in the order the database sends them.

    Returns:
        The row.
    """
    return {
        "id": profile.id,
        "name_key": _hex(profile.name_key),
        "name_ciphertext": _hex(profile.name_ciphertext),
        "language": profile.language,
        "name_embedding_ciphertext": _hex(profile.name_embedding_ciphertext),
        "prosody_baseline_ciphertext": _hex(profile.prosody_baseline_ciphertext),
        "embedding_model": profile.embedding_model,
        "profile_answers": [_answer_row(answer) for answer in answers],
    }


@pytest.mark.parametrize("missing", [URL_ENV_VAR, SERVICE_ROLE_KEY_ENV_VAR])
def test_missing_variable_is_reported(missing: str) -> None:
    """A missing URL or key is a storage error that names the variable."""
    environ = {URL_ENV_VAR: UNREACHABLE_URL, SERVICE_ROLE_KEY_ENV_VAR: FAKE_KEY}
    environ[missing] = "  "

    with pytest.raises(StorageError, match=missing):
        connect_from_environment(environ)


def test_invalid_url_is_reported_without_the_key() -> None:
    """A URL the client refuses is a storage error that never quotes the key."""
    environ = {URL_ENV_VAR: "not-a-url", SERVICE_ROLE_KEY_ENV_VAR: FAKE_KEY}

    with pytest.raises(StorageError) as caught:
        SupabaseProfileStore.from_environment(environ)

    assert FAKE_KEY not in str(caught.value)


def test_representation_hides_the_client() -> None:
    """The store never shows its client, which holds the service role key."""
    assert FAKE_KEY not in repr(_unreachable_store())


def test_network_errors_become_storage_errors() -> None:
    """Every operation turns a failed connection into `StorageError`."""
    store = _unreachable_store()
    profile = replace(ALICE, id=PROFILE_UUID)

    with pytest.raises(StorageError):
        store.add(profile)
    with pytest.raises(StorageError):
        store.get_by_name_key(ALICE_KEY)
    with pytest.raises(StorageError):
        store.list_profiles()
    with pytest.raises(StorageError):
        store.delete(PROFILE_UUID)
    with pytest.raises(StorageError):
        store.update(profile)


def test_identifier_that_is_not_a_uuid_cannot_be_added() -> None:
    """The table stores identifiers as UUIDs, so another one is refused before any request."""
    with pytest.raises(InvalidStorageArgumentError):
        _unreachable_store().add(replace(ALICE, id="profile-alice"))


def test_identifier_that_is_not_a_uuid_is_not_found() -> None:
    """Only UUIDs are ever stored, so another identifier names no profile."""
    store = _unreachable_store()

    with pytest.raises(ProfileNotFoundError):
        store.delete("profile-alice")
    with pytest.raises(ProfileNotFoundError):
        store.update(replace(ALICE, id="profile-alice"))


def test_row_is_read_back_as_the_profile() -> None:
    """Every column, the missing embedding of an answer included, is read back unchanged."""
    answers = (
        replace(ALICE.answers[0], question_id="q01", embedding_ciphertext=None),
        replace(ALICE.answers[0], question_id="q02"),
    )
    profile = replace(ALICE, id=PROFILE_UUID, answers=answers)

    assert _to_profile(_profile_row(profile, answers)) == profile


def test_answers_are_read_back_sorted() -> None:
    """The database keeps no order, so answers come back sorted by question."""
    first, second = ALICE.answers
    third = replace(first, question_id="q03")

    profile = _to_profile(_profile_row(ALICE, [third, second, first]))

    assert profile.answers == (first, second, third)


def test_two_answers_to_one_question_cannot_be_read() -> None:
    """A profile has one answer per question, so a repeated one is a storage error."""
    answer = ALICE.answers[0]

    with pytest.raises(StorageError):
        _to_profile(_profile_row(ALICE, [answer, replace(answer, salt=b"other")]))


def test_answer_row_holds_only_the_columns_of_the_model() -> None:
    """Only the fields of the answer and its profile are written."""
    row = _written_answer_row(ALICE.answers[0], PROFILE_UUID)

    assert row == {"profile_id": PROFILE_UUID, **_answer_row(ALICE.answers[0])}


@pytest.mark.parametrize(
    ("column", "value"),
    [
        ("name_key", "6e616d65"),
        ("name_key", "\\xzz"),
        ("language", "fr"),
        ("embedding_model", None),
        ("profile_answers", None),
    ],
)
def test_unreadable_row_is_a_storage_error(column: str, value: object) -> None:
    """A row that does not match the schema is a storage error, not a model error."""
    row = _profile_row(ALICE, ALICE.answers)
    row[column] = value

    with pytest.raises(StorageError):
        _to_profile(row)


def test_profile_without_answers_is_a_storage_error() -> None:
    """A stored profile always has answers; a row without any is not a valid profile."""
    with pytest.raises(StorageError):
        _to_profile(_profile_row(ALICE, []))


class _IsolatedProfileStore:
    """Wraps a Supabase store so that each test sees an empty store of its own.

    The shared tables hold the profiles of the team, the `id` column is a UUID and the name keys
    must be 32 bytes, while the contract uses made-up identifiers and short keys. Each identifier
    and key is replaced by one derived from a random prefix, mapped back on the way out, and only
    the profiles of this wrapper are listed. The identifiers used are kept so that their rows can
    be deleted afterwards.
    """

    def __init__(self, store: SupabaseProfileStore) -> None:
        """Wrap a store.

        Args:
            store: The Supabase store under test.
        """
        self._store = store
        self._prefix = secrets.token_bytes(16)
        self._ids: dict[str, str] = {}
        self._keys: dict[bytes, bytes] = {}

    @property
    def profile_ids(self) -> set[str]:
        """Identifiers sent to the database, for the clean-up."""
        return set(self._ids.values())

    def _id(self, profile_id: str) -> str:
        """Map a contract identifier to a UUID unique to this wrapper.

        Args:
            profile_id: The identifier used by the contract.

        Returns:
            The identifier sent to the database.
        """
        digest = hashlib.sha256(self._prefix + profile_id.encode()).digest()
        mapped = str(uuid.UUID(bytes=digest[:16], version=4))
        self._ids[profile_id] = mapped
        return mapped

    def _key(self, name_key: bytes) -> bytes:
        """Map a contract key to a 32-byte key unique to this wrapper.

        Args:
            name_key: The key used by the contract.

        Returns:
            The key sent to the database.
        """
        mapped = hashlib.sha256(self._prefix + name_key).digest()
        self._keys[name_key] = mapped
        return mapped

    def _to_database(self, profile: Profile) -> Profile:
        """Map the identifier and the key of a contract profile."""
        return replace(profile, id=self._id(profile.id), name_key=self._key(profile.name_key))

    def _from_database(self, profile: Profile) -> Profile:
        """Map a stored profile back to the identifier and key of the contract."""
        profile_id = next(key for key, value in self._ids.items() if value == profile.id)
        name_key = next(key for key, value in self._keys.items() if value == profile.name_key)
        return replace(profile, id=profile_id, name_key=name_key)

    def add(self, profile: Profile) -> None:
        """Add a profile under the mapped identifier and key."""
        self._store.add(self._to_database(profile))

    def get_by_name_key(self, name_key: bytes) -> Profile | None:
        """Find a profile under the mapped key."""
        found = self._store.get_by_name_key(self._key(name_key))
        return None if found is None else self._from_database(found)

    def list_profiles(self) -> Sequence[Profile]:
        """List only the profiles added through this wrapper."""
        own = set(self._ids.values())
        return [
            self._from_database(profile)
            for profile in self._store.list_profiles()
            if profile.id in own
        ]

    def delete(self, profile_id: str) -> None:
        """Delete a profile under the mapped identifier."""
        self._store.delete(self._id(profile_id))

    def update(self, profile: Profile) -> None:
        """Update a profile under the mapped identifier and key."""
        self._store.update(self._to_database(profile))


@pytest.fixture(name="client")
def _client() -> Client:
    """Connect to the real project, or skip when it is not configured.

    Returns:
        A client with the service role.
    """
    if not os.environ.get(URL_ENV_VAR) or not os.environ.get(SERVICE_ROLE_KEY_ENV_VAR):
        pytest.skip(f"{URL_ENV_VAR} and {SERVICE_ROLE_KEY_ENV_VAR} are not set")
    return connect_from_environment()


@pytest.mark.model
class TestSupabaseProfileStore(ProfileStoreContract):
    """The Supabase profile store passes the contract suite against the real project."""

    _client: Client
    _stores: list[_IsolatedProfileStore]

    @pytest.fixture(autouse=True)
    def _clean_up(self, client: Client) -> Iterator[None]:
        """Keep the client for `make_adapter` and delete every row the test added.

        Args:
            client: A client with the service role.

        Yields:
            Nothing; the rows are deleted after the test, answers with their profile.
        """
        self._client = client
        self._stores = []
        yield
        for store in self._stores:
            for profile_id in store.profile_ids:
                client.table("profiles").delete().eq("id", profile_id).execute()

    def make_adapter(self) -> ProfileStore:
        """Build a store that sees none of the profiles already in the project.

        Returns:
            The store.
        """
        store = _IsolatedProfileStore(SupabaseProfileStore(self._client))
        self._stores.append(store)
        return store

    def test_answers_are_replaced_on_update(self) -> None:
        """An update can drop an answer, change another one and add a new one."""
        store = self.make_adapter()
        first, second = ALICE.answers
        store.add(ALICE)
        changed = replace(second, answer_hash=b"another-hash")
        updated = replace(ALICE, answers=(changed, replace(first, question_id="q03")))

        store.update(updated)

        assert store.get_by_name_key(ALICE_KEY) == updated

    def test_failed_answers_leave_no_profile(self) -> None:
        """When the answers are refused, the profile is removed and can be added again."""
        store = self.make_adapter()
        # The model accepts any identifier that is not blank, while PostgreSQL stores no text
        # with a null character.
        refused = replace(ALICE, answers=(replace(ALICE.answers[0], question_id="q\x00"),))

        with pytest.raises(StorageError):
            store.add(refused)

        assert store.get_by_name_key(ALICE_KEY) is None
        store.add(ALICE)
        assert store.get_by_name_key(ALICE_KEY) == ALICE
