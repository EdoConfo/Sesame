"""Supabase profile store: enrolled profiles and their answers in the shared database.

The store writes the `profiles` and `profile_answers` tables created by the migration
`20261208120000_create_profiles.sql` and changed by the later duress answer migrations. It
connects with the service role key, which bypasses Row Level Security, so it must only ever run
in the backend. The URL and the key come from `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY`; the
key is never logged and never included in an exception message.

Every value the store receives is already a keyed hash, a scrypt hash or a ciphertext: it keeps
them as opaque bytes and never decrypts anything. Every failure of the database or of the
network is raised as `StorageError`, or one of its subclasses, so callers never depend on the
errors of the Supabase client.
"""

import logging
import os
import uuid
from collections.abc import Callable, Mapping, Sequence
from typing import Any, TypeVar, cast

import httpx
from postgrest.exceptions import APIError
from supabase import Client, SupabaseException, create_client

from sesame.domain.models import LANGUAGES, Language, ModelError, Profile, StoredAnswer
from sesame.ports.storage import (
    InvalidStorageArgumentError,
    ProfileExistsError,
    ProfileNotFoundError,
    StorageError,
)

URL_ENV_VAR = "SUPABASE_URL"
SERVICE_ROLE_KEY_ENV_VAR = "SUPABASE_SERVICE_ROLE_KEY"

_PROFILES_TABLE = "profiles"
_ANSWERS_TABLE = "profile_answers"

_PROFILE_COLUMNS = (
    "id, name_key, name_ciphertext, language, name_embedding_ciphertext, "
    "prosody_baseline_ciphertext, embedding_model"
)
_ANSWER_COLUMNS = "question_id, answer_hash, salt, embedding_ciphertext, is_duress"
# PostgREST embeds the answers of each profile through their foreign key, so one request reads
# a whole profile.
_PROFILE_SELECT = f"{_PROFILE_COLUMNS}, {_ANSWERS_TABLE}({_ANSWER_COLUMNS})"

# PostgreSQL error code of a unique or primary key violation.
_UNIQUE_VIOLATION = "23505"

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


def _from_bytea(value: object) -> bytes:
    """Decode a bytea value sent by PostgREST.

    Args:
        value: The value of a bytea column, as found in the response.

    Returns:
        The bytes.

    Raises:
        StorageError: If the value is not a bytea literal in hex format.
    """
    if not isinstance(value, str) or not value.startswith(_BYTEA_HEX_PREFIX):
        raise StorageError("The database returned a binary value that cannot be read.")
    try:
        return bytes.fromhex(value[len(_BYTEA_HEX_PREFIX) :])
    except ValueError:
        raise StorageError("The database returned a binary value that cannot be read.") from None


