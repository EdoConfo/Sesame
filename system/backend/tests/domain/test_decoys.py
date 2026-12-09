"""Tests for pairing real questions with decoys, for decoy sets and for unknown names."""

import itertools
import random
from collections import Counter

import pytest

from sesame.domain.decoys import (
    DecoyError,
    decoys_for_name,
    pair_questions,
    questions_for_unknown,
    select_questions,
)

SEED = 1234
POOL = [f"q{number:02d}" for number in range(1, 21)]
ASSIGNED = ["q02", "q05", "q07", "q11", "q13", "q17"]
DECOYS = ["q01", "q04", "q09", "q12", "q15", "q20"]
NAME_KEY = bytes(range(32))
OTHER_NAME_KEY = bytes(range(1, 33))
SESSIONS = 20000
# Largest relative gap allowed between a count and the expected one over the sessions.
FREQUENCY_TOLERANCE = 0.1


def _pairs() -> list[tuple[str, str]]:
    """Build the pairs of the test name from the test sets.

    Returns:
        The `(assigned, decoy)` pairs of `NAME_KEY`.
    """
    return pair_questions(NAME_KEY, ASSIGNED, DECOYS)


def test_pair_questions_pairs_each_assigned_question_with_one_decoy() -> None:
    """Every assigned question and every decoy appears in exactly one pair, on its own side."""
    pairs = _pairs()

    assert len(pairs) == len(ASSIGNED)
    assert sorted(assigned for assigned, _ in pairs) == sorted(ASSIGNED)
    assert sorted(decoy for _, decoy in pairs) == sorted(DECOYS)


def test_pair_questions_are_always_the_same() -> None:
    """The same name key and sets always give the same pairs in the same order."""
    assert _pairs() == _pairs()


def test_pair_questions_ignore_the_input_order() -> None:
    """Listing the two sets in another order does not change the pairs."""
    assigned = list(ASSIGNED)
    decoys = list(DECOYS)
    rng = random.Random(SEED)
    rng.shuffle(assigned)
    rng.shuffle(decoys)

    assert pair_questions(NAME_KEY, assigned, decoys) == _pairs()


def test_pair_questions_differ_between_names() -> None:
    """Most name keys pair the same sets in their own way."""
    keys = [bytes([number]) * 32 for number in range(20)]

    pairings = {frozenset(pair_questions(key, ASSIGNED, DECOYS)) for key in keys}

    # Six pairs allow 720 pairings, so a working key hash gives almost every key its own one;
    # requiring only more than one would still pass if most names shared the same pairs.
    assert len(pairings) > len(keys) // 2


def test_pair_questions_do_not_change_the_inputs() -> None:
    """The caller's lists are left untouched."""
    assigned = list(ASSIGNED)
    decoys = list(DECOYS)

    pair_questions(NAME_KEY, assigned, decoys)

    assert assigned == ASSIGNED
    assert decoys == DECOYS


def test_pair_questions_empty_key_rejected() -> None:
    """An empty name key is rejected."""
    with pytest.raises(DecoyError, match="empty"):
        pair_questions(b"", ASSIGNED, DECOYS)


def test_pair_questions_sets_of_different_size_rejected() -> None:
    """Sets of different sizes cannot be paired one to one."""
    with pytest.raises(DecoyError, match="differ in size"):
        pair_questions(NAME_KEY, ASSIGNED, DECOYS[:-1])


@pytest.mark.parametrize(
    ("assigned", "decoys"),
    [
        (["q01", "q01"], ["q04", "q09"]),
        (["q02", "q05"], ["q01", "q01"]),
        (["q02", "q05"], ["q01", "q02"]),
    ],
)
def test_pair_questions_repeated_id_rejected(assigned: list[str], decoys: list[str]) -> None:
    """Sets that repeat an id, within or across them, are rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        pair_questions(NAME_KEY, assigned, decoys)


def test_select_returns_both_questions_of_the_requested_pairs() -> None:
    """The selection holds both questions of the requested number of pairs, all distinct."""
    pairs = _pairs()

    selected = select_questions(pairs, 2, random.Random(SEED))

    assert len(selected) == 4
    assert len(set(selected)) == 4
    assert len(set(selected) & set(ASSIGNED)) == 2
    for assigned, decoy in pairs:
        assert (assigned in selected) == (decoy in selected)


def test_select_is_reproducible_with_the_same_seed() -> None:
    """The same seed gives the same selection in the same order."""
    first = select_questions(_pairs(), 2, random.Random(SEED))
    second = select_questions(_pairs(), 2, random.Random(SEED))

    assert first == second


def test_real_questions_do_not_always_come_first() -> None:
    """Shuffling puts real questions in different positions across sessions."""
    rng = random.Random(SEED)
    pairs = _pairs()

    first_is_real = {select_questions(pairs, 1, rng)[0] in ASSIGNED for _ in range(50)}

    assert first_is_real == {True, False}


def test_real_questions_vary_between_sessions() -> None:
    """A user is not always asked the same assigned questions."""
    rng = random.Random(SEED)
    pairs = _pairs()

    real_sets = {frozenset(set(select_questions(pairs, 2, rng)) & set(ASSIGNED)) for _ in range(30)}

    assert len(real_sets) > 1


def test_select_uses_every_pair() -> None:
    """Asking every pair returns both sets."""
    selected = select_questions(_pairs(), len(ASSIGNED), random.Random(SEED))

    assert sorted(selected) == sorted(ASSIGNED + DECOYS)


def test_select_does_not_change_the_inputs() -> None:
    """The caller's list of pairs is left untouched."""
    pairs = _pairs()
    original = list(pairs)

    select_questions(pairs, 2, random.Random(SEED))

    assert pairs == original


