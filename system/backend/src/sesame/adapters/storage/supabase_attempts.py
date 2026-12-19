"""Supabase attempt store: verification attempts and lockout state in the shared database.

The store writes the `attempts` and `lockouts` tables created by the migration
`20261208170000_create_attempts_and_lockouts.sql`. It connects with the service role key, which
bypasses Row Level Security, so it must only ever run in the backend. The URL and the key come
from `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`; the key is never logged and never included
in an exception message.

Every failure of the database or of the network is raised as `StorageError`, so callers never
depend on the errors of the Supabase client.
"""

import logging
import os
import uuid
from collections.abc import Callable, Mapping
from datetime import UTC, datetime
from typing import Any, TypeVar, cast

import httpx
from postgrest.exceptions import APIError
from supabase import Client, SupabaseException, create_client

from sesame.domain.models import Outcome, TrueLabel
from sesame.ports.storage import (
    AttemptNotFoundError,
    InvalidStorageArgumentError,
    StorageError,
)

URL_ENV_VAR = "SUPABASE_URL"
SERVICE_ROLE_KEY_ENV_VAR = "SUPABASE_SERVICE_ROLE_KEY"

_ATTEMPTS_TABLE = "attempts"
_LOCKOUTS_TABLE = "lockouts"

# PostgREST exchanges bytea values in the hex text format of PostgreSQL.
_BYTEA_HEX_PREFIX = "\\x"

logger = logging.getLogger(__name__)

_Result = TypeVar("_Result")


def _environment_value(source: Mapping[str, str], name: str) -> str:
    """Read one required, non-empty variable.

    Args:
        source: Variables to read from.
        name: Name of the variable.

    Returns:
        The value, without surrounding spaces.

    Raises:
        StorageError: If the variable is missing or empty.
    """
    value = source.get(name, "").strip()
    if not value:
        raise StorageError(f"{name} is not set: add it to the .env file (see docs/SETUP.md).")
    return value


def connect_from_environment(environ: Mapping[str, str] | None = None) -> Client:
    """Build a Supabase client with the service role from the environment.

    Args:
        environ: Variables to read `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` from; the
            process environment when omitted.

    Returns:
        A client that may read and write every table, for the backend only.

    Raises:
        StorageError: If a variable is missing or empty, or the client cannot be built from
            them.
    """
    source = os.environ if environ is None else environ
    url = _environment_value(source, URL_ENV_VAR)
    key = _environment_value(source, SERVICE_ROLE_KEY_ENV_VAR)
    try:
        return create_client(url, key)
    except SupabaseException:
        # Raised without the original error, whose message could echo part of the key.
        raise StorageError(
            f"Cannot connect to Supabase: check {URL_ENV_VAR} and {SERVICE_ROLE_KEY_ENV_VAR}."
        ) from None


def _to_bytea(value: bytes) -> str:
    """Encode bytes as a PostgreSQL bytea literal in hex format.

    Args:
        value: The bytes to encode.

    Returns:
        The literal: a backslash, an `x` and the hex digits.
    """
    return _BYTEA_HEX_PREFIX + value.hex()


def _to_utc_text(moment: datetime) -> str:
    """Write a timezone-aware time as ISO 8601 text in UTC.

    Args:
        moment: A timezone-aware time.

    Returns:
        The same instant in UTC, such as `2026-12-09T15:30:00+00:00`.
    """
    return moment.astimezone(UTC).isoformat()


def _from_utc_text(text: str) -> datetime:
    """Read a `timestamptz` value sent by PostgREST.

    Args:
        text: ISO 8601 text with a UTC offset.

    Returns:
        The same instant, timezone-aware, in UTC.

    Raises:
        StorageError: If the text is not a time with an offset.
    """
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        raise StorageError("The database returned a time that cannot be read.") from None
    # A timestamptz always comes with an offset; a naive value would mean a wrong column type.
    if moment.utcoffset() is None:
        raise StorageError("The database returned a time without a time zone.")
    return moment.astimezone(UTC)


def _rows(data: object) -> list[dict[str, Any]]:
    """Check that a PostgREST response holds a list of rows.

    Args:
        data: The `data` field of the response.

    Returns:
        The rows.

    Raises:
        StorageError: If the response is not a list of objects.
    """
    if not isinstance(data, list):
        raise StorageError("The database returned an unexpected response.")
    rows: list[dict[str, Any]] = []
    for row in data:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(row, dict):
            raise StorageError("The database returned an unexpected response.")
        rows.append(row)  # pyright: ignore[reportUnknownArgumentType]
    return rows


def _parse_attempt_id(attempt_id: str) -> str | None:
    """Normalize an attempt identifier, which the database generates as a UUID.

    Args:
        attempt_id: Identifier as given by the caller.

    Returns:
        The identifier in canonical UUID form, or None if it is not a UUID.
    """
    try:
        return str(uuid.UUID(attempt_id))
    except ValueError:
        return None


