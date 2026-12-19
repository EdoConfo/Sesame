"""Real crypto adapters: Fernet for embeddings and names, scrypt for answers, HMAC for names.

Every adapter here is built from the team key in `SESAME_ENCRYPTION_KEY`, read once by
`load_encryption_key`. The key only stays in memory: it is never logged, never shown in a
representation of an adapter and never included in an exception message.
"""

import base64
import binascii
import hashlib
import hmac
import os
import secrets
import struct
from collections.abc import Mapping

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

from sesame.config import ScryptSettings
from sesame.domain.models import Embedding, ModelError
from sesame.ports.crypto import DecryptionError

KEY_ENV_VAR = "SESAME_ENCRYPTION_KEY"

# The name keyer must not reuse the Fernet key as is: a separate key is derived with HKDF
# (RFC 5869), so that the encryption and the lookup keys stay independent. The label binds the
# derived key to this use only.
_NAME_KEY_INFO = b"sesame name keyer v1"
_NAME_KEY_HASH = hashes.SHA256()

# Model outputs are float32, so storing them as little-endian float32 loses nothing and keeps
# ciphertexts small. The value count comes first, so the model name can follow the values.
_COUNT_FORMAT = "<I"
_VALUE_FORMAT = "f"
_COUNT_SIZE = struct.calcsize(_COUNT_FORMAT)
_VALUE_SIZE = struct.calcsize(f"<{_VALUE_FORMAT}")

_TEXT_ENCODING = "utf-8"

# scrypt needs 128 * r * (n + p + 2) bytes of memory (RFC 7914, section 2, as counted by
# OpenSSL), which OpenSSL refuses above a default cap of 32 MiB: passing the exact amount keeps
# every configured cost usable.
_SCRYPT_BLOCK_BYTES = 128
_SCRYPT_OVERHEAD_BLOCKS = 2


class KeyMissingError(Exception):
    """Raised when the encryption key is missing or is not a valid Fernet key.

    The message never contains the key, not even in part.
    """


class EmbeddingRangeError(ValueError):
    """Raised when an embedding value is too large in magnitude to be stored as float32.

    Values must lie within about +/-3.4e38, the float32 range.
    """


def load_encryption_key(environ: Mapping[str, str] | None = None) -> bytes:
    """Read and check the team encryption key from the environment.

    Args:
        environ: Variables to read the key from; the process environment when omitted.

    Returns:
        The key, as url-safe base64 bytes accepted by Fernet.

    Raises:
        KeyMissingError: If `SESAME_ENCRYPTION_KEY` is missing, empty or not a valid Fernet key.
    """
    source = os.environ if environ is None else environ
    value = source.get(KEY_ENV_VAR, "").strip()
    if not value:
        raise KeyMissingError(
            f"{KEY_ENV_VAR} is not set: add the team key to the .env file (see docs/SETUP.md)."
        )
    key = value.encode("ascii", errors="replace")
    _fernet(key)
    return key


def _fernet(key: bytes) -> Fernet:
    """Build a Fernet instance, hiding the key from any error.

    Args:
        key: A Fernet key, url-safe base64 encoded.

    Returns:
        The Fernet instance.

    Raises:
        KeyMissingError: If the key is not 32 url-safe base64-encoded bytes.
    """
    try:
        return Fernet(key)
    except ValueError:
        # Raised without the original error, whose details could echo part of the key.
        raise KeyMissingError(
            f"{KEY_ENV_VAR} is not a valid Fernet key: it must be 32 url-safe base64-encoded "
            "bytes (see docs/SETUP.md)."
        ) from None


def _encrypt(fernet: Fernet, plaintext: bytes) -> bytes:
    """Encrypt a plaintext into a raw Fernet token.

    The token is returned as raw bytes, not in its base64 text form: base64 decoding tolerates a
    missing padding character, so a truncated text token could still be accepted, while every raw
    byte is covered by the HMAC tag. Raw bytes are also a quarter smaller to store.

    Args:
        fernet: The Fernet instance holding the key.
        plaintext: Bytes to encrypt.

    Returns:
        The raw token.
    """
    return base64.urlsafe_b64decode(fernet.encrypt(plaintext))


