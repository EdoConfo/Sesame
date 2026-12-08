"""Choice of the questions asked at each verification, real ones mixed with decoys.

An attacker who claims a name must not learn which questions belong to that user, nor whether the
name is enrolled at all. Each session therefore mixes some of the user's assigned questions with
decoys drawn from the rest of the pool, in a shuffled order. Answers to decoys are ignored when
scoring, but nothing in the list tells them apart: only the caller, who holds the assigned ids,
knows which are real.

A name that is not enrolled has no assigned questions. It gets a stand-in set derived from its
keyed hash, so that the same name always meets the same questions, as an enrolled user would.
Without this, asking an unknown name a fresh random set every time would reveal that it is not
enrolled.
"""

import hashlib
import random
from collections.abc import Sequence
from typing import Final

# Separates the name key from the question id in the hashed input.
_SEPARATOR: Final = b"\x00"


class DecoyError(ValueError):
    """Raised when the questions available cannot serve the requested selection."""


def _check_unique(ids: Sequence[str], what: str) -> None:
    """Check that a sequence of question ids holds no repetition.

    Args:
        ids: Question ids to check.
        what: Name of the sequence, used in the error message.

    Raises:
        DecoyError: If an id appears more than once.
    """
    if len(set(ids)) != len(ids):
        raise DecoyError(f"the {what} questions repeat an id")


def select_questions(
    assigned: Sequence[str],
    pool: Sequence[str],
    n_real: int,
    n_decoys: int,
    rng: random.Random,
) -> list[str]:
    """Pick the questions asked in one verification session, real ones mixed with decoys.

    The real questions are a random subset of the assigned ones, so a user is not always asked the
    same ones; the decoys come from the pool minus the assigned questions, so a decoy is never a
    question the user can answer. The two groups are shuffled together, so their position does
    not tell them apart.

    Args:
        assigned: Ids of the questions assigned to the user at enrollment, without repetitions.
        pool: Ids of every question in the pool, without repetitions.
        n_real: Number of assigned questions to ask, between 1 and the number assigned.
        n_decoys: Number of decoys to add, between 0 and the number of pool questions not
            assigned to the user.
        rng: Source of randomness; pass `random.SystemRandom()` in the running system and a
            seeded `random.Random` in tests.

    Returns:
        `n_real + n_decoys` distinct question ids in shuffled order.

    Raises:
        DecoyError: If `assigned` or `pool` repeat an id, or there are not enough assigned
            questions or decoy candidates for the counts requested.
    """
    _check_unique(assigned, "assigned")
    _check_unique(pool, "pool")
    if not 1 <= n_real <= len(assigned):
        raise DecoyError(
            f"cannot ask {n_real} real questions from {len(assigned)} assigned: "
            "need 1 to the number assigned"
        )
    assigned_set = set(assigned)
    # Keep the pool order so that a seeded generator always draws the same decoys.
    candidates = [question_id for question_id in pool if question_id not in assigned_set]
    if not 0 <= n_decoys <= len(candidates):
        raise DecoyError(
            f"cannot add {n_decoys} decoys from {len(candidates)} unassigned questions: "
            "need 0 to the number of unassigned questions"
        )
    selected = rng.sample(list(assigned), n_real) + rng.sample(candidates, n_decoys)
    rng.shuffle(selected)
    return selected


def _rank(name_key: bytes, question_id: str) -> bytes:
    """Compute the position of a question in the stand-in order of one name.

    Args:
        name_key: Keyed hash (HMAC) of the claimed name.
        question_id: Id of a question in the pool.

    Returns:
        A SHA-256 digest; sorting the pool by it gives a fixed order for each name.
    """
    return hashlib.sha256(name_key + _SEPARATOR + question_id.encode("utf-8")).digest()


def questions_for_unknown(name_key: bytes, pool: Sequence[str], n: int) -> list[str]:
    """Derive the stand-in questions of a name that is not enrolled.

    The pool is ordered by a hash of the name key and each question id, and the first `n` are
    kept. A hash, rather than a generator seeded with the key, keeps the result the same across
    Python versions and whatever order the pool is listed in. The name key is already a keyed
    hash, so the result cannot be predicted without the server key.

    To follow the same path as an enrolled user, ask for as many questions as are assigned at
    enrollment and pass the result to `select_questions` as the assigned set.

    Args:
        name_key: Keyed hash (HMAC) of the claimed name, not empty.
        pool: Ids of every question in the pool, without repetitions.
        n: Number of questions to derive, between 1 and the size of the pool.

    Returns:
        `n` distinct question ids, always the same for the same name key and pool.

    Raises:
        DecoyError: If the name key is empty, the pool repeats an id or `n` is out of range.
    """
    if not name_key:
        raise DecoyError("the name key is empty")
    _check_unique(pool, "pool")
    if not 1 <= n <= len(pool):
        raise DecoyError(
            f"cannot derive {n} questions from a pool of {len(pool)}: need 1 to the pool size"
        )
    # Break ties on the id so the order is total even in the unlikely case of equal digests.
    ranked = sorted(pool, key=lambda question_id: (_rank(name_key, question_id), question_id))
    return ranked[:n]
