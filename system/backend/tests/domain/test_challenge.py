"""Tests for issuing and checking one-time digit challenges."""

import logging
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta, timezone

import pytest

from sesame.domain import challenge as challenge_module
from sesame.domain.challenge import Challenge, ChallengeError, check, issue

ISSUED_AT = datetime(2026, 12, 8, 10, 0, 0, tzinfo=UTC)
TIMEOUT_S = 10.0
LENGTH = 6


def _challenge(digits: str = "472915", challenge_id: str = "c1") -> Challenge:
    """Build a challenge with known digits issued at `ISSUED_AT`.

    Args:
        digits: Digits to repeat.
        challenge_id: Identifier of the challenge.

    Returns:
        The challenge.
    """
    return Challenge(id=challenge_id, digits=digits, issued_at=ISSUED_AT)


def _after(seconds: float) -> datetime:
    """Return the time `seconds` after `ISSUED_AT`.

    Args:
        seconds: Offset from the issue time, in seconds; may be negative.

    Returns:
        The shifted time, in UTC.
    """
    return ISSUED_AT + timedelta(seconds=seconds)


def test_issue_returns_digits_of_the_requested_length() -> None:
    """An issued challenge holds only digits, as many as requested, and the given time."""
    issued = issue(LENGTH, ISSUED_AT)

    assert len(issued.digits) == LENGTH
    assert issued.digits.isdigit()
    assert issued.issued_at == ISSUED_AT
    assert issued.id


def test_issue_draws_each_digit_with_secrets_choice(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every digit comes from `secrets.choice`, so the sequence is unpredictable."""
    calls: list[str] = []

    def fake_choice(seq: Sequence[str]) -> str:
        calls.append("".join(seq))
        return seq[len(calls) % len(seq)]

    monkeypatch.setattr(challenge_module.secrets, "choice", fake_choice)

    issued = issue(LENGTH, ISSUED_AT)

    assert calls == ["0123456789"] * LENGTH
    assert issued.digits == "123456"


def test_issue_gives_every_challenge_a_new_id() -> None:
    """Two challenges issued at the same time never share an id."""
    ids = {issue(LENGTH, ISSUED_AT).id for _ in range(100)}

    assert len(ids) == 100


@pytest.mark.parametrize("length", [0, -1])
def test_issue_rejects_a_length_below_one(length: int) -> None:
    """A challenge needs at least one digit."""
    with pytest.raises(ChallengeError):
        issue(length, ISSUED_AT)


def test_issue_rejects_a_time_without_time_zone() -> None:
    """A naive time is ambiguous and cannot be compared with aware ones."""
    with pytest.raises(ChallengeError):
        issue(LENGTH, datetime(2026, 12, 8, 10, 0, 0))  # noqa: DTZ001


@pytest.mark.parametrize(
    ("challenge_id", "digits"),
    [("", "123"), ("  ", "123"), ("c1", ""), ("c1", "12a"), ("c1", "1 2"), ("c1", "١٢٣")],
)
def test_challenge_rejects_invalid_fields(challenge_id: str, digits: str) -> None:
    """A challenge needs an id and digits made only of `0`-`9`."""
    with pytest.raises(ChallengeError):
        _challenge(digits=digits, challenge_id=challenge_id)


def test_challenge_hides_digits_from_repr() -> None:
    """Printing a challenge in a log never shows the digits."""
    assert "472915" not in repr(_challenge())


def test_check_accepts_the_right_digits_in_time() -> None:
    """The right digits within the time limit pass and use up the challenge."""
    used: set[str] = set()

    assert check(_challenge(), "472915", _after(3), TIMEOUT_S, used)
    assert used == {"c1"}


def test_check_accepts_at_exactly_the_time_limit() -> None:
    """The time limit itself is still valid."""
    assert check(_challenge(), "472915", _after(TIMEOUT_S), TIMEOUT_S, set())


def test_check_accepts_a_time_in_another_time_zone() -> None:
    """The same instant in another time zone is measured correctly."""
    rome = timezone(timedelta(hours=1))
    now = _after(5).astimezone(rome)

    assert check(_challenge(), "472915", now, TIMEOUT_S, set())


def test_check_rejects_a_challenge_already_used() -> None:
    """A challenge passes only once, even with the right digits."""
    used: set[str] = set()
    assert check(_challenge(), "472915", _after(1), TIMEOUT_S, used)

    assert not check(_challenge(), "472915", _after(2), TIMEOUT_S, used)


def test_check_rejects_after_the_time_limit() -> None:
    """Digits repeated after the time limit fail."""
    used: set[str] = set()

    assert not check(_challenge(), "472915", _after(TIMEOUT_S + 0.001), TIMEOUT_S, used)
    assert used == {"c1"}


def test_check_rejects_a_time_before_the_issue() -> None:
    """A clock that went back is not trusted."""
    assert not check(_challenge(), "472915", _after(-1), TIMEOUT_S, set())


@pytest.mark.parametrize("spoken", ["472916", "47291", "4729150", "", "472 915", "274915"])
def test_check_rejects_different_digits(spoken: str) -> None:
    """Any difference in the digits fails."""
    assert not check(_challenge(), spoken, _after(1), TIMEOUT_S, set())


def test_check_uses_up_the_challenge_after_a_wrong_attempt() -> None:
    """A wrong attempt closes the challenge, so the right digits cannot follow."""
    used: set[str] = set()
    assert not check(_challenge(), "000000", _after(1), TIMEOUT_S, used)

    assert not check(_challenge(), "472915", _after(2), TIMEOUT_S, used)


def test_check_leaves_other_challenges_open() -> None:
    """Using one challenge does not affect another one."""
    used: set[str] = set()
    assert check(_challenge(challenge_id="c1"), "472915", _after(1), TIMEOUT_S, used)

    assert check(_challenge(challenge_id="c2"), "472915", _after(1), TIMEOUT_S, used)
    assert used == {"c1", "c2"}


@pytest.mark.parametrize("timeout_s", [0.0, -1.0])
def test_check_rejects_a_time_limit_not_above_zero(timeout_s: float) -> None:
    """A time limit must be positive, and an invalid call does not use up the challenge."""
    used: set[str] = set()

    with pytest.raises(ChallengeError):
        check(_challenge(), "472915", _after(1), timeout_s, used)
    assert used == set()


def test_check_rejects_a_time_without_time_zone() -> None:
    """A naive current time is refused."""
    with pytest.raises(ChallengeError):
        check(_challenge(), "472915", datetime(2026, 12, 8, 10, 0, 1), TIMEOUT_S, set())  # noqa: DTZ001


def test_digits_are_never_logged(
    caplog: pytest.LogCaptureFixture, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Issuing and checking log only ids and outcomes, never the digits."""
    # Fixed id and digits: a random hex id could contain the digits by chance.
    monkeypatch.setattr(challenge_module.secrets, "token_hex", lambda: "issued")
    monkeypatch.setattr(challenge_module.secrets, "choice", lambda seq: seq[9])
    caplog.set_level(logging.DEBUG, logger=challenge_module.__name__)
    used: set[str] = set()

    issued = issue(LENGTH, ISSUED_AT)
    check(issued, issued.digits, _after(1), TIMEOUT_S, used)
    check(issued, issued.digits, _after(2), TIMEOUT_S, used)
    check(_challenge(), "123456", _after(1), TIMEOUT_S, used)

    assert caplog.records
    for record in caplog.records:
        message = record.getMessage()
        assert issued.digits not in message
        assert "472915" not in message
        assert "123456" not in message