def _decrypt(fernet: Fernet, ciphertext: bytes) -> bytes:
    """Decrypt and authenticate a raw Fernet token made by `_encrypt`.

    Args:
        fernet: The Fernet instance holding the key.
        ciphertext: The raw token to decrypt.

    Returns:
        The plaintext.

    Raises:
        DecryptionError: If the token was altered, is malformed or was made with another key.
    """
    try:
        return fernet.decrypt(base64.urlsafe_b64encode(ciphertext))
    except (InvalidToken, binascii.Error):
        raise DecryptionError("Ciphertext was altered, is malformed or uses another key.") from None


def _serialize_embedding(embedding: Embedding) -> bytes:
    """Pack an embedding as its value count, its float32 values and its model name.

    Args:
        embedding: The embedding to pack.

    Returns:
        The packed bytes.

    Raises:
        EmbeddingRangeError: If a value lies outside the float32 range.
    """
    count = len(embedding.values)
    try:
        values = struct.pack(f"<{count}{_VALUE_FORMAT}", *embedding.values)
    except OverflowError:
        # The values are not echoed: they are biometric data and must not reach a log.
        raise EmbeddingRangeError("Embedding values must fit in float32.") from None
    return struct.pack(_COUNT_FORMAT, count) + values + embedding.model.encode(_TEXT_ENCODING)


def _deserialize_embedding(data: bytes) -> Embedding:
    """Unpack bytes made by `_serialize_embedding`.

    Args:
        data: The packed bytes.

    Returns:
        The embedding.

    Raises:
        DecryptionError: If the bytes do not describe a valid embedding.
    """
    if len(data) < _COUNT_SIZE:
        raise DecryptionError("Plaintext is too short to hold an embedding.")
    (count,) = struct.unpack_from(_COUNT_FORMAT, data)
    model_start = _COUNT_SIZE + count * _VALUE_SIZE
    if len(data) < model_start:
        raise DecryptionError("Plaintext is shorter than its declared embedding.")
    values = struct.unpack_from(f"<{count}{_VALUE_FORMAT}", data, _COUNT_SIZE)
    try:
        return Embedding(values=values, model=data[model_start:].decode(_TEXT_ENCODING))
    except (UnicodeDecodeError, ModelError) as error:
        raise DecryptionError("Plaintext does not describe a valid embedding.") from error


class FernetEmbeddingCipher:
    """Encrypts embeddings with Fernet (AES-128-CBC with an HMAC-SHA256 tag).

    Values are stored as float32, which is the precision the models produce.
    """

    def __init__(self, key: bytes) -> None:
        """Build the cipher from the team key.

        Args:
            key: The Fernet key, as returned by `load_encryption_key`.

        Raises:
            KeyMissingError: If the key is not a valid Fernet key.
        """
        self._fernet: Fernet = _fernet(key)

    def encrypt(self, embedding: Embedding) -> bytes:
        """Encrypt an embedding, its model name included.

        Args:
            embedding: The embedding to protect.

        Returns:
            The raw Fernet token.

        Raises:
            EmbeddingRangeError: If a value lies outside the float32 range.
        """
        return _encrypt(self._fernet, _serialize_embedding(embedding))

    def decrypt(self, ciphertext: bytes) -> Embedding:
        """Decrypt a ciphertext produced by `encrypt` with the same key.

        Args:
            ciphertext: The bytes returned by `encrypt`.

        Returns:
            The embedding that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered, is malformed or uses another key.
        """
        return _deserialize_embedding(_decrypt(self._fernet, ciphertext))


