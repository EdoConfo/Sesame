"""Tests for the Supabase attempt store.

The offline tests check the environment, the arguments and the error handling without reaching a
database: the client points to a closed local port. The contract suite runs against the real
Supabase project, marked `model` (it needs the network and `SUPABASE_URL` and
`SUPABASE_SERVICE_ROLE_KEY`); run it with `uv run pytest -m model`. It deletes every row it adds.
"""

import hashlib
import os
import secrets
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone

import pytest
from supabase import Client, ClientOptions, create_client

from sesame.adapters.storage.supabase_attempts import (
    SERVICE_ROLE_KEY_ENV_VAR,
    URL_ENV_VAR,
    SupabaseAttemptStore,
    _from_utc_text,  # pyright: ignore[reportPrivateUsage]
    connect_from_environment,
)
from sesame.domain.models import Outcome, TrueLabel
from sesame.ports.storage import (
    AttemptNotFoundError,
    AttemptStore,
    InvalidStorageArgumentError,
    StorageError,
)
from tests.contracts.test_storage import ALICE_KEY, LOCK_END, AttemptStoreContract

# Nothing listens on port 1 of the local machine, so every request fails at once, offline.
UNREACHABLE_URL = "http://127.0.0.1:1"
FAKE_KEY = "not-a-real-service-role-key"
ATTEMPT_UUID = "00000000-0000-4000-8000-000000000000"


def _unreachable_store() -> SupabaseAttemptStore:
    """Build a store whose client cannot reach any database.

    Returns:
        The store.
    """
    # Retries only make a refused connection fail more slowly.
    options = ClientOptions(postgrest_client_retry=False)
    return SupabaseAttemptStore(create_client(UNREACHABLE_URL, FAKE_KEY, options))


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
        SupabaseAttemptStore.from_environment(environ)

    assert FAKE_KEY not in str(caught.value)


def test_representation_hides_the_client() -> None:
    """The store never shows its client, which holds the service role key."""
    assert FAKE_KEY not in repr(_unreachable_store())


def test_network_errors_become_storage_errors() -> None:
    """Every operation turns a failed connection into `StorageError`."""
    store = _unreachable_store()

    with pytest.raises(StorageError):
        store.record(ALICE_KEY, Outcome.REJECT)
    with pytest.raises(StorageError):
        store.set_label(ATTEMPT_UUID, TrueLabel.GENUINE)
    with pytest.raises(StorageError):
        store.failures(ALICE_KEY)
    with pytest.raises(StorageError):
        store.set_lock(ALICE_KEY, 1, None)
    with pytest.raises(StorageError):
        store.locked_until(ALICE_KEY)


def test_identifier_that_is_not_a_uuid_is_not_found() -> None:
    """The database only hands out UUIDs, so another identifier was never recorded."""
    with pytest.raises(AttemptNotFoundError):
        _unreachable_store().set_label("no-such-attempt", TrueLabel.IMPOSTOR)


def test_invalid_lock_is_refused_before_any_request() -> None:
    """Arguments that break the contract are refused as such, not as a network failure."""
    store = _unreachable_store()

    with pytest.raises(InvalidStorageArgumentError):
        store.set_lock(ALICE_KEY, -1, None)
    with pytest.raises(InvalidStorageArgumentError):
        store.set_lock(ALICE_KEY, 1, LOCK_END.replace(tzinfo=None))


def test_database_times_are_read_in_utc() -> None:
    """A `timestamptz` with any offset comes back as the same instant in UTC."""
    read = _from_utc_text("2026-12-09T16:30:00+01:00")

    assert read == datetime(2026, 12, 9, 15, 30, tzinfo=UTC)
    assert read.tzinfo is UTC


@pytest.mark.parametrize("text", ["2026-12-09T15:30:00", "yesterday"])
def test_unreadable_database_time_is_a_storage_error(text: str) -> None:
    """A time without an offset, or not a time at all, means the column is not as expected."""
    with pytest.raises(StorageError):
        _from_utc_text(text)


