"""Tests for mixing real questions with decoys, for decoy sets and for unknown names."""

import random
from collections import Counter

import pytest

from sesame.domain.decoys import (
    DecoyError,
    decoys_for_name,
    questions_for_unknown,
    select_questions,
)

SEED = 1234
POOL = [f"q{number:02d}" for number in range(1, 21)]
ASSIGNED = ["q02", "q05", "q07", "q11", "q13", "q17"]
DECOYS = ["q01", "q04", "q09", "q12", "q15", "q20"]
NAME_KEY = bytes(range(32))
OTHER_NAME_KEY = bytes(range(1, 33))
SESSIONS = 6000
# Largest relative gap allowed between a question's count and the expected one over the sessions.
FREQUENCY_TOLERANCE = 0.1


def test_select_returns_the_requested_counts() -> None:
    """The selection holds the requested number of real questions and decoys, all distinct."""
    selected = select_questions(ASSIGNED, DECOYS, 2, 2, random.Random(SEED))

    assert len(selected) == 4
    assert len(set(selected)) == 4
    assert len(set(selected) & set(ASSIGNED)) == 2


def test_decoys_come_only_from_the_decoy_set() -> None:
    """Every question outside the real ones belongs to the decoy set given."""
    rng = random.Random(SEED)

    for _ in range(50):
        selected = select_questions(ASSIGNED, DECOYS, 3, 3, rng)
        decoys = [question_id for question_id in selected if question_id not in ASSIGNED]
        assert len(decoys) == 3
        assert set(decoys) <= set(DECOYS)


def test_select_is_reproducible_with_the_same_seed() -> None:
    """The same seed gives the same selection in the same order."""
    first = select_questions(ASSIGNED, DECOYS, 2, 2, random.Random(SEED))
    second = select_questions(ASSIGNED, DECOYS, 2, 2, random.Random(SEED))

    assert first == second


def test_real_questions_do_not_always_come_first() -> None:
    """Shuffling puts real questions in different positions across sessions."""
    rng = random.Random(SEED)

    first_is_real = {
        select_questions(ASSIGNED, DECOYS, 1, 1, rng)[0] in ASSIGNED for _ in range(50)
    }

    assert first_is_real == {True, False}


def test_real_questions_vary_between_sessions() -> None:
    """A user is not always asked the same assigned questions."""
    rng = random.Random(SEED)

    real_sets = {
        frozenset(set(select_questions(ASSIGNED, DECOYS, 2, 2, rng)) & set(ASSIGNED))
        for _ in range(30)
    }

    assert len(real_sets) > 1


def test_select_without_decoys() -> None:
    """With no decoys requested only assigned questions are returned."""
    selected = select_questions(ASSIGNED, DECOYS, 3, 0, random.Random(SEED))

    assert len(selected) == 3
    assert set(selected) <= set(ASSIGNED)


def test_select_uses_every_question_available() -> None:
    """Asking every assigned question and every decoy returns both sets."""
    selected = select_questions(ASSIGNED, DECOYS, len(ASSIGNED), len(DECOYS), random.Random(SEED))

    assert sorted(selected) == sorted(ASSIGNED + DECOYS)


def test_select_does_not_change_the_inputs() -> None:
    """The caller's lists are left untouched."""
    assigned = list(ASSIGNED)
    decoys = list(DECOYS)

    select_questions(assigned, decoys, 2, 2, random.Random(SEED))

    assert assigned == ASSIGNED
    assert decoys == DECOYS


@pytest.mark.parametrize("n_real", [0, -1, len(ASSIGNED) + 1])
def test_select_real_count_out_of_range_rejected(n_real: int) -> None:
    """A real count below 1 or above the number assigned is rejected."""
    with pytest.raises(DecoyError, match="real questions"):
        select_questions(ASSIGNED, DECOYS, n_real, 1, random.Random(SEED))


@pytest.mark.parametrize("n_decoys", [-1, len(DECOYS) + 1])
def test_select_decoy_count_out_of_range_rejected(n_decoys: int) -> None:
    """A negative decoy count or one above the size of the decoy set is rejected."""
    with pytest.raises(DecoyError, match="decoys"):
        select_questions(ASSIGNED, DECOYS, 1, n_decoys, random.Random(SEED))


def test_select_no_decoys_available() -> None:
    """An empty decoy set leaves no question to use as a decoy."""
    with pytest.raises(DecoyError, match="decoys"):
        select_questions(ASSIGNED, [], 1, 1, random.Random(SEED))