@pytest.mark.parametrize("n_pairs", [0, -1, len(ASSIGNED) + 1])
def test_select_pair_count_out_of_range_rejected(n_pairs: int) -> None:
    """A pair count below 1 or above the number of pairs is rejected."""
    with pytest.raises(DecoyError, match="pairs"):
        select_questions(_pairs(), n_pairs, random.Random(SEED))


def test_select_no_pairs_rejected() -> None:
    """With no pairs there is nothing to ask."""
    with pytest.raises(DecoyError, match="pairs"):
        select_questions([], 1, random.Random(SEED))


@pytest.mark.parametrize(
    "pairs",
    [
        [("q01", "q01")],
        [("q01", "q02"), ("q01", "q03")],
        [("q01", "q02"), ("q03", "q01")],
    ],
)
def test_select_repeated_id_rejected(pairs: list[tuple[str, str]]) -> None:
    """Pairs that repeat an id, within or across them, are rejected."""
    with pytest.raises(DecoyError, match="repeat"):
        select_questions(pairs, 1, random.Random(SEED))


def test_decoy_error_is_a_value_error() -> None:
    """Callers can catch the error as a `ValueError`."""
    with pytest.raises(ValueError):
        select_questions(_pairs(), 0, random.Random(SEED))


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


def _session_counts(
    pairs: list[tuple[str, str]], rng: random.Random
) -> tuple[Counter[str], Counter[frozenset[str]]]:
    """Count how often each question, and each two questions together, are asked over many sessions.

    Args:
        pairs: The `(assigned, decoy)` pairs of the name.
        rng: Seeded source of randomness for the step-up count and the selection.

    Returns:
        The number of sessions in which each question id was asked, and the number of sessions
        in which each two question ids were asked together.
    """
    singles: Counter[str] = Counter()
    together: Counter[frozenset[str]] = Counter()
    for _ in range(SESSIONS):
        # The step-up policy asks 1 to 3 real questions depending on the voice score.
        selected = select_questions(pairs, rng.randint(1, 3), rng)
        singles.update(selected)
        together.update(frozenset(two) for two in itertools.combinations(selected, 2))
    return singles, together


def _assert_even_counts(assigned: list[str], pairs: list[tuple[str, str]]) -> None:
    """Check that single and pair counts do not tell the assigned questions from the decoys.

    Args:
        assigned: Assigned (or stand-in) question ids of the name.
        pairs: The `(assigned, decoy)` pairs of the name.
    """
    singles, together = _session_counts(pairs, random.Random(SEED))
    questions = [question_id for pair in pairs for question_id in pair]
    partners = {frozenset(pair) for pair in pairs}
    m = len(pairs)
    # Each session asks on average 2 pairs out of m, and E[n(n-1)] = 8/3 for n uniform in 1..3.
    expected_single = SESSIONS * 2 / m
    expected_together = SESSIONS * (8 / 3) / (m * (m - 1))

    assert set(singles) == set(questions)
    for question_id in questions:
        assert abs(singles[question_id] - expected_single) <= FREQUENCY_TOLERANCE * expected_single
    # Partners always come up together, so their pair count is their single count.
    for assigned_id, decoy_id in pairs:
        assert together[frozenset((assigned_id, decoy_id))] == singles[assigned_id]
        assert singles[assigned_id] == singles[decoy_id]

    same_set = 0
    across_sets = 0
    for two in map(frozenset, itertools.combinations(questions, 2)):
        if two in partners:
            continue
        if len(two & set(assigned)) == 1:
            across_sets += 1
        else:
            same_set += 1
        assert abs(together[two] - expected_together) <= FREQUENCY_TOLERANCE * expected_together
    assert same_set > 0
    assert across_sets > 0


def test_assigned_and_decoy_questions_are_asked_equally_often() -> None:
    """Every question, and every two questions that are not partners, come up about as often."""
    decoys = decoys_for_name(NAME_KEY, ASSIGNED, POOL, len(ASSIGNED))

    _assert_even_counts(ASSIGNED, pair_questions(NAME_KEY, ASSIGNED, decoys))


def test_unknown_name_follows_the_enrolled_path() -> None:
    """An unknown name pairs its stand-in set with its decoys, exactly as an enrolled name."""
    stand_in = questions_for_unknown(NAME_KEY, POOL, len(ASSIGNED))
    decoys = decoys_for_name(NAME_KEY, stand_in, POOL, len(stand_in))
    pairs = pair_questions(NAME_KEY, stand_in, decoys)

    selected = select_questions(pairs, 2, random.Random(SEED))

    assert set(stand_in).isdisjoint(decoys)
    assert sorted(assigned for assigned, _ in pairs) == sorted(stand_in)
    assert sorted(decoy for _, decoy in pairs) == sorted(decoys)
    assert len(selected) == 4
    assert len(set(selected) & set(stand_in)) == 2
    assert len(set(selected) & set(decoys)) == 2


def test_unknown_name_questions_are_asked_equally_often() -> None:
    """An unknown name shows the same even single and pair counts as an enrolled name."""
    stand_in = questions_for_unknown(NAME_KEY, POOL, len(ASSIGNED))
    decoys = decoys_for_name(NAME_KEY, stand_in, POOL, len(stand_in))

    _assert_even_counts(stand_in, pair_questions(NAME_KEY, stand_in, decoys))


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
