"""Contract suite for the crypto ports.

Each class checks one port. An adapter runs the suite by subclassing the class in its own test
module and overriding the fixture that builds it; the classes here are not collected on their
own, since they have no adapter to test.
"""

import struct

import pytest

from sesame.domain.models import Embedding
from sesame.ports.crypto import (
    AnswerHasher,
    DecryptionError,
    EmbeddingCipher,
    NameCipher,
    NameKeyer,
)

# Model outputs are float32, so the test values are exactly representable in float32: a cipher
# that stores float32 bytes must still give back an equal embedding.
EMBEDDING = Embedding(values=(0.5, -1.25, 3.0, 0.0078125), model="ecapa-tdnn")
OTHER_EMBEDDING = Embedding(values=(1.0, 2.0), model="mfcc-gmm-ubm")

ANSWER = "rome"
OTHER_ANSWER = "milan"

NAME = "mario rossi"
OTHER_NAME = "maria rossi"
# Normalized Italian names may keep accented letters.
ACCENTED_NAME = "niccolò lucà"

# Where a single bit is flipped in a ciphertext: first, middle and last byte.
TAMPER_POSITIONS = ["first", "middle", "last"]
MALFORMED_CIPHERTEXTS = [b"", b"\x00", b"not a ciphertext at all"]