@pytest.mark.parametrize(
    ("assigned", "decoys"),
    [
        (["q01", "q01"], DECOYS),
        (ASSIGNED, ["q01", "q01", "q04"]),
        (ASSIGNED, ["q01", ASSIGNED[0]]),
    ],
)
def test_select_repeated_id_rejected(assigned: list[str], decoys: list[str]) -> None:
    """Assigned or decoy questions that repeat an id, within or across the sets, are rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        select_questions(assigned, decoys, 1, 0, random.Random(SEED))


def test_decoy_error_is_a_value_error() -> None:
    """Callers can catch the error as a `ValueError`."""
    with pytest.raises(ValueError):
        select_questions(ASSIGNED, DECOYS, 0, 0, random.Random(SEED))


def test_decoys_for_name_are_distinct_unassigned_pool_questions() -> None:
    """The decoy set holds the requested number of distinct pool questions, none assigned."""
    decoys = decoys_for_name(NAME_KEY, ASSIGNED, POOL, len(ASSIGNED))

    assert len(decoys) == len(ASSIGNED)
    assert len(set(decoys)) == len(decoys)
    assert set(decoys) <= set(POOL) - set(ASSIGNED)


def test_decoys_for_name_are_always_the_same() -> None:
    """The same name key, assigned set and pool always give the same decoys in the same order."""
    assert decoys_for_name(NAME_KEY, ASSIGNED, POOL, 6) == decoys_for_name(
        NAME_KEY, ASSIGNED, POOL, 6
    )


def test_decoys_for_name_ignore_the_pool_order() -> None:
    """Listing the pool in another order does not change the decoys of a name."""
    shuffled = list(POOL)
    random.Random(SEED).shuffle(shuffled)

    assert decoys_for_name(NAME_KEY, ASSIGNED, shuffled, 6) == decoys_for_name(
        NAME_KEY, ASSIGNED, POOL, 6
    )


def test_decoys_for_name_differ_between_names() -> None:
    """Different name keys get different decoy sets."""
    keys = [bytes([number]) * 32 for number in range(20)]

    sets = {frozenset(decoys_for_name(key, ASSIGNED, POOL, 6)) for key in keys}

    assert len(sets) > 1


def test_decoys_for_name_use_every_unassigned_question() -> None:
    """Asking for as many decoys as unassigned questions returns all of them."""
    decoys = decoys_for_name(NAME_KEY, ASSIGNED, POOL, len(POOL) - len(ASSIGNED))

    assert sorted(decoys) == sorted(set(POOL) - set(ASSIGNED))


@pytest.mark.parametrize("n", [0, -1, len(POOL) - len(ASSIGNED) + 1])
def test_decoys_for_name_count_out_of_range_rejected(n: int) -> None:
    """A count below 1 or above the number of unassigned questions is rejected."""
    with pytest.raises(DecoyError, match="cannot derive"):
        decoys_for_name(NAME_KEY, ASSIGNED, POOL, n)


def test_decoys_for_name_whole_pool_assigned_rejected() -> None:
    """A name assigned the whole pool leaves no question to use as a decoy."""
    with pytest.raises(DecoyError, match="cannot derive"):
        decoys_for_name(NAME_KEY, POOL, POOL, 1)


@pytest.mark.parametrize(
    ("assigned", "pool"),
    [(["q01", "q01"], POOL), (ASSIGNED, ["q01", "q01", "q02"])],
)
def test_decoys_for_name_repeated_id_rejected(assigned: list[str], pool: list[str]) -> None:
    """Assigned questions or a pool that repeat an id are rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        decoys_for_name(NAME_KEY, assigned, pool, 1)


def test_decoys_for_name_empty_key_rejected() -> None:
    """An empty name key is rejected."""
    with pytest.raises(DecoyError, match="empty"):
        decoys_for_name(b"", ASSIGNED, POOL, 1)


def _question_counts(assigned: list[str], decoys: list[str], rng: random.Random) -> Counter[str]:
    """Count how often each question is asked over many sessions with as many decoys as real ones.

    Args:
        assigned: Assigned (or stand-in) question ids of the name.
        decoys: Decoy set of the name.
        rng: Seeded source of randomness for the step-up count and the selection.

    Returns:
        Number of sessions in which each question id was asked.
    """
    counts: Counter[str] = Counter()
    for _ in range(SESSIONS):
        # The step-up policy asks 1 to 3 real questions depending on the voice score.
        n_real = rng.randint(1, 3)
        counts.update(select_questions(assigned, decoys, n_real, n_real, rng))
    return counts


