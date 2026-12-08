"""Tests for building the question pool and assigning questions at enrollment."""

import random
from pathlib import Path

import pytest
import yaml

from sesame.config import load_settings
from sesame.domain.questions import QuestionPoolError, assign, pool_from_dicts

QUESTIONS_DIR = Path(__file__).resolve().parents[2] / "config" / "questions"
SEED = 1234


def _load_pool_file(language: str) -> list[dict[str, str]]:
    """Read one real question file and check it has the expected shape.

    Args:
        language: Language code naming the file, `en` or `it`.

    Returns:
        The entries of the file, each with string values.
    """
    data: object = yaml.safe_load((QUESTIONS_DIR / f"{language}.yaml").read_text(encoding="utf-8"))
    assert isinstance(data, list)
    entries: list[dict[str, str]] = []
    for item in data:  # pyright: ignore[reportUnknownVariableType]
        assert isinstance(item, dict)
        entry = {str(key): str(value) for key, value in item.items()}  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        entries.append(entry)
    return entries


def _entries(*ids: str, prefix: str = "text") -> list[dict[str, str]]:
    """Build pool entries with the given ids and placeholder texts.

    Args:
        ids: Question ids, in order.
        prefix: Start of each placeholder text.

    Returns:
        One entry per id.
    """
    return [{"id": question_id, "text": f"{prefix} {question_id}"} for question_id in ids]


def test_real_files_share_the_same_ids() -> None:
    """The real English and Italian files build a pool with the same ids."""
    en = _load_pool_file("en")
    it = _load_pool_file("it")

    pool = pool_from_dicts(en, it)

    assert [question.id for question in pool] == [entry["id"] for entry in en]
    assert {question.id for question in pool} == {entry["id"] for entry in it}


def test_real_pool_size_matches_the_configuration() -> None:
    """The real pool holds as many questions as the configuration declares."""
    pool = pool_from_dicts(_load_pool_file("en"), _load_pool_file("it"))

    assert len(pool) == load_settings().questions.pool_size


def test_real_files_fill_both_texts() -> None:
    """Every question of the real pool gets its English and Italian text."""
    en = _load_pool_file("en")
    it = _load_pool_file("it")
    it_texts = {entry["id"]: entry["text"] for entry in it}

    pool = pool_from_dicts(en, it)

    for question, entry in zip(pool, en, strict=True):
        assert question.text_en == entry["text"]
        assert question.text_it == it_texts[question.id]


def test_pool_follows_english_order_whatever_the_italian_order() -> None:
    """The pool keeps the English order and matches Italian texts by id."""
    pool = pool_from_dicts(_entries("q01", "q02", "q03"), _entries("q03", "q01", "q02"))

    assert [question.id for question in pool] == ["q01", "q02", "q03"]
    assert pool[0].text_it == "text q01"


@pytest.mark.parametrize(
    ("en_ids", "it_ids"),
    [
        (("q01", "q02"), ("q01",)),
        (("q01",), ("q01", "q02")),
        (("q01", "q02"), ("q01", "q03")),
    ],
)
def test_different_ids_rejected(en_ids: tuple[str, ...], it_ids: tuple[str, ...]) -> None:
    """Files holding different ids are rejected."""
    with pytest.raises(QuestionPoolError, match="differ"):
        pool_from_dicts(_entries(*en_ids), _entries(*it_ids))


def test_repeated_id_rejected() -> None:
    """An id repeated in one file is rejected."""
    with pytest.raises(QuestionPoolError, match="repeated"):
        pool_from_dicts(_entries("q01", "q01"), _entries("q01"))


@pytest.mark.parametrize("missing", ["id", "text"])
def test_entry_without_key_rejected(missing: str) -> None:
    """An entry without an id or a text is rejected."""
    broken = _entries("q01")
    del broken[0][missing]

    with pytest.raises(QuestionPoolError, match="needs both"):
        pool_from_dicts(_entries("q01"), broken)


def test_blank_text_rejected() -> None:
    """A blank text is rejected with the pool error, not the model error alone."""
    with pytest.raises(QuestionPoolError):
        pool_from_dicts(_entries("q01"), [{"id": "q01", "text": "  "}])


@pytest.mark.parametrize("blank_id", ["", "  "])
def test_blank_id_rejected(blank_id: str) -> None:
    """A blank id is rejected with the pool error, not the model error alone."""
    entries = [{"id": blank_id, "text": "text"}]

    with pytest.raises(QuestionPoolError):
        pool_from_dicts(entries, entries)


def test_empty_pool_rejected() -> None:
    """An empty pool is rejected."""
    with pytest.raises(QuestionPoolError, match="empty"):
        pool_from_dicts([], [])


def test_assign_returns_distinct_ids_from_the_pool() -> None:
    """Assigned ids are distinct and all come from the pool."""
    pool_ids = [f"q{number:02d}" for number in range(1, 21)]

    assigned = assign(pool_ids, 10, random.Random(SEED))

    assert len(assigned) == 10
    assert len(set(assigned)) == 10
    assert set(assigned) <= set(pool_ids)


def test_assign_is_reproducible_with_the_same_seed() -> None:
    """The same seed gives the same assignment."""
    pool_ids = [f"q{number:02d}" for number in range(1, 21)]

    first = assign(pool_ids, 5, random.Random(SEED))
    second = assign(pool_ids, 5, random.Random(SEED))

    assert first == second


def test_assign_varies_between_users() -> None:
    """Successive draws do not always give the same questions."""
    pool_ids = [f"q{number:02d}" for number in range(1, 21)]
    rng = random.Random(SEED)

    draws = {tuple(assign(pool_ids, 5, rng)) for _ in range(20)}

    assert len(draws) > 1


def test_assign_whole_pool() -> None:
    """Assigning the whole pool returns every id once."""
    pool_ids = ["q01", "q02", "q03"]

    assigned = assign(pool_ids, 3, random.Random(SEED))

    assert sorted(assigned) == pool_ids


def test_assign_works_with_the_real_pool() -> None:
    """Assignment works on the real pool with the system random source."""
    pool = pool_from_dicts(_load_pool_file("en"), _load_pool_file("it"))
    pool_ids = [question.id for question in pool]

    assigned = assign(pool_ids, len(pool_ids) // 2, random.SystemRandom())

    assert len(set(assigned)) == len(pool_ids) // 2


@pytest.mark.parametrize("n", [0, -1, 4])
def test_assign_out_of_range_rejected(n: int) -> None:
    """A count below 1 or above the pool size is rejected."""
    with pytest.raises(QuestionPoolError, match="cannot assign"):
        assign(["q01", "q02", "q03"], n, random.Random(SEED))


def test_assign_repeated_pool_id_rejected() -> None:
    """A pool that repeats an id is rejected."""
    with pytest.raises(QuestionPoolError, match="repeats"):
        assign(["q01", "q01", "q02"], 1, random.Random(SEED))


def test_assign_does_not_change_the_pool() -> None:
    """Assignment leaves the caller's list untouched."""
    pool_ids = ["q01", "q02", "q03"]

    assign(pool_ids, 2, random.Random(SEED))

    assert pool_ids == ["q01", "q02", "q03"]
