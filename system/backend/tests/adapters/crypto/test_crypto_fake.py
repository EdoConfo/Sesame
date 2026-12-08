"""Tests for the fake crypto adapters: the contract suite plus their test-only behaviour."""

import pytest

from sesame.adapters.crypto.fake import (
    FakeAnswerHasher,
    FakeEmbeddingCipher,
    FakeNameCipher,
    FakeNameKeyer,
)
from sesame.domain.models import Embedding
from sesame.ports.crypto import AnswerHasher, EmbeddingCipher, NameCipher, NameKeyer
from tests.contracts.test_crypto import (
    EMBEDDING,
    NAME,
    AnswerHasherContract,
    EmbeddingCipherContract,
    NameCipherContract,
    NameKeyerContract,
)


class TestFakeEmbeddingCipher(EmbeddingCipherContract):
    """The fake embedding cipher passes the contract suite."""

    @pytest.fixture
    def cipher(self) -> EmbeddingCipher:
        """Build the fake embedding cipher.

        Returns:
            The cipher.
        """
        return FakeEmbeddingCipher()


class TestFakeAnswerHasher(AnswerHasherContract):
    """The fake answer hasher passes the contract suite."""

    @pytest.fixture
    def hasher(self) -> AnswerHasher:
        """Build the fake answer hasher.

        Returns:
            The hasher.
        """
        return FakeAnswerHasher()


class TestFakeNameKeyer(NameKeyerContract):
    """The fake name keyer passes the contract suite."""

    @pytest.fixture
    def keyer(self) -> NameKeyer:
        """Build the fake name keyer.

        Returns:
            The keyer.
        """
        return FakeNameKeyer()


class TestFakeNameCipher(NameCipherContract):
    """The fake name cipher passes the contract suite."""

    @pytest.fixture
    def name_cipher(self) -> NameCipher:
        """Build the fake name cipher.

        Returns:
            The name cipher.
        """
        return FakeNameCipher()


def test_embedding_cipher_instances_share_the_fixed_key() -> None:
    """Any fake instance decrypts what another one encrypted, since the key is fixed."""
    ciphertext = FakeEmbeddingCipher().encrypt(EMBEDDING)

    assert FakeEmbeddingCipher().decrypt(ciphertext) == EMBEDDING


def test_embedding_cipher_keeps_float64_values_exact() -> None:
    """Values that float32 cannot represent come back unchanged."""
    embedding = Embedding(values=(0.1, 1e-300, -2.0 / 3.0), model="test")
    cipher = FakeEmbeddingCipher()

    assert cipher.decrypt(cipher.encrypt(embedding)) == embedding


def test_name_cipher_instances_share_the_fixed_key() -> None:
    """Any fake instance decrypts a name another one encrypted."""
    ciphertext = FakeNameCipher().encrypt_name(NAME)

    assert FakeNameCipher().decrypt_name(ciphertext) == NAME


def test_name_keyer_instances_give_the_same_key() -> None:
    """Two fake keyers give the same key for a name, so lookups work across instances."""
    assert FakeNameKeyer().name_key(NAME) == FakeNameKeyer().name_key(NAME)


def test_answer_hasher_salts_are_repeatable() -> None:
    """Two fresh fake hashers produce the same salt sequence, so tests are repeatable."""
    first, second = FakeAnswerHasher(), FakeAnswerHasher()

    assert [first.new_salt() for _ in range(3)] == [second.new_salt() for _ in range(3)]