def test_assigned_and_decoy_questions_are_asked_equally_often() -> None:
    """Over many sessions every assigned and every decoy question comes up about as often."""
    rng = random.Random(SEED)
    decoys = decoys_for_name(NAME_KEY, ASSIGNED, POOL, len(ASSIGNED))

    counts = _question_counts(ASSIGNED, decoys, rng)

    # Each session asks on average 2 real questions out of 6, and as many decoys out of 6.
    expected = SESSIONS * 2 / len(ASSIGNED)
    assert set(counts) == set(ASSIGNED) | set(decoys)
    for question_id in ASSIGNED + decoys:
        assert abs(counts[question_id] - expected) <= FREQUENCY_TOLERANCE * expected


def test_unknown_name_follows_the_enrolled_path() -> None:
    """An unknown name gets its stand-in set as assigned set and its decoys on top of it."""
    stand_in = questions_for_unknown(NAME_KEY, POOL, len(ASSIGNED))
    decoys = decoys_for_name(NAME_KEY, stand_in, POOL, len(stand_in))

    selected = select_questions(stand_in, decoys, 2, 2, random.Random(SEED))

    assert set(stand_in).isdisjoint(decoys)
    assert len(selected) == 4
    assert len(set(selected) & set(stand_in)) == 2
    assert len(set(selected) & set(decoys)) == 2


def test_unknown_name_questions_are_asked_equally_often() -> None:
    """An unknown name shows the same even spread over its stand-in and decoy questions."""
    rng = random.Random(SEED)
    stand_in = questions_for_unknown(NAME_KEY, POOL, len(ASSIGNED))
    decoys = decoys_for_name(NAME_KEY, stand_in, POOL, len(stand_in))

    counts = _question_counts(stand_in, decoys, rng)

    expected = SESSIONS * 2 / len(stand_in)
    assert set(counts) == set(stand_in) | set(decoys)
    for question_id in stand_in + decoys:
        assert abs(counts[question_id] - expected) <= FREQUENCY_TOLERANCE * expected


def test_unknown_name_gets_distinct_pool_questions() -> None:
    """An unknown name gets the requested number of distinct pool questions."""
    questions = questions_for_unknown(NAME_KEY, POOL, 10)

    assert len(questions) == 10
    assert len(set(questions)) == 10
    assert set(questions) <= set(POOL)


def test_unknown_name_always_gets_the_same_questions() -> None:
    """The same name key always gives the same questions in the same order."""
    assert questions_for_unknown(NAME_KEY, POOL, 5) == questions_for_unknown(NAME_KEY, POOL, 5)


def test_unknown_name_ignores_the_pool_order() -> None:
    """Listing the pool in another order does not change the questions of a name."""
    shuffled = list(POOL)
    random.Random(SEED).shuffle(shuffled)

    assert questions_for_unknown(NAME_KEY, shuffled, 5) == questions_for_unknown(NAME_KEY, POOL, 5)


def test_unknown_names_get_different_questions() -> None:
    """Different name keys get different questions."""
    keys = [bytes([number]) * 32 for number in range(20)]

    sets = {frozenset(questions_for_unknown(key, POOL, 5)) for key in keys}

    assert len(sets) > 1
    assert questions_for_unknown(NAME_KEY, POOL, 5) != questions_for_unknown(
        OTHER_NAME_KEY, POOL, 5
    )


def test_unknown_name_smaller_request_is_a_prefix() -> None:
    """Asking for fewer questions keeps the first ones of the larger request."""
    assert questions_for_unknown(NAME_KEY, POOL, 3) == questions_for_unknown(NAME_KEY, POOL, 8)[:3]


def test_unknown_name_whole_pool() -> None:
    """Deriving as many questions as the pool holds returns every id once."""
    assert sorted(questions_for_unknown(NAME_KEY, POOL, len(POOL))) == POOL


@pytest.mark.parametrize("n", [0, -1, len(POOL) + 1])
def test_unknown_name_count_out_of_range_rejected(n: int) -> None:
    """A count below 1 or above the pool size is rejected."""
    with pytest.raises(DecoyError, match="cannot derive"):
        questions_for_unknown(NAME_KEY, POOL, n)


def test_unknown_name_empty_key_rejected() -> None:
    """An empty name key is rejected."""
    with pytest.raises(DecoyError, match="empty"):
        questions_for_unknown(b"", POOL, 3)


def test_unknown_name_repeated_pool_id_rejected() -> None:
    """A pool that repeats an id is rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        questions_for_unknown(NAME_KEY, ["q01", "q01", "q02"], 1)