class SupabaseAttemptStore:
    """Logs verification attempts and keeps the lockout state of each claimed name in Supabase.

    Attempts and lockouts are keyed by name key only, so names that are not enrolled are logged
    and locked out like the others. Attempt identifiers are the UUIDs generated by the database.
    Times are stored as `timestamptz` and always read back in UTC.
    """

    def __init__(self, client: Client) -> None:
        """Create a store on a client with the service role.

        Args:
            client: Supabase client, as built by `connect_from_environment`.
        """
        self._client = client

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "SupabaseAttemptStore":
        """Create a store connected with `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`.

        Args:
            environ: Variables to read from; the process environment when omitted.

        Returns:
            The store.

        Raises:
            StorageError: If a variable is missing or the client cannot be built.
        """
        return cls(connect_from_environment(environ))

    def __repr__(self) -> str:
        """Describe the store without its client, which holds the service role key.

        Returns:
            The class name.
        """
        return f"{type(self).__name__}()"

    def record(self, name_key: bytes, outcome: Outcome) -> str:
        """Log the final outcome of a verification attempt.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            outcome: Final decision of the attempt.

        Returns:
            Identifier of the new attempt, the UUID generated by the database.

        Raises:
            StorageError: If the attempt cannot be written.
        """
        rows = self._run(
            "record an attempt",
            lambda: _rows(
                self._table(_ATTEMPTS_TABLE)
                .insert({"name_key": _to_bytea(name_key), "outcome": outcome.value})
                .execute()
                .data
            ),
        )
        if len(rows) != 1 or not isinstance(rows[0].get("id"), str):
            raise StorageError("The database did not return the identifier of the attempt.")
        attempt_id: str = rows[0]["id"]
        logger.info("Recorded attempt %s with outcome %s.", attempt_id, outcome.value)
        return attempt_id

    def set_label(self, attempt_id: str, true_label: TrueLabel) -> None:
        """Attach the ground truth to an attempt, in demo mode only, to measure error rates.

        Args:
            attempt_id: Identifier returned by `record`.
            true_label: The ground truth of the attempt.

        Raises:
            AttemptNotFoundError: If no recorded attempt has that identifier.
            StorageError: If the label cannot be written.
        """
        # Every identifier the store hands out is a UUID; anything else was never recorded, and
        # sending it would only make the database fail on the type of the column.
        canonical_id = _parse_attempt_id(attempt_id)
        if canonical_id is None:
            raise AttemptNotFoundError("No recorded attempt has this identifier.")
        rows = self._run(
            "label an attempt",
            lambda: _rows(
                self._table(_ATTEMPTS_TABLE)
                .update({"true_label": true_label.value})
                .eq("id", canonical_id)
                .execute()
                .data
            ),
        )
        if not rows:
            raise AttemptNotFoundError("No recorded attempt has this identifier.")

    def failures(self, name_key: bytes) -> int:
        """Read the failure count of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The count last saved with `set_lock`, at least 0; 0 if none was saved.

        Raises:
            StorageError: If the lockout state cannot be read.
        """
        row = self._lock_row(name_key)
        if row is None:
            return 0
        failures = row.get("failures")
        if not isinstance(failures, int) or failures < 0:
            raise StorageError("The database returned an invalid failure count.")
        return failures

    def set_lock(self, name_key: bytes, failures: int, locked_until: datetime | None) -> None:
        """Save the lockout state of a claimed name, replacing the previous one.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.
            failures: Failed attempts counted by the lockout logic, at least 0.
            locked_until: Timezone-aware end of the lock, or None if the name is not locked.

        Raises:
            InvalidStorageArgumentError: If `failures` is negative or `locked_until` is not
                timezone-aware.
            StorageError: If the lockout state cannot be written.
        """
        if failures < 0:
            raise InvalidStorageArgumentError(f"failures must be at least 0, got {failures}")
        # A naive time would be read in the local zone of whichever machine compares it.
        if locked_until is not None and locked_until.utcoffset() is None:
            raise InvalidStorageArgumentError("locked_until must be timezone-aware")
        row = {
            "name_key": _to_bytea(name_key),
            "failures": failures,
            "locked_until": None if locked_until is None else _to_utc_text(locked_until),
        }
        self._run(
            "save the lockout state",
            lambda: self._table(_LOCKOUTS_TABLE).upsert(row, on_conflict="name_key").execute(),
        )

    def locked_until(self, name_key: bytes) -> datetime | None:
        """Read the end of the lock of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The end of the lock last saved with `set_lock`, in UTC, or None if none was saved
            or the name is not locked.

        Raises:
            StorageError: If the lockout state cannot be read.
        """
        row = self._lock_row(name_key)
        if row is None:
            return None
        value = row.get("locked_until")
        if value is None:
            return None
        if not isinstance(value, str):
            raise StorageError("The database returned an invalid lock end.")
        return _from_utc_text(value)

    def _table(self, name: str) -> Any:  # noqa: ANN401
        """Start a request on a table.

        Args:
            name: Name of the table.

        Returns:
            The request builder, untyped: the types of the client leave the JSON values of
            requests and responses partly unknown, and `_rows` checks every response anyway.
        """
        return cast(Any, self._client.table(name))

    def _lock_row(self, name_key: bytes) -> dict[str, Any] | None:
        """Read the lockout row of a claimed name.

        Args:
            name_key: Keyed hash of the phonetic form of the normalized claimed name.

        Returns:
            The row, or None if no state was saved for the name.

        Raises:
            StorageError: If the row cannot be read.
        """
        rows = self._run(
            "read the lockout state",
            lambda: _rows(
                self._table(_LOCKOUTS_TABLE)
                .select("failures, locked_until")
                .eq("name_key", _to_bytea(name_key))
                .execute()
                .data
            ),
        )
        return rows[0] if rows else None

    def _run(self, action: str, call: Callable[[], _Result]) -> _Result:
        """Run one request, turning every database or network error into `StorageError`.

        Args:
            action: What the request does, for the error message.
            call: The request.

        Returns:
            What the request returns.

        Raises:
            StorageError: If the database refuses the request or cannot be reached.
        """
        try:
            return call()
        except APIError as error:
            # Only the PostgreSQL error code is kept: the message may quote the rejected row.
            logger.warning("Supabase refused to %s (code %s).", action, error.code)
            raise StorageError(f"Cannot {action}: the database refused it.") from None
        except httpx.HTTPError as error:
            logger.warning(
                "Supabase could not be reached to %s (%s).", action, type(error).__name__
            )
            raise StorageError(f"Cannot {action}: the database cannot be reached.") from None
