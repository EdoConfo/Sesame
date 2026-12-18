"""Contracts for protecting stored biometric and personal data.

Embeddings and claimed names are encrypted on the device before upload, answers are hashed with a
salt, and claimed names are also reduced to a keyed hash for lookup. The keys never leave the team
computers, so the online database holds nothing readable on its own.
"""

from typing import Protocol

from sesame.domain.models import Embedding


class DecryptionError(Exception):
    """Raised when a ciphertext cannot be decrypted.

    The ciphertext was altered, is malformed, or was encrypted with a different key.
    """


class EmbeddingCipher(Protocol):
    """Encrypts embeddings (voiceprints and prosodic baselines) before they are stored.

    The encryption is authenticated: an altered ciphertext is rejected, never decrypted into a
    different embedding.
    """

    def encrypt(self, embedding: Embedding) -> bytes:
        """Encrypt an embedding, its model name included.

        Args:
            embedding: The embedding to protect.

        Returns:
            The ciphertext, opaque to the caller.
        """
        ...

    def decrypt(self, ciphertext: bytes) -> Embedding:
        """Decrypt a ciphertext produced by `encrypt` with the same key.

        Args:
            ciphertext: The bytes returned by `encrypt`.

        Returns:
            An embedding equal to the one that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered, is malformed or was encrypted with
                another key.
        """
        ...


class AnswerHasher(Protocol):
    """Hashes the expected answers to personal questions, like passwords.

    Answers arrive already normalized (see the text normalization in `domain/`): the hasher
    never sees raw transcripts and does not normalize anything itself, so the same spoken answer
    always reaches it as the same string.
    """

    def new_salt(self) -> bytes:
        """Create a fresh random salt for one answer.

        Returns:
            A salt from a cryptographically secure source, different at every call.
        """
        ...

    def hash(self, normalized_answer: str, salt: bytes) -> bytes:
        """Hash a normalized answer with its salt.

        Args:
            normalized_answer: The answer after text normalization.
            salt: The salt of this answer, from `new_salt`.

        Returns:
            The hash; the same answer and salt always give the same hash.
        """
        ...

    def verify(self, normalized_answer: str, salt: bytes, expected: bytes) -> bool:
        """Check a normalized answer against a stored hash.

        The comparison runs in constant time, so its duration reveals nothing about how much of
        the hash matched.

        Args:
            normalized_answer: The answer given, after text normalization.
            salt: The salt stored with the expected hash.
            expected: The hash stored at enrollment.

        Returns:
            True if the answer hashes to `expected` with `salt`, False otherwise.
        """
        ...


class NameKeyer(Protocol):
    """Turns a claimed name into a keyed hash (HMAC) used to find a profile.

    Names arrive already normalized. The key is the only way to find a profile and to check that
    a name is not enrolled twice: it is deterministic, so equal names give equal keys, and it
    cannot be reversed or recomputed without the secret key.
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
        ...


class NameCipher(Protocol):
    """Encrypts claimed names so that the admin list can show them.

    Names arrive already normalized. The encrypted copy is used only to display names to the
    admin, never for lookup or uniqueness, which rely on `NameKeyer`.
    """

    def encrypt_name(self, name_normalized: str) -> bytes:
        """Encrypt a normalized name.

        Args:
            name_normalized: The claimed name after text normalization.

        Returns:
            The ciphertext, opaque to the caller.
        """
        ...

    def decrypt_name(self, ciphertext: bytes) -> str:
        """Decrypt a ciphertext produced by `encrypt_name` with the same key.

        Args:
            ciphertext: The bytes returned by `encrypt_name`.

        Returns:
            The normalized name that was encrypted.

        Raises:
            DecryptionError: If the ciphertext was altered, is malformed or was encrypted with
                another key.
        """
        ...