def _rows(data: object) -> list[dict[str, Any]]:
    """Check that a PostgREST response holds a list of rows.

    Args:
        data: The `data` field of the response, or a list of embedded rows.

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


def _parse_profile_id(profile_id: str) -> str | None:
    """Normalize a profile identifier, which the `profiles` table stores as a UUID.

    Args:
        profile_id: Identifier as given by the caller.

    Returns:
        The identifier in canonical UUID form, or None if it is not a UUID.
    """
    try:
        return str(uuid.UUID(profile_id))
    except ValueError:
        return None


def _text(row: Mapping[str, Any], column: str) -> str:
    """Read a text column of a row.

    Args:
        row: The row.
        column: Name of the column.

    Returns:
        The value.

    Raises:
        StorageError: If the value is missing or not text.
    """
    value = row.get(column)
    if not isinstance(value, str):
        raise StorageError("The database returned a profile that cannot be read.")
    return value


def _language(value: str) -> Language:
    """Check a language code read from the database.

    Args:
        value: The code stored in the `language` column.

    Returns:
        The code, as a supported language.

    Raises:
        StorageError: If the language is not supported.
    """
    for language in LANGUAGES:
        if value == language:
            return language
    raise StorageError("The database returned a profile in an unsupported language.")


def _profile_row(profile: Profile, profile_id: str) -> dict[str, str]:
    """Write the columns of the `profiles` table for a profile.

    Args:
        profile: The profile.
        profile_id: Its identifier in canonical UUID form.

    Returns:
        The row, with bytes as bytea literals.
    """
    return {
        "id": profile_id,
        "name_key": _to_bytea(profile.name_key),
        "name_ciphertext": _to_bytea(profile.name_ciphertext),
        "language": profile.language,
        "name_embedding_ciphertext": _to_bytea(profile.name_embedding_ciphertext),
        "prosody_baseline_ciphertext": _to_bytea(profile.prosody_baseline_ciphertext),
        "embedding_model": profile.embedding_model,
    }


def _answer_row(answer: StoredAnswer, profile_id: str) -> dict[str, str | bool | None]:
    """Write the columns of the `profile_answers` table for an answer.

    Args:
        answer: The stored answer.
        profile_id: Identifier of its profile, in canonical UUID form.

    Returns:
        The row, with bytes as bytea literals.
    """
    embedding = answer.embedding_ciphertext
    return {
        "profile_id": profile_id,
        "question_id": answer.question_id,
        "answer_hash": _to_bytea(answer.answer_hash),
        "salt": _to_bytea(answer.salt),
        "embedding_ciphertext": None if embedding is None else _to_bytea(embedding),
        "is_duress": answer.is_duress,
    }


def _to_answer(row: Mapping[str, Any]) -> StoredAnswer:
    """Read a stored answer from a row of `profile_answers`.

    Args:
        row: The row.

    Returns:
        The stored answer.

    Raises:
        StorageError: If a column is missing or invalid.
    """
    is_duress = row.get("is_duress")
    if not isinstance(is_duress, bool):
        raise StorageError("The database returned an answer that cannot be read.")
    embedding = row.get("embedding_ciphertext")
    return StoredAnswer(
        question_id=_text(row, "question_id"),
        answer_hash=_from_bytea(row.get("answer_hash")),
        salt=_from_bytea(row.get("salt")),
        embedding_ciphertext=None if embedding is None else _from_bytea(embedding),
        is_duress=is_duress,
    )


def _to_profile(row: Mapping[str, Any]) -> Profile:
    """Read a profile from a row of `profiles` with its embedded answers.

    The database keeps no order among the answers of a profile, so they are returned sorted by
    question, the regular answer before the duress one: the same profile always reads back the
    same way.

    Args:
        row: The row, with the answers under the `profile_answers` key.

    Returns:
        The profile.

    Raises:
        StorageError: If a column is missing or invalid.
    """
    answers = sorted(
        (_to_answer(answer) for answer in _rows(row.get(_ANSWERS_TABLE))),
        key=lambda answer: (answer.question_id, answer.is_duress),
    )
    try:
        return Profile(
            id=_text(row, "id"),
            name_key=_from_bytea(row.get("name_key")),
            name_ciphertext=_from_bytea(row.get("name_ciphertext")),
            language=_language(_text(row, "language")),
            name_embedding_ciphertext=_from_bytea(row.get("name_embedding_ciphertext")),
            prosody_baseline_ciphertext=_from_bytea(row.get("prosody_baseline_ciphertext")),
            embedding_model=_text(row, "embedding_model"),
            answers=tuple(answers),
        )
    except ModelError:
        # Not chained: the message of the model error could describe stored values.
        raise StorageError("The database returned a profile that is not valid.") from None


class SupabaseProfileStore:
    """Keeps the enrolled profiles and their answers in Supabase.

    Profiles are unique by identifier and by name key, both enforced by the database. Profile
    identifiers must be UUIDs, as the enrollment service makes them, since the `profiles` table
    stores them in a `uuid` column.

    PostgREST runs each request in its own transaction, so writing a profile and its answers
    takes several requests. `add` removes the profile again if its answers cannot be written;
    `update` writes the profile first and then brings the answers in line, so a failure between
    the two leaves the new profile with only part of its new answers, and the update can simply
    be repeated.
    """

    def __init__(self, client: Client) -> None:
        """Create a store on a client with the service role.

        Args:
            client: Supabase client, as built by `connect_from_environment`.
        """
        self._client = client

    @classmethod
    def from_environment(cls, environ: Mapping[str, str] | None = None) -> "SupabaseProfileStore":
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

    def add(self, profile: Profile) -> None:
        """Store a newly enrolled profile with its answers.

        Args:
            profile: The profile to store; its identifier must be a UUID.

        Raises:
            InvalidStorageArgumentError: If the identifier of `profile` is not a UUID.
            ProfileExistsError: If a stored profile has the same `id` or the same `name_key`.
            StorageError: If the profile or its answers cannot be written.
        """
        profile_id = _parse_profile_id(profile.id)
        if profile_id is None:
            raise InvalidStorageArgumentError("Profile identifiers must be UUIDs.")
        self._run(
            "add a profile",
            lambda: (
                self._table(_PROFILES_TABLE).insert(_profile_row(profile, profile_id)).execute()
            ),
            conflict=ProfileExistsError("A profile with this identifier or name key is stored."),
        )
        try:
            self._run(
                "add the answers of a profile",
                lambda: (
                    self._table(_ANSWERS_TABLE)
                    .insert([_answer_row(answer, profile_id) for answer in profile.answers])
                    .execute()
                ),
            )
        except StorageError:
            # A profile without its answers could never be verified, and its name could not be
            # enrolled again: remove it, so that the enrollment can simply be repeated.
            self._remove_after_failed_add(profile_id)
            raise
        logger.info("Stored profile %s.", profile_id)

    def get_by_name_key(self, name_key: bytes) -> Profile | None:
        """Find the profile enrolled under a claimed name.

        Args:
            name_key: Keyed hash of the normalized claimed name.

        Returns:
            The profile with that name key, with its answers sorted by question, or None if the
            name is not enrolled.

        Raises:
            StorageError: If the store cannot be read.
        """
        rows = self._run(
            "read a profile",
            lambda: _rows(
                self._table(_PROFILES_TABLE)
                .select(_PROFILE_SELECT)
                .eq("name_key", _to_bytea(name_key))
                .execute()
                .data
            ),
        )
        return _to_profile(rows[0]) if rows else None

    def list_profiles(self) -> Sequence[Profile]:
        """List every stored profile, for the admin panel.

        Returns:
            All stored profiles, oldest enrollment first; empty if none is stored.

        Raises:
            StorageError: If the store cannot be read.
        """
        rows = self._run(
            "list the profiles",
            lambda: _rows(
                self._table(_PROFILES_TABLE)
                .select(_PROFILE_SELECT)
                .order("created_at")
                .execute()
                .data
            ),
        )
        return tuple(_to_profile(row) for row in rows)

    def delete(self, profile_id: str) -> None:
        """Remove a profile; the database removes its answers with it.

        Args:
            profile_id: Identifier of the profile to remove.

        Raises:
            ProfileNotFoundError: If no stored profile has that identifier.
            StorageError: If the store cannot be written.
        """
        # Every stored identifier is a UUID; anything else was never stored, and sending it
        # would only make the database fail on the type of the column.
        canonical_id = _parse_profile_id(profile_id)
        if canonical_id is None:
            raise ProfileNotFoundError("No stored profile has this identifier.")
        rows = self._run(
            "delete a profile",
            lambda: _rows(
                self._table(_PROFILES_TABLE).delete().eq("id", canonical_id).execute().data
            ),
        )
        if not rows:
            raise ProfileNotFoundError("No stored profile has this identifier.")
        logger.info("Deleted profile %s.", canonical_id)

    def update(self, profile: Profile) -> None:
        """Replace a stored profile and its answers, such as after a template update.

        Args:
            profile: The new version of the profile, matched to the stored one by `id`.

        Raises:
            ProfileNotFoundError: If no stored profile has the identifier of `profile`.
            ProfileExistsError: If another stored profile has the name key of `profile`.
            StorageError: If the store cannot be written.
        """
        profile_id = _parse_profile_id(profile.id)
        if profile_id is None:
            raise ProfileNotFoundError("No stored profile has this identifier.")
        row = _profile_row(profile, profile_id)
        del row["id"]
        rows = self._run(
            "update a profile",
            lambda: _rows(
                self._table(_PROFILES_TABLE).update(row).eq("id", profile_id).execute().data
            ),
            conflict=ProfileExistsError("Another profile with this name key is stored."),
        )
        if not rows:
            raise ProfileNotFoundError("No stored profile has this identifier.")
        self._replace_answers(profile_id, profile.answers)
        logger.info("Updated profile %s.", profile_id)

    def _replace_answers(self, profile_id: str, answers: Sequence[StoredAnswer]) -> None:
        """Make the stored answers of a profile equal to `answers`.

        Answers that are no longer part of the profile are deleted first, so that moving the
        duress answer to another question never meets the one-duress-answer index; the new
        answers are then written over the stored ones.

        Args:
            profile_id: Identifier of the profile, in canonical UUID form.
            answers: The answers the profile must have.

        Raises:
            StorageError: If the answers cannot be read or written.
        """
        stored = self._run(
            "read the answers of a profile",
            lambda: _rows(
                self._table(_ANSWERS_TABLE)
                .select("question_id, is_duress")
                .eq("profile_id", profile_id)
                .execute()
                .data
            ),
        )
        kept = {(answer.question_id, answer.is_duress) for answer in answers}
        for row in stored:
            is_duress = row.get("is_duress")
            if not isinstance(is_duress, bool):
                raise StorageError("The database returned an answer that cannot be read.")
            question_id = _text(row, "question_id")
            if (question_id, is_duress) not in kept:
                self._delete_answer(profile_id, question_id, is_duress=is_duress)
        self._run(
            "write the answers of a profile",
            lambda: (
                self._table(_ANSWERS_TABLE)
                .upsert(
                    [_answer_row(answer, profile_id) for answer in answers],
                    on_conflict="profile_id, question_id, is_duress",
                )
                .execute()
            ),
        )

    def _delete_answer(self, profile_id: str, question_id: str, *, is_duress: bool) -> None:
        """Delete one stored answer of a profile.

        Args:
            profile_id: Identifier of the profile, in canonical UUID form.
            question_id: Identifier of the question answered.
            is_duress: True for the duress answer.

        Raises:
            StorageError: If the answer cannot be deleted.
        """
        self._run(
            "delete an old answer of a profile",
            lambda: (
                self._table(_ANSWERS_TABLE)
                .delete()
                .eq("profile_id", profile_id)
                .eq("question_id", question_id)
                # Spelled out, since Python would write the boolean as `True` in the query string.
                .eq("is_duress", "true" if is_duress else "false")
                .execute()
            ),
        )

    def _remove_after_failed_add(self, profile_id: str) -> None:
        """Delete a profile whose answers could not be written, keeping the original error.

        Args:
            profile_id: Identifier of the profile, in canonical UUID form.
        """
        try:
            self._run(
                "remove a profile without answers",
                lambda: self._table(_PROFILES_TABLE).delete().eq("id", profile_id).execute(),
            )
        except StorageError:
            logger.error(
                "Profile %s was stored without its answers and must be deleted.", profile_id
            )

    def _table(self, name: str) -> Any:  # noqa: ANN401
        """Start a request on a table.

        Args:
            name: Name of the table.

        Returns:
            The request builder, untyped: the types of the client leave the JSON values of
            requests and responses partly unknown, and `_rows` checks every response anyway.
        """
        return cast(Any, self._client.table(name))

    def _run(
        self,
        action: str,
        call: Callable[[], _Result],
        conflict: StorageError | None = None,
    ) -> _Result:
        """Run one request, turning every database or network error into `StorageError`.

        Args:
            action: What the request does, for the error message.
            call: The request.
            conflict: Error to raise when the database reports a unique violation, or None to
                raise a plain `StorageError` for it too.

        Returns:
            What the request returns.

        Raises:
            StorageError: If the database refuses the request or cannot be reached; `conflict`
                when given and the refusal is a unique violation.
        """
        try:
            return call()
        except APIError as error:
            if conflict is not None and error.code == _UNIQUE_VIOLATION:
                raise conflict from None
            # Only the PostgreSQL error code is kept: the message may quote the rejected row.
            logger.warning("Supabase refused to %s (code %s).", action, error.code)
            raise StorageError(f"Cannot {action}: the database refused it.") from None
        except httpx.HTTPError as error:
            logger.warning(
                "Supabase could not be reached to %s (%s).", action, type(error).__name__
            )
            raise StorageError(f"Cannot {action}: the database cannot be reached.") from None
