"""Fake crypto adapters for tests: deterministic, fast and NOT secure.

FOR TESTS ONLY. The ciphers XOR the data with a fixed key written in this file and the answer
hasher is a single round of SHA-256, so anyone can read and forge everything they produce. They
exist so that services and API tests run offline and without secrets; real data must always go
through the real adapter (Fernet, scrypt and HMAC).
"""

import hashlib
import hmac
import struct
from itertools import cycle

from sesame.domain.models import Embedding, ModelError
from sesame.ports.crypto import DecryptionError

# Public on purpose: it protects nothing. No byte is zero, so XOR changes every plaintext byte.
_TEST_KEY = b"sesame-fake-crypto-test-key-not-secret"

# Integrity tag appended to every ciphertext, so that altered data is rejected like the real
# authenticated cipher does.
_TAG_SIZE = hashlib.sha256().digest_size

# Little-endian float64 components keep every value exact through a round trip.
_LENGTH_FORMAT = "<I"
_VALUE_FORMAT = "<d"
_LENGTH_SIZE = struct.calcsize(_LENGTH_FORMAT)
_VALUE_SIZE = struct.calcsize(_VALUE_FORMAT)

_TEXT_ENCODING = "utf-8"


def _xor(data: bytes) -> bytes:
    """XOR data with the repeated test key; applying it twice gives the data back.

    Args:
        data: Bytes to transform.

    Returns:
        The transformed bytes, as long as `data`.
    """
    return bytes(byte ^ key for byte, key in zip(data, cycle(_TEST_KEY), strict=False))


def _tag(data: bytes) -> bytes:
    """Compute the integrity tag of a plaintext with the test key.

    Args:
        data: The plaintext to protect.

    Returns:
        The tag, `_TAG_SIZE` bytes long.
    """
    return hmac.new(_TEST_KEY, data, hashlib.sha256).digest()


def _seal(plaintext: bytes) -> bytes:
    """Encrypt a plaintext and append its integrity tag.

    Args:
        plaintext: Bytes to encrypt.

    Returns:
        The XORed plaintext followed by the tag.
    """
    return _xor(plaintext) + _tag(plaintext)


def _open(ciphertext: bytes) -> bytes:
    """Decrypt a ciphertext made by `_seal` and check its integrity tag.

    Args:
        ciphertext: Bytes returned by `_seal`.

    Returns:
        The original plaintext.

    Raises:
        DecryptionError: If the ciphertext is too short or its tag does not match.
    """
    if len(ciphertext) < _TAG_SIZE:
        raise DecryptionError("Ciphertext is too short to hold an integrity tag.")
    body, tag = ciphertext[:-_TAG_SIZE], ciphertext[-_TAG_SIZE:]
    plaintext = _xor(body)
    if not hmac.compare_digest(tag, _tag(plaintext)):
        raise DecryptionError("Ciphertext was altered or made with another key.")
    return plaintext


def _serialize_embedding(embedding: Embedding) -> bytes:
    """Pack an embedding as its value count, its values and its model name.

    Args:
        embedding: The embedding to pack.

    Returns:
        The packed bytes.
    """
    count = len(embedding.values)
    values = struct.pack(f"<{count}d", *embedding.values)
    return struct.pack(_LENGTH_FORMAT, count) + values + embedding.model.encode(_TEXT_ENCODING)


def _deserialize_embedding(data: bytes) -> Embedding:
    """Unpack bytes made by `_serialize_embedding`.

    Args:
        data: The packed bytes.

    Returns:
        The embedding.

    Raises:
        DecryptionError: If the bytes do not describe a valid embedding.
    """
    if len(data) < _LENGTH_SIZE:
        raise DecryptionError("Plaintext is too short to hold an embedding.")
    (count,) = struct.unpack_from(_LENGTH_FORMAT, data)
    model_start = _LENGTH_SIZE + count * _VALUE_SIZE
    if len(data) < model_start:
        raise DecryptionError("Plaintext is shorter than its declared embedding.")
    values = struct.unpack_from(f"<{count}d", data, _LENGTH_SIZE)
    try:
        return Embedding(values=values, model=data[model_start:].decode(_TEXT_ENCODING))
    except (UnicodeDecodeError, ModelError) as error:
        raise DecryptionError("Plaintext does not describe a valid embedding.") from error


