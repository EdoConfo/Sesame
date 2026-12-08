"""Tests for mixing real questions with decoys and for the questions of unknown names."""

import random

import pytest

from sesame.domain.decoys import DecoyError, questions_for_unknown, select_questions

SEED = 1234
POOL = [f"q{number:02d}" for number in range(1, 21)]
ASSIGNED = ["q02", "q05", "q07", "q11", "q13", "q17"]
NAME_KEY = bytes(range(32))
OTHER_NAME_KEY = bytes(range(1, 33))


def test_select_returns_the_requested_counts() -> None:
    """The selection holds the requested number of real questions and decoys, all distinct."""
    selected = select_questions(ASSIGNED, POOL, 2, 3, random.Random(SEED))

    assert len(selected) == 5
    assert len(set(selected)) == 5
    assert len(set(selected) & set(ASSIGNED)) == 2


def test_decoys_never_come_from_the_assigned_questions() -> None:
    """Every question outside the real ones is a pool question not assigned to the user."""
    rng = random.Random(SEED)

    for _ in range(50):
        selected = select_questions(ASSIGNED, POOL, 3, 3, rng)
        decoys = [question_id for question_id in selected if question_id not in ASSIGNED]
        assert len(decoys) == 3
        assert set(decoys) <= set(POOL) - set(ASSIGNED)


def test_select_is_reproducible_with_the_same_seed() -> None:
    """The same seed gives the same selection in the same order."""
    first = select_questions(ASSIGNED, POOL, 2, 3, random.Random(SEED))
    second = select_questions(ASSIGNED, POOL, 2, 3, random.Random(SEED))

    assert first == second


def test_real_questions_do_not_always_come_first() -> None:
    """Shuffling puts real questions in different positions across sessions."""
    rng = random.Random(SEED)

    first_is_real = {select_questions(ASSIGNED, POOL, 1, 2, rng)[0] in ASSIGNED for _ in range(50)}

    assert first_is_real == {True, False}


def test_real_questions_vary_between_sessions() -> None:
    """A user is not always asked the same assigned questions."""
    rng = random.Random(SEED)

    real_sets = {
        frozenset(set(select_questions(ASSIGNED, POOL, 2, 1, rng)) & set(ASSIGNED))
        for _ in range(30)
    }

    assert len(real_sets) > 1


def test_select_without_decoys() -> None:
    """With no decoys requested only assigned questions are returned."""
    selected = select_questions(ASSIGNED, POOL, 3, 0, random.Random(SEED))

    assert len(selected) == 3
    assert set(selected) <= set(ASSIGNED)


def test_select_uses_every_question_available() -> None:
    """Asking every assigned question and every other pool question returns the whole pool."""
    pool = ["q01", "q02", "q03", "q04"]

    selected = select_questions(["q01", "q03"], pool, 2, 2, random.Random(SEED))

    assert sorted(selected) == pool


def test_select_does_not_change_the_inputs() -> None:
    """The caller's lists are left untouched."""
    assigned = list(ASSIGNED)
    pool = list(POOL)

    select_questions(assigned, pool, 2, 3, random.Random(SEED))

    assert assigned == ASSIGNED
    assert pool == POOL


@pytest.mark.parametrize("n_real", [0, -1, len(ASSIGNED) + 1])
def test_select_real_count_out_of_range_rejected(n_real: int) -> None:
    """A real count below 1 or above the number assigned is rejected."""
    with pytest.raises(DecoyError, match="real questions"):
        select_questions(ASSIGNED, POOL, n_real, 1, random.Random(SEED))


@pytest.mark.parametrize("n_decoys", [-1, len(POOL) - len(ASSIGNED) + 1])
def test_select_decoy_count_out_of_range_rejected(n_decoys: int) -> None:
    """A negative decoy count or one above the unassigned questions is rejected."""
    with pytest.raises(DecoyError, match="decoys"):
        select_questions(ASSIGNED, POOL, 1, n_decoys, random.Random(SEED))


def test_select_not_enough_decoys_when_everything_is_assigned() -> None:
    """A user assigned the whole pool leaves no question to use as a decoy."""
    with pytest.raises(DecoyError, match="decoys"):
        select_questions(POOL, POOL, 1, 1, random.Random(SEED))


@pytest.mark.parametrize(
    ("assigned", "pool"),
    [(["q01", "q01"], POOL), (ASSIGNED, ["q01", "q01", "q02"])],
)
def test_select_repeated_id_rejected(assigned: list[str], pool: list[str]) -> None:
    """Assigned questions or a pool that repeat an id are rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        select_questions(assigned, pool, 1, 0, random.Random(SEED))


def test_decoy_error_is_a_value_error() -> None:
    """Callers can catch the error as a `ValueError`."""
    with pytest.raises(ValueError):
        select_questions(ASSIGNED, POOL, 0, 0, random.Random(SEED))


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


def test_unknown_name_follows_the_enrolled_path() -> None:
    """The stand-in set of an unknown name can be used as the assigned set of a selection."""
    stand_in = questions_for_unknown(NAME_KEY, POOL, len(ASSIGNED))

    selected = select_questions(stand_in, POOL, 2, 3, random.Random(SEED))

    assert len(set(selected) & set(stand_in)) == 2
    assert len(selected) == 5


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
