"""Tests for the Fernet, scrypt and HMAC crypto adapters: the contract suite plus key handling."""

import base64
import hashlib
import hmac
import logging
import struct
from collections.abc import Callable

import pytest
from cryptography.fernet import Fernet

from sesame.adapters.crypto.fernet_scrypt import (
    KEY_ENV_VAR,
    EmbeddingRangeError,
    FernetEmbeddingCipher,
    FernetNameCipher,
    HmacNameKeyer,
    KeyMissingError,
    ScryptAnswerHasher,
    load_encryption_key,
)
from sesame.config import ScryptSettings, load_settings
from sesame.domain.models import Embedding
from sesame.ports.crypto import (
    AnswerHasher,
    DecryptionError,
    EmbeddingCipher,
    NameCipher,
    NameKeyer,
)
from tests.contracts.test_crypto import (
    ANSWER,
    EMBEDDING,
    NAME,
    AnswerHasherContract,
    EmbeddingCipherContract,
    NameCipherContract,
    NameKeyerContract,
)

# Keys built from fixed byte patterns keep the tests repeatable; they protect nothing.
KEY = base64.urlsafe_b64encode(bytes(range(32)))
OTHER_KEY = base64.urlsafe_b64encode(bytes(range(32, 64)))


def _open_token(ciphertext: bytes) -> bytes:
    """Decrypt a raw adapter ciphertext directly with Fernet and the test key.

    Args:
        ciphertext: A raw Fernet token returned by an adapter.

    Returns:
        The plaintext.
    """
    return Fernet(KEY).decrypt(base64.urlsafe_b64encode(ciphertext))


def _seal_token(plaintext: bytes) -> bytes:
    """Encrypt a plaintext directly with Fernet and the test key, as a raw token.

    Args:
        plaintext: Bytes to encrypt.

    Returns:
        The raw Fernet token.
    """
    return base64.urlsafe_b64decode(Fernet(KEY).encrypt(plaintext))


# Low cost so the suite stays fast; the configured cost is checked separately.
FAST_SCRYPT = ScryptSettings(n=16, r=1, p=1, salt_bytes=16)


@pytest.fixture
def scrypt_settings() -> ScryptSettings:
    """Return the scrypt settings of the default configuration.

    Returns:
        The configured cost parameters and salt length.
    """
    return load_settings().security.scrypt


class TestFernetEmbeddingCipher(EmbeddingCipherContract):
    """The Fernet embedding cipher passes the contract suite."""

    @pytest.fixture
    def cipher(self) -> EmbeddingCipher:
        """Build the Fernet embedding cipher.

        Returns:
            The cipher.
        """
        return FernetEmbeddingCipher(KEY)


class TestScryptAnswerHasher(AnswerHasherContract):
    """The scrypt answer hasher passes the contract suite."""

    @pytest.fixture
    def hasher(self) -> AnswerHasher:
        """Build the scrypt answer hasher with the configured settings.

        Returns:
            The hasher.
        """
        return ScryptAnswerHasher(load_settings().security.scrypt)


class TestHmacNameKeyer(NameKeyerContract):
    """The HMAC name keyer passes the contract suite."""

    @pytest.fixture
    def keyer(self) -> NameKeyer:
        """Build the HMAC name keyer.

        Returns:
            The keyer.
        """
        return HmacNameKeyer(KEY)


class TestFernetNameCipher(NameCipherContract):
    """The Fernet name cipher passes the contract suite."""

    @pytest.fixture
    def name_cipher(self) -> NameCipher:
        """Build the Fernet name cipher.

        Returns:
            The name cipher.
        """
        return FernetNameCipher(KEY)


def test_load_encryption_key_reads_the_variable() -> None:
    """The key comes from `SESAME_ENCRYPTION_KEY`, surrounding spaces ignored."""
    assert load_encryption_key({KEY_ENV_VAR: f"  {KEY.decode()}\n"}) == KEY