def _flip_bit(ciphertext: bytes, position: str) -> bytes:
    """Flip the lowest bit of one byte of a ciphertext.

    Args:
        ciphertext: The ciphertext to alter, at least one byte long.
        position: Which byte to alter: "first", "middle" or "last".

    Returns:
        A copy of the ciphertext with one byte changed.
    """
    index = {"first": 0, "middle": len(ciphertext) // 2, "last": len(ciphertext) - 1}[position]
    altered = bytearray(ciphertext)
    altered[index] ^= 0x01
    return bytes(altered)


class EmbeddingCipherContract:
    """Checks every `EmbeddingCipher` must pass."""

    @pytest.fixture
    def cipher(self) -> EmbeddingCipher:
        """Build the cipher under test; adapters override this fixture.

        Returns:
            The cipher.
        """
        raise NotImplementedError

    @pytest.mark.parametrize("embedding", [EMBEDDING, OTHER_EMBEDDING])
    def test_decrypt_gives_back_the_encrypted_embedding(
        self, cipher: EmbeddingCipher, embedding: Embedding
    ) -> None:
        """Encrypting then decrypting returns an equal embedding, model name included."""
        assert cipher.decrypt(cipher.encrypt(embedding)) == embedding

    def test_ciphertext_differs_from_the_plaintext(self, cipher: EmbeddingCipher) -> None:
        """The ciphertext reveals neither the model name nor the values."""
        ciphertext = cipher.encrypt(EMBEDDING)

        assert EMBEDDING.model.encode() not in ciphertext
        for value_format in ("f", "d"):
            packed = struct.pack(f"<{len(EMBEDDING.values)}{value_format}", *EMBEDDING.values)
            assert packed not in ciphertext
        assert ciphertext != cipher.encrypt(OTHER_EMBEDDING)

    @pytest.mark.parametrize("position", TAMPER_POSITIONS)
    def test_tampered_ciphertext_raises(self, cipher: EmbeddingCipher, position: str) -> None:
        """An altered ciphertext is rejected, never decrypted into another embedding."""
        ciphertext = _flip_bit(cipher.encrypt(EMBEDDING), position)

        with pytest.raises(DecryptionError):
            cipher.decrypt(ciphertext)

    def test_truncated_ciphertext_raises(self, cipher: EmbeddingCipher) -> None:
        """A ciphertext missing its last byte is rejected."""
        ciphertext = cipher.encrypt(EMBEDDING)

        with pytest.raises(DecryptionError):
            cipher.decrypt(ciphertext[:-1])

    @pytest.mark.parametrize("ciphertext", MALFORMED_CIPHERTEXTS)
    def test_malformed_ciphertext_raises(self, cipher: EmbeddingCipher, ciphertext: bytes) -> None:
        """Bytes that never came from `encrypt` are rejected."""
        with pytest.raises(DecryptionError):
            cipher.decrypt(ciphertext)


class AnswerHasherContract:
    """Checks every `AnswerHasher` must pass."""

    @pytest.fixture
    def hasher(self) -> AnswerHasher:
        """Build the hasher under test; adapters override this fixture.

        Returns:
            The hasher.
        """
        raise NotImplementedError

    def test_new_salt_differs_at_every_call(self, hasher: AnswerHasher) -> None:
        """Two answers never share a salt."""
        salts = {hasher.new_salt() for _ in range(10)}

        assert len(salts) == 10
        assert all(salts)

    def test_same_answer_and_salt_give_the_same_hash(self, hasher: AnswerHasher) -> None:
        """Hashing is deterministic for a given answer and salt."""
        salt = hasher.new_salt()

        assert hasher.hash(ANSWER, salt) == hasher.hash(ANSWER, salt)

    def test_different_salt_gives_a_different_hash(self, hasher: AnswerHasher) -> None:
        """The same answer hashed with two salts gives two hashes."""
        assert hasher.hash(ANSWER, hasher.new_salt()) != hasher.hash(ANSWER, hasher.new_salt())

    def test_different_answer_gives_a_different_hash(self, hasher: AnswerHasher) -> None:
        """Two answers hashed with the same salt give two hashes."""
        salt = hasher.new_salt()

        assert hasher.hash(ANSWER, salt) != hasher.hash(OTHER_ANSWER, salt)

    def test_hash_does_not_contain_the_answer(self, hasher: AnswerHasher) -> None:
        """The stored hash does not reveal the answer."""
        assert ANSWER.encode() not in hasher.hash(ANSWER, hasher.new_salt())

    def test_verify_accepts_the_right_answer(self, hasher: AnswerHasher) -> None:
        """The enrolled answer with its salt matches the stored hash."""
        salt = hasher.new_salt()
        expected = hasher.hash(ANSWER, salt)

        assert hasher.verify(ANSWER, salt, expected) is True

    def test_verify_rejects_a_wrong_answer(self, hasher: AnswerHasher) -> None:
        """Another answer does not match the stored hash."""
        salt = hasher.new_salt()
        expected = hasher.hash(ANSWER, salt)

        assert hasher.verify(OTHER_ANSWER, salt, expected) is False

    def test_verify_rejects_a_wrong_salt(self, hasher: AnswerHasher) -> None:
        """The right answer with another salt does not match the stored hash."""
        expected = hasher.hash(ANSWER, hasher.new_salt())

        assert hasher.verify(ANSWER, hasher.new_salt(), expected) is False

    def test_verify_rejects_an_empty_expected_hash(self, hasher: AnswerHasher) -> None:
        """A missing stored hash never matches."""
        assert hasher.verify(ANSWER, hasher.new_salt(), b"") is False


class NameKeyerContract:
    """Checks every `NameKeyer` must pass."""

    @pytest.fixture
    def keyer(self) -> NameKeyer:
        """Build the keyer under test; adapters override this fixture.

        Returns:
            The keyer.
        """
        raise NotImplementedError

    def test_same_name_gives_the_same_key(self, keyer: NameKeyer) -> None:
        """Equal names give equal keys, so a profile can be found again."""
        assert keyer.name_key(NAME) == keyer.name_key(NAME)

    def test_different_names_give_different_keys(self, keyer: NameKeyer) -> None:
        """Names differing by one letter give different keys."""
        assert keyer.name_key(NAME) != keyer.name_key(OTHER_NAME)

    def test_key_does_not_contain_the_name(self, keyer: NameKeyer) -> None:
        """The lookup key does not reveal the name."""
        assert NAME.encode() not in keyer.name_key(NAME)


class NameCipherContract:
    """Checks every `NameCipher` must pass."""

    @pytest.fixture
    def name_cipher(self) -> NameCipher:
        """Build the name cipher under test; adapters override this fixture.

        Returns:
            The name cipher.
        """
        raise NotImplementedError

    @pytest.mark.parametrize("name", [NAME, ACCENTED_NAME])
    def test_decrypt_gives_back_the_encrypted_name(
        self, name_cipher: NameCipher, name: str
    ) -> None:
        """Encrypting then decrypting returns the same name."""
        assert name_cipher.decrypt_name(name_cipher.encrypt_name(name)) == name

    def test_ciphertext_differs_from_the_name(self, name_cipher: NameCipher) -> None:
        """The ciphertext does not reveal the name."""
        ciphertext = name_cipher.encrypt_name(NAME)

        assert NAME.encode() not in ciphertext
        assert ciphertext != name_cipher.encrypt_name(OTHER_NAME)

    @pytest.mark.parametrize("position", TAMPER_POSITIONS)
    def test_tampered_ciphertext_raises(self, name_cipher: NameCipher, position: str) -> None:
        """An altered ciphertext is rejected, never decrypted into another name."""
        ciphertext = _flip_bit(name_cipher.encrypt_name(NAME), position)

        with pytest.raises(DecryptionError):
            name_cipher.decrypt_name(ciphertext)

    def test_truncated_ciphertext_raises(self, name_cipher: NameCipher) -> None:
        """A ciphertext missing its last byte is rejected."""
        ciphertext = name_cipher.encrypt_name(NAME)

        with pytest.raises(DecryptionError):
            name_cipher.decrypt_name(ciphertext[:-1])

    @pytest.mark.parametrize("ciphertext", MALFORMED_CIPHERTEXTS)
    def test_malformed_ciphertext_raises(self, name_cipher: NameCipher, ciphertext: bytes) -> None:
        """Bytes that never came from `encrypt_name` are rejected."""
        with pytest.raises(DecryptionError):
            name_cipher.decrypt_name(ciphertext)
