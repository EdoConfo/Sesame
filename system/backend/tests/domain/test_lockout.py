"""Tests for the lockout policy on repeated failed verifications."""

from datetime import UTC, datetime, timedelta, timezone

import pytest

from sesame.domain.lockout import LockoutError, is_locked, next_lock_state
from sesame.domain.models import Outcome

NOW = datetime(2026, 12, 8, 10, 30, tzinfo=UTC)
MAX_FAILURES = 3
DURATION_MIN = 5


def test_reject_adds_one_failure() -> None:
    """A rejection below the limit adds one failure and does not lock."""
    assert next_lock_state(0, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN) == (1, None)
    assert next_lock_state(1, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN) == (2, None)


@pytest.mark.parametrize("outcome", [Outcome.ACCEPT, Outcome.ALARM])
@pytest.mark.parametrize("failures", [0, MAX_FAILURES - 1])
def test_accept_and_alarm_clear_the_count(outcome: Outcome, failures: int) -> None:
    """An acceptance or a silent alarm resets the count and never locks."""
    assert next_lock_state(failures, outcome, NOW, MAX_FAILURES, DURATION_MIN) == (0, None)


def test_reaching_the_limit_locks_for_the_duration() -> None:
    """The rejection that reaches the limit locks the name for the configured minutes."""
    failures, locked_until = next_lock_state(
        MAX_FAILURES - 1, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN
    )

    assert locked_until == NOW + timedelta(minutes=DURATION_MIN)
    assert failures == 0


def test_lock_follows_exactly_max_failures_rejections() -> None:
    """Consecutive rejections lock after the limit, then a new lock needs the full limit again."""
    failures = 0
    locks: list[int] = []
    for attempt in range(1, 2 * MAX_FAILURES + 1):
        failures, locked_until = next_lock_state(
            failures, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN
        )
        if locked_until is not None:
            locks.append(attempt)

    assert locks == [MAX_FAILURES, 2 * MAX_FAILURES]


def test_single_failure_limit_locks_at_once() -> None:
    """With a limit of one, the first rejection locks."""
    _, locked_until = next_lock_state(0, Outcome.REJECT, NOW, 1, DURATION_MIN)

    assert locked_until == NOW + timedelta(minutes=DURATION_MIN)


def test_negative_count_is_rejected() -> None:
    """A negative failure count is not a valid state."""
    with pytest.raises(LockoutError, match="failures"):
        next_lock_state(-1, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN)


@pytest.mark.parametrize("failures", [MAX_FAILURES, MAX_FAILURES + 2])
def test_count_above_a_lowered_limit_locks_on_next_rejection(failures: int) -> None:
    """A count left above a limit lowered in the configuration locks on the next rejection."""
    assert next_lock_state(failures, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN) == (
        0,
        NOW + timedelta(minutes=DURATION_MIN),
    )


@pytest.mark.parametrize("max_failures", [0, -1])
def test_limit_below_one_is_rejected(max_failures: int) -> None:
    """A limit below one failure is rejected."""
    with pytest.raises(LockoutError, match="max_failures"):
        next_lock_state(0, Outcome.REJECT, NOW, max_failures, DURATION_MIN)


@pytest.mark.parametrize(
    "duration_min", [0, 0.0, -0.5, -5, float("nan"), float("inf"), float("-inf")]
)
def test_duration_not_above_zero_is_rejected(duration_min: float) -> None:
    """A lock of zero, negative or non-finite length is rejected."""
    with pytest.raises(LockoutError, match="duration_min"):
        next_lock_state(0, Outcome.REJECT, NOW, MAX_FAILURES, duration_min)


def test_fractional_duration_locks_for_that_time() -> None:
    """A duration given as a fraction of a minute, as the configuration allows, is honoured."""
    _, locked_until = next_lock_state(0, Outcome.REJECT, NOW, 1, 0.5)

    assert locked_until == NOW + timedelta(seconds=30)


@pytest.mark.parametrize("outcome", list(Outcome))
def test_naive_now_is_rejected_by_next_lock_state(outcome: Outcome) -> None:
    """A time without a time zone is rejected, whatever the outcome."""
    with pytest.raises(LockoutError, match="now"):
        next_lock_state(0, outcome, NOW.replace(tzinfo=None), MAX_FAILURES, DURATION_MIN)


def test_naive_now_is_rejected_by_is_locked() -> None:
    """A current time without a time zone is rejected, even with no lock."""
    with pytest.raises(LockoutError, match="now"):
        is_locked(None, NOW.replace(tzinfo=None))


def test_naive_lock_end_is_rejected() -> None:
    """A stored lock end without a time zone is rejected instead of failing the comparison."""
    with pytest.raises(LockoutError, match="locked_until"):
        is_locked(NOW.replace(tzinfo=None), NOW)


def test_lock_end_in_another_time_zone_is_compared_correctly() -> None:
    """Aware times in different time zones are compared as the same instant."""
    rome = timezone(timedelta(hours=1))

    assert is_locked(NOW.astimezone(rome) + timedelta(seconds=1), NOW)
    assert not is_locked(NOW.astimezone(rome), NOW)


def test_lockout_error_is_a_value_error() -> None:
    """Callers can catch lockout errors as plain value errors."""
    assert issubclass(LockoutError, ValueError)


def test_no_lock_means_not_locked() -> None:
    """A name that was never locked is not locked."""
    assert not is_locked(None, NOW)


def test_locked_before_the_end() -> None:
    """A name is locked until the end of the lock."""
    assert is_locked(NOW + timedelta(seconds=1), NOW)


def test_unlocked_at_and_after_the_end() -> None:
    """A name is free from the end of the lock on."""
    assert not is_locked(NOW, NOW)
    assert not is_locked(NOW - timedelta(minutes=1), NOW)


def test_lock_expires_after_the_duration() -> None:
    """A lock set now holds during the duration and expires when it has passed."""
    _, locked_until = next_lock_state(
        MAX_FAILURES - 1, Outcome.REJECT, NOW, MAX_FAILURES, DURATION_MIN
    )

    assert is_locked(locked_until, NOW + timedelta(minutes=DURATION_MIN, seconds=-1))
    assert not is_locked(locked_until, NOW + timedelta(minutes=DURATION_MIN))