class _IsolatedAttemptStore:
    """Wraps a Supabase store so that each test sees an empty store of its own.

    The shared tables hold the rows of other runs and the columns require 32-byte name keys,
    while the contract uses short made-up keys: each key is replaced by a SHA-256 of a random
    prefix and the key, so tests never see each other's rows, and the keys used are kept so
    that their rows can be deleted afterwards.
    """

    def __init__(self, store: SupabaseAttemptStore) -> None:
        """Wrap a store.

        Args:
            store: The Supabase store under test.
        """
        self._store = store
        self._prefix = secrets.token_bytes(16)
        self.name_keys: set[bytes] = set()

    def _key(self, name_key: bytes) -> bytes:
        """Map a contract key to a 32-byte key unique to this wrapper.

        Args:
            name_key: The key used by the contract.

        Returns:
            The key sent to the database.
        """
        key = hashlib.sha256(self._prefix + name_key).digest()
        self.name_keys.add(key)
        return key

    def record(self, name_key: bytes, outcome: Outcome) -> str:
        """Record an attempt under the mapped key."""
        return self._store.record(self._key(name_key), outcome)

    def set_label(self, attempt_id: str, true_label: TrueLabel) -> None:
        """Label an attempt."""
        self._store.set_label(attempt_id, true_label)

    def failures(self, name_key: bytes) -> int:
        """Read the failure count under the mapped key."""
        return self._store.failures(self._key(name_key))

    def set_lock(self, name_key: bytes, failures: int, locked_until: datetime | None) -> None:
        """Save the lockout state under the mapped key."""
        self._store.set_lock(self._key(name_key), failures, locked_until)

    def locked_until(self, name_key: bytes) -> datetime | None:
        """Read the lock end under the mapped key."""
        return self._store.locked_until(self._key(name_key))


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
class TestSupabaseAttemptStore(AttemptStoreContract):
    """The Supabase attempt store passes the contract suite against the real project."""

    _client: Client
    _stores: list[_IsolatedAttemptStore]

    @pytest.fixture(autouse=True)
    def _clean_up(self, client: Client) -> Iterator[None]:
        """Keep the client for `make_adapter` and delete every row the test added.

        Args:
            client: A client with the service role.

        Yields:
            Nothing; the rows are deleted after the test.
        """
        self._client = client
        self._stores = []
        yield
        for store in self._stores:
            for name_key in store.name_keys:
                literal = "\\x" + name_key.hex()
                client.table("attempts").delete().eq("name_key", literal).execute()
                client.table("lockouts").delete().eq("name_key", literal).execute()

    def make_adapter(self) -> AttemptStore:
        """Build a store that sees none of the rows already in the project.

        Returns:
            The store.
        """
        store = _IsolatedAttemptStore(SupabaseAttemptStore(self._client))
        self._stores.append(store)
        return store

    def test_label_is_stored(self) -> None:
        """The label lands in the row of the attempt."""
        store = self.make_adapter()
        attempt_id = store.record(ALICE_KEY, Outcome.ACCEPT)

        store.set_label(attempt_id, TrueLabel.REPLAY)

        rows = self._client.table("attempts").select("true_label").eq("id", attempt_id).execute()
        assert rows.data == [{"true_label": TrueLabel.REPLAY.value}]

    def test_unknown_uuid_is_not_found(self) -> None:
        """A well-formed identifier that was never recorded is refused."""
        with pytest.raises(AttemptNotFoundError):
            self.make_adapter().set_label(ATTEMPT_UUID, TrueLabel.GENUINE)

    def test_lock_end_is_read_back_in_utc(self) -> None:
        """A lock end saved with another offset is read back in UTC."""
        store = self.make_adapter()
        store.set_lock(ALICE_KEY, 1, LOCK_END.astimezone(timezone(timedelta(hours=1))))

        read = store.locked_until(ALICE_KEY)

        assert read is not None
        assert read.tzinfo is UTC
        assert read == LOCK_END