class ScryptAnswerHasher:
    """Hashes normalized answers with scrypt and a random salt, like passwords.

    scrypt is slow and memory-hungry on purpose (Percival, 2009), so guessing answers by brute
    force is expensive even for someone who obtains the stored hashes.
    """

    def __init__(self, settings: ScryptSettings) -> None:
        """Build the hasher from the configured cost parameters.

        Args:
            settings: scrypt cost parameters and salt length.
        """
        self._settings: ScryptSettings = settings
        self._maxmem: int = (
            _SCRYPT_BLOCK_BYTES * settings.r * (settings.n + settings.p + _SCRYPT_OVERHEAD_BLOCKS)
        )

    def new_salt(self) -> bytes:
        """Create a fresh random salt for one answer.

        Returns:
            `salt_bytes` bytes from the operating system's secure random source.
        """
        return secrets.token_bytes(self._settings.salt_bytes)

    def hash(self, normalized_answer: str, salt: bytes) -> bytes:
        """Hash a normalized answer with its salt.

        Args:
            normalized_answer: The answer after text normalization.
            salt: The salt of this answer, from `new_salt`.

        Returns:
            The scrypt digest; the same answer and salt always give the same digest.
        """
        return hashlib.scrypt(
            normalized_answer.encode(_TEXT_ENCODING),
            salt=salt,
            n=self._settings.n,
            r=self._settings.r,
            p=self._settings.p,
            maxmem=self._maxmem,
        )

    def verify(self, normalized_answer: str, salt: bytes, expected: bytes) -> bool:
        """Check a normalized answer against a stored hash, in constant time.

        Args:
            normalized_answer: The answer given, after text normalization.
            salt: The salt stored with the expected hash.
            expected: The hash stored at enrollment.

        Returns:
            True if the answer hashes to `expected` with `salt`, False otherwise.
        """
        return hmac.compare_digest(self.hash(normalized_answer, salt), expected)


class HmacNameKeyer:
    """Computes name lookup keys with HMAC-SHA256 under a key derived from the team key."""

    def __init__(self, key: bytes) -> None:
        """Derive the HMAC key from the team key.

        Args:
            key: The Fernet key, as returned by `load_encryption_key`.

        Raises:
            KeyMissingError: If the key is not a valid Fernet key.
        """
        _fernet(key)
        hkdf = HKDF(
            algorithm=_NAME_KEY_HASH,
            length=_NAME_KEY_HASH.digest_size,
            salt=None,
            info=_NAME_KEY_INFO,
        )
        self._hmac_key: bytes = hkdf.derive(key)

    def name_key(self, name_normalized: str) -> bytes:
        """Compute the lookup key of a claimed name from its phonetic form.

        Args:
            name_normalized: The phonetic form of the normalized claimed name, as given by
                `normalization.phonetic_name(name_match.normalize_name(...))`.

        Returns:
            The keyed hash of the phonetic form of the normalized claimed name; equal phonetic
            forms always give equal keys.
        """
        return hmac.new(
            self._hmac_key, name_normalized.encode(_TEXT_ENCODING), hashlib.sha256
        ).digest()


class FernetNameCipher:
    """Encrypts claimed names with Fernet, with the same key as the embeddings."""

    def __init__(self, key: bytes) -> None:
        """Build the cipher from the team key.

        Args:
            key: The Fernet key, as returned by `load_encryption_key`.

        Raises:
            KeyMissingError: If the key is not a valid Fernet key.
        """
        self._fernet: Fernet = _fernet(key)

    def encrypt_name(self, name_normalized: str) -> bytes:
        """Encrypt a normalized name.

        Args:
            name_normalized: The claimed name after text normalization.

        Returns:
            The raw Fernet token.
        """
        return _encrypt(self._fernet, name_normalized.encode(_TEXT_ENCODING))

    def decrypt_name(self, ciphertext: bytes) -> str:
        """Decrypt a ciphertext produced by `encrypt_name` with the same key.

        Args:
            ciphertext: The bytes returned by `encrypt_name`.

        Returns:
            The normalized name that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered, is malformed or uses another key.
        """
        try:
            return _decrypt(self._fernet, ciphertext).decode(_TEXT_ENCODING)
        except UnicodeDecodeError as error:
            raise DecryptionError("Plaintext is not a valid name.") from error
