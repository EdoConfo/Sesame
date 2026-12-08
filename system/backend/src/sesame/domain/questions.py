"""Pool of personal questions and their random assignment at enrollment.

The pool is read from one YAML file per language (`config/questions/en.yaml` and `it.yaml`).
Parsing YAML needs a third-party library, so this module receives the data already parsed and
only checks it and turns it into `Question` models. At enrollment each user is given a few random
questions of the pool; choosing which of them carries the duress answer is left to the user.
"""

import random
from collections.abc import Sequence
from typing import Final

from sesame.domain.models import Language, ModelError, Question

_ID_KEY: Final = "id"
_TEXT_KEY: Final = "text"


class QuestionPoolError(ValueError):
    """Raised when the question pool is malformed or cannot serve an assignment."""


def _texts_by_id(entries: list[dict[str, str]], language: Language) -> dict[str, str]:
    """Map each question id of one language file to its text.

    Args:
        entries: Parsed entries of the file, each with an `id` and a `text`.
        language: Language of the file, used in error messages.

    Returns:
        The text of every question, keyed by id, in file order.

    Raises:
        QuestionPoolError: If an entry lacks a key or an id appears twice.
    """
    texts: dict[str, str] = {}
    for position, entry in enumerate(entries):
        if _ID_KEY not in entry or _TEXT_KEY not in entry:
            raise QuestionPoolError(
                f"entry {position} of the {language} pool needs both {_ID_KEY!r} and {_TEXT_KEY!r}"
            )
        question_id = entry[_ID_KEY]
        if question_id in texts:
            raise QuestionPoolError(f"question id {question_id!r} repeated in the {language} pool")
        texts[question_id] = entry[_TEXT_KEY]
    return texts


def pool_from_dicts(en: list[dict[str, str]], it: list[dict[str, str]]) -> list[Question]:
    """Build the question pool from the parsed English and Italian files.

    Both files must hold the same ids: profiles store question ids, and a user must be asked the
    same question whichever language is chosen.

    Args:
        en: Entries of the English file, each with an `id` and a `text`.
        it: Entries of the Italian file, each with an `id` and a `text`.

    Returns:
        One `Question` per id, in the order of the English file.

    Raises:
        QuestionPoolError: If the pool is empty, an entry is malformed, an id is repeated, the
            two files hold different ids, or a text or id is blank.
    """
    en_texts = _texts_by_id(en, "en")
    it_texts = _texts_by_id(it, "it")
    if not en_texts:
        raise QuestionPoolError("the question pool is empty")
    only_en = sorted(en_texts.keys() - it_texts.keys())
    only_it = sorted(it_texts.keys() - en_texts.keys())
    if only_en or only_it:
        raise QuestionPoolError(
            f"question ids differ between languages: only in en {only_en}, only in it {only_it}"
        )
    try:
        return [
            Question(id=question_id, text_en=text, text_it=it_texts[question_id])
            for question_id, text in en_texts.items()
        ]
    except ModelError as error:
        raise QuestionPoolError(str(error)) from error


def assign(pool_ids: Sequence[str], n: int, rng: random.Random) -> list[str]:
    """Pick the questions given to a user at enrollment.

    The choice is uniform and without repetition, so every question of the pool is equally likely
    and no user gets the same question twice.

    Args:
        pool_ids: Ids of the questions in the pool, without repetitions.
        n: Number of questions to assign, between 1 and the size of the pool.
        rng: Source of randomness; pass `random.SystemRandom()` in the running system and a
            seeded `random.Random` in tests.

    Returns:
        `n` distinct question ids, in the order they were drawn.

    Raises:
        QuestionPoolError: If the pool repeats an id or `n` is out of range.
    """
    if len(set(pool_ids)) != len(pool_ids):
        raise QuestionPoolError("the question pool repeats an id")
    if not 1 <= n <= len(pool_ids):
        raise QuestionPoolError(
            f"cannot assign {n} questions from a pool of {len(pool_ids)}: need 1 to the pool size"
        )
    return rng.sample(list(pool_ids), n)