def test_load_encryption_key_reads_the_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without an explicit mapping, the process environment is read."""
    monkeypatch.setenv(KEY_ENV_VAR, KEY.decode())

    assert load_encryption_key() == KEY


@pytest.mark.parametrize("environ", [{}, {KEY_ENV_VAR: ""}, {KEY_ENV_VAR: "   "}])
def test_missing_key_raises(environ: dict[str, str]) -> None:
    """A missing or empty key is reported with the variable name."""
    with pytest.raises(KeyMissingError, match=KEY_ENV_VAR):
        load_encryption_key(environ)


@pytest.mark.parametrize(
    "value",
    ["not-a-key", KEY.decode()[:-4], "è" * 44, "c2VjcmV0LXRoYXQtaXMtdG9vLXNob3J0"],
)
def test_invalid_key_raises_without_revealing_it(value: str) -> None:
    """An invalid key is rejected and neither the message nor the cause contains it."""
    with pytest.raises(KeyMissingError, match="not a valid Fernet key") as caught:
        load_encryption_key({KEY_ENV_VAR: value})

    assert value not in str(caught.value)
    assert caught.value.__cause__ is None
    assert caught.value.__suppress_context__


@pytest.mark.parametrize("adapter", [FernetEmbeddingCipher, FernetNameCipher, HmacNameKeyer])
def test_adapters_reject_an_invalid_key(adapter: Callable[[bytes], object]) -> None:
    """Every keyed adapter refuses a key that is not a Fernet key."""
    with pytest.raises(KeyMissingError):
        adapter(b"short")


def test_adapter_representation_hides_the_key() -> None:
    """Printing or logging an adapter never shows the key or the derived HMAC key."""
    for adapter in (FernetEmbeddingCipher(KEY), FernetNameCipher(KEY), HmacNameKeyer(KEY)):
        assert KEY.decode() not in repr(adapter)
        assert KEY.decode() not in str(adapter)


def test_no_log_record_contains_the_key(caplog: pytest.LogCaptureFixture) -> None:
    """Loading the key and using every adapter logs nothing that contains it."""
    caplog.set_level(logging.DEBUG)
    key = load_encryption_key({KEY_ENV_VAR: KEY.decode()})
    FernetEmbeddingCipher(key).decrypt(FernetEmbeddingCipher(key).encrypt(EMBEDDING))
    FernetNameCipher(key).decrypt_name(FernetNameCipher(key).encrypt_name(NAME))
    HmacNameKeyer(key).name_key(NAME)

    assert all(KEY.decode() not in record.getMessage() for record in caplog.records)


def test_embedding_ciphertext_is_a_fernet_token_of_float32_values_and_model() -> None:
    """The plaintext is the value count, float32 values and model name, under the team key."""
    plaintext = _open_token(FernetEmbeddingCipher(KEY).encrypt(EMBEDDING))
    count = len(EMBEDDING.values)

    expected = (
        struct.pack("<I", count)
        + struct.pack(f"<{count}f", *EMBEDDING.values)
        + EMBEDDING.model.encode()
    )
    assert plaintext == expected


def test_embedding_values_are_rounded_to_float32() -> None:
    """Values beyond float32 precision come back as their float32 rounding."""
    cipher = FernetEmbeddingCipher(KEY)
    embedding = Embedding(values=(0.1, -2.0 / 3.0), model="ecapa-tdnn")

    decrypted = cipher.decrypt(cipher.encrypt(embedding))

    expected = struct.unpack("<2f", struct.pack("<2f", *embedding.values))
    assert decrypted == Embedding(values=expected, model=embedding.model)


def test_embedding_beyond_float32_range_raises() -> None:
    """A finite value too large for float32 raises an error defined by the adapter."""
    cipher = FernetEmbeddingCipher(KEY)
    embedding = Embedding(values=(1e39,), model="m")

    with pytest.raises(EmbeddingRangeError, match="float32") as caught:
        cipher.encrypt(embedding)

    assert caught.value.__cause__ is None
    assert "1e+39" not in str(caught.value)


def test_embedding_encrypted_with_another_key_raises() -> None:
    """A ciphertext made with another key is rejected."""
    ciphertext = FernetEmbeddingCipher(OTHER_KEY).encrypt(EMBEDDING)

    with pytest.raises(DecryptionError):
        FernetEmbeddingCipher(KEY).decrypt(ciphertext)


@pytest.mark.parametrize(
    "plaintext",
    [b"", b"\x01\x00", struct.pack("<I", 4) + b"\x00" * 8, struct.pack("<I", 1) + b"\x00" * 4],
)
def test_embedding_with_a_malformed_plaintext_raises(plaintext: bytes) -> None:
    """An authentic token whose content is not an embedding is rejected."""
    with pytest.raises(DecryptionError):
        FernetEmbeddingCipher(KEY).decrypt(_seal_token(plaintext))


def test_embedding_encryption_is_randomized() -> None:
    """Two encryptions of one embedding differ, so equal voiceprints are not linkable."""
    cipher = FernetEmbeddingCipher(KEY)

    assert cipher.encrypt(EMBEDDING) != cipher.encrypt(EMBEDDING)


def test_name_cipher_shares_the_embedding_key() -> None:
    """Names are encrypted with the same Fernet key as the embeddings."""
    ciphertext = FernetNameCipher(KEY).encrypt_name(NAME)

    assert _open_token(ciphertext) == NAME.encode()


def test_name_encrypted_with_another_key_raises() -> None:
    """A name ciphertext made with another key is rejected."""
    ciphertext = FernetNameCipher(OTHER_KEY).encrypt_name(NAME)

    with pytest.raises(DecryptionError):
        FernetNameCipher(KEY).decrypt_name(ciphertext)


def test_name_with_invalid_text_raises() -> None:
    """An authentic token that is not UTF-8 text is rejected."""
    with pytest.raises(DecryptionError):
        FernetNameCipher(KEY).decrypt_name(_seal_token(b"\xff\xfe"))


def test_name_key_is_hmac_sha256_under_a_derived_key() -> None:
    """The name key is an HMAC-SHA256 digest, not keyed with the Fernet key itself."""
    key = HmacNameKeyer(KEY).name_key(NAME)

    assert len(key) == hashlib.sha256().digest_size
    assert key != hmac.new(KEY, NAME.encode(), hashlib.sha256).digest()


def test_name_key_depends_on_the_team_key() -> None:
    """Another team key gives another lookup key, so keys cannot be recomputed without it."""
    assert HmacNameKeyer(KEY).name_key(NAME) == HmacNameKeyer(KEY).name_key(NAME)
    assert HmacNameKeyer(KEY).name_key(NAME) != HmacNameKeyer(OTHER_KEY).name_key(NAME)


def test_salt_length_comes_from_settings(scrypt_settings: ScryptSettings) -> None:
    """Salts are as long as the configured `salt_bytes`."""
    salt = ScryptAnswerHasher(scrypt_settings).new_salt()

    assert len(salt) == scrypt_settings.salt_bytes


def test_hash_is_scrypt_with_the_configured_cost(scrypt_settings: ScryptSettings) -> None:
    """The hash is scrypt over the UTF-8 answer with the configured n, r and p."""
    hasher = ScryptAnswerHasher(scrypt_settings)
    salt = hasher.new_salt()

    expected = hashlib.scrypt(
        ANSWER.encode(), salt=salt, n=scrypt_settings.n, r=scrypt_settings.r, p=scrypt_settings.p
    )
    assert hasher.hash(ANSWER, salt) == expected


def test_hash_changes_with_the_cost() -> None:
    """Changing the configured cost changes the hash, so the settings are really used."""
    salt = b"\x00" * FAST_SCRYPT.salt_bytes
    slower = ScryptSettings(n=FAST_SCRYPT.n * 2, r=1, p=1, salt_bytes=FAST_SCRYPT.salt_bytes)

    assert ScryptAnswerHasher(FAST_SCRYPT).hash(ANSWER, salt) != ScryptAnswerHasher(slower).hash(
        ANSWER, salt
    )


def test_cost_above_the_default_memory_cap_still_works() -> None:
    """A cost needing more than the 32 MiB OpenSSL allows by default is still accepted."""
    heavy = ScryptSettings(n=2**15, r=8, p=1, salt_bytes=FAST_SCRYPT.salt_bytes)
    hasher = ScryptAnswerHasher(heavy)
    salt = hasher.new_salt()

    assert hasher.verify(ANSWER, salt, hasher.hash(ANSWER, salt))


def test_verify_uses_a_constant_time_comparison(monkeypatch: pytest.MonkeyPatch) -> None:
    """`verify` compares with `hmac.compare_digest`."""
    calls: list[tuple[bytes, bytes]] = []
    original = hmac.compare_digest

    def spy(first: bytes, second: bytes) -> bool:
        """Record the comparison, then run the real one."""
        calls.append((first, second))
        return original(first, second)

    monkeypatch.setattr(hmac, "compare_digest", spy)
    hasher = ScryptAnswerHasher(FAST_SCRYPT)
    salt = hasher.new_salt()
    expected = hasher.hash(ANSWER, salt)

    assert hasher.verify(ANSWER, salt, expected) is True
    assert calls == [(expected, expected)]
