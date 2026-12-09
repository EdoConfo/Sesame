"""Choice of the questions asked at each verification, real ones mixed with decoys.

An attacker who claims a name must not learn which questions belong to that user, nor whether the
name is enrolled at all. Each session therefore mixes some of the user's assigned questions with
decoys, in a shuffled order. Answers to decoys are ignored when scoring, but nothing in the list
tells them apart: only the caller, who holds the assigned ids, knows which are real.

Counting how often each question comes up over many sessions on the same name must not tell them
apart either. The decoys are therefore drawn from a fixed decoy set of the same size as the
assigned set, derived from the name key by `decoys_for_name`, so that every question of the two
sets can come up with the same probability, `n_real / assigned_per_user`.

Nor must counting which questions come up together in the same session. Drawing the real
questions and the decoys independently would not do: two questions of the same set would then
come up together with probability `n(n-1) / (m(m-1))` and one of each with probability
`(n/m)^2`, which is higher (`n` real questions asked, `m` assigned). Splitting the questions by
these pair counts recovers the two sets after a few hundred sessions. Instead, `pair_questions`
pairs each assigned question with one decoy in a fixed order derived from the name key, and
`select_questions` asks both questions of `n_real` pairs drawn at random. Any two questions that
are not partners then come up together with the same probability, whether they belong to the same
set or not, so counting reveals at most the pairs, and each pair still hides which of its two
questions is real: `2^m` candidate assigned sets remain.

A name that is not enrolled has no assigned questions. It gets a stand-in set derived from its
keyed hash by `questions_for_unknown`, so that the same name always meets the same questions, as
an enrolled user would. Without this, asking an unknown name a fresh random set every time would
reveal that it is not enrolled. The stand-in set then takes the place of the assigned set:
`decoys_for_name`, `pair_questions` and `select_questions` follow exactly the same path as for an
enrolled name.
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


def pair_questions(
    name_key: bytes, assigned: Sequence[str], decoys: Sequence[str]
) -> list[tuple[str, str]]:
    """Pair each assigned question with one decoy in a fixed order derived from the name key.

    Both sets are ordered by a hash of the name key and each question id, as in
    `questions_for_unknown`, and the i-th assigned question is paired with the i-th decoy. The
    pairs are therefore always the same for a name, so counting which questions come up together
    over many sessions reveals at most these pairs, and each pair still hides which of its two
    questions is real.

    Args:
        name_key: Keyed hash (HMAC) of the claimed name, not empty.
        assigned: Ids of the questions assigned to the user, or the stand-in set of an unknown
            name, without repetitions.
        decoys: Ids of the decoy set of the name, from `decoys_for_name`, of the same size as
            `assigned`, without repetitions and sharing no id with it.

    Returns:
        One `(assigned, decoy)` pair per assigned question, always the same for the same name
        key and sets, whatever order they are listed in.

    Raises:
        DecoyError: If the name key is empty, the two sets differ in size, repeat an id or share
            an id with each other.
    """
    if not name_key:
        raise DecoyError("the name key is empty")
    if len(assigned) != len(decoys):
        raise DecoyError(
            f"cannot pair {len(assigned)} assigned questions with {len(decoys)} decoys: "
            "the two sets differ in size"
        )
    _check_unique(assigned, "assigned")
    _check_unique(decoys, "decoy")
    if not set(assigned).isdisjoint(decoys):
        raise DecoyError("the assigned and decoy questions repeat an id")
    return list(zip(_ranked(name_key, assigned), _ranked(name_key, decoys), strict=True))


def select_questions(
    pairs: Sequence[tuple[str, str]], n_pairs: int, rng: random.Random
) -> list[str]:
    """Pick the questions asked in one verification session: both questions of random pairs.

    The pairs are a random subset of those of `pair_questions`, so a user is not always asked the
    same assigned questions; both questions of each pair are asked, one real and one decoy. The
    questions are shuffled together, so their position does not tell them apart.

    Args:
        pairs: The `(assigned, decoy)` pairs of the name, from `pair_questions`, without
            repeated ids.
        n_pairs: Number of pairs to ask, that is the number of real questions, between 1 and the
            number of pairs.
        rng: Source of randomness; pass `random.SystemRandom()` in the running system and a
            seeded `random.Random` in tests.

    Returns:
        `2 * n_pairs` distinct question ids in shuffled order.

    Raises:
        DecoyError: If the pairs repeat an id or `n_pairs` is out of range.
    """
    _check_unique([question_id for pair in pairs for question_id in pair], "paired")
    if not 1 <= n_pairs <= len(pairs):
        raise DecoyError(
            f"cannot ask {n_pairs} pairs out of {len(pairs)}: need 1 to the number of pairs"
        )
    selected = [question_id for pair in rng.sample(list(pairs), n_pairs) for question_id in pair]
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
    enrollment and use the result as the assigned set, both in `decoys_for_name` and in
    `pair_questions`.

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
    return _ranked(name_key, pool)[:n]


def _ranked(name_key: bytes, pool: Sequence[str]) -> list[str]:
    """Sort the pool in the fixed order of one name.

    Args:
        name_key: Keyed hash (HMAC) of the claimed name.
        pool: Ids of every question in the pool.

    Returns:
        The pool ids ordered by `_rank`.
    """
    # Break ties on the id so the order is total even in the unlikely case of equal digests.
    return sorted(pool, key=lambda question_id: (_rank(name_key, question_id), question_id))


def decoys_for_name(
    name_key: bytes, assigned: Sequence[str], pool: Sequence[str], n: int
) -> list[str]:
    """Derive the fixed decoy set of a name.

    The pool questions not in `assigned` are ordered by a hash of the name key and each question
    id, as in `questions_for_unknown`, and the first `n` are kept. A fixed set, rather than fresh
    decoys from the whole rest of the pool at each session, makes every decoy come up as often as
    every assigned question, so counting questions over many sessions does not point out the
    assigned ones.

    Ask for as many decoys as questions are assigned at enrollment, and pass the result to
    `pair_questions` as the decoy set.

    Args:
        name_key: Keyed hash (HMAC) of the claimed name, not empty.
        assigned: Ids of the questions assigned to the user, or the stand-in set of an unknown
            name, without repetitions.
        pool: Ids of every question in the pool, without repetitions.
        n: Number of decoys to derive, between 1 and the number of pool questions not in
            `assigned`.

    Returns:
        `n` distinct pool question ids not in `assigned`, always the same for the same name key,
        assigned set and pool, whatever order the pool is listed in.

    Raises:
        DecoyError: If the name key is empty, `assigned` or the pool repeat an id, or `n` is out
            of range.
    """
    if not name_key:
        raise DecoyError("the name key is empty")
    _check_unique(assigned, "assigned")
    _check_unique(pool, "pool")
    assigned_set = set(assigned)
    candidates = [question_id for question_id in pool if question_id not in assigned_set]
    if not 1 <= n <= len(candidates):
        raise DecoyError(
            f"cannot derive {n} decoys from {len(candidates)} unassigned questions: "
            "need 1 to the number of unassigned questions"
        )
    return _ranked(name_key, candidates)[:n]