class FakeEmbeddingCipher:
    """Test-only embedding cipher: XOR with a fixed public key plus an integrity tag.

    NOT SECURE: the key is in the source code. Every instance shares it, so any instance decrypts
    what another one encrypted.
    """

    def encrypt(self, embedding: Embedding) -> bytes:
        """Encrypt an embedding, its model name included.

        Args:
            embedding: The embedding to protect.

        Returns:
            The ciphertext.
        """
        return _seal(_serialize_embedding(embedding))

    def decrypt(self, ciphertext: bytes) -> Embedding:
        """Decrypt a ciphertext produced by `encrypt`.

        Args:
            ciphertext: The bytes returned by `encrypt`.

        Returns:
            The embedding that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered or is malformed.
        """
        return _deserialize_embedding(_open(ciphertext))


class FakeAnswerHasher:
    """Test-only answer hasher: one round of SHA-256 over salt and answer.

    NOT SECURE: SHA-256 is fast, so answers could be guessed by brute force; the real adapter uses
    scrypt. Salts are deterministic so that tests are repeatable, but still differ at every call.
    """

    def __init__(self) -> None:
        """Start the salt sequence from the beginning."""
        self._salts_issued: int = 0

    def new_salt(self) -> bytes:
        """Return the next salt of a deterministic sequence.

        Returns:
            A salt different from every previous one of this instance.
        """
        self._salts_issued += 1
        return hashlib.sha256(b"fake-salt-%d" % self._salts_issued).digest()

    def hash(self, normalized_answer: str, salt: bytes) -> bytes:
        """Hash a normalized answer with its salt.

        Args:
            normalized_answer: The answer after text normalization.
            salt: The salt of this answer.

        Returns:
            The SHA-256 digest of the salt followed by the answer.
        """
        return hashlib.sha256(salt + normalized_answer.encode(_TEXT_ENCODING)).digest()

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


class FakeNameKeyer:
    """Test-only name keyer: HMAC-SHA256 with the fixed public test key.

    NOT SECURE: the key is in the source code, so anyone can recompute the key of a name.
    """

    def name_key(self, name_normalized: str) -> bytes:
        """Compute the lookup key of a claimed name from its phonetic form.

        Args:
            name_normalized: The phonetic form of the normalized claimed name, as given by
                `normalization.phonetic_name(name_match.normalize_name(...))`.

        Returns:
            The keyed hash of the phonetic form of the normalized claimed name; equal phonetic
            forms always give equal keys.
        """
        return hmac.new(_TEST_KEY, name_normalized.encode(_TEXT_ENCODING), hashlib.sha256).digest()


class FakeNameCipher:
    """Test-only name cipher: XOR with a fixed public key plus an integrity tag.

    NOT SECURE: the key is in the source code. Every instance shares it.
    """

    def encrypt_name(self, name_normalized: str) -> bytes:
        """Encrypt a normalized name.

        Args:
            name_normalized: The claimed name after text normalization.

        Returns:
            The ciphertext.
        """
        return _seal(name_normalized.encode(_TEXT_ENCODING))

    def decrypt_name(self, ciphertext: bytes) -> str:
        """Decrypt a ciphertext produced by `encrypt_name`.

        Args:
            ciphertext: The bytes returned by `encrypt_name`.

        Returns:
            The normalized name that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered or is malformed.
        """
        try:
            return _open(ciphertext).decode(_TEXT_ENCODING)
        except UnicodeDecodeError as error:
            raise DecryptionError("Plaintext is not a valid name.") from error
