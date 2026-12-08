"""Lock on a claimed name after repeated failed verifications.

Each claimed name keeps a count of consecutive rejections. When the count reaches the limit, the
name is locked for a fixed time, which slows down an attacker trying voices or answers one after
the other. This module only computes the next state: reading and saving it is left to the service.
"""

import math
from datetime import datetime, timedelta

from sesame.domain.models import Outcome


class LockoutError(ValueError):
    """Raised when the lockout state, its parameters or its times are not valid."""


def _require_aware(moment: datetime, name: str) -> None:
    """Check that a time carries a time zone.

    Naive and aware times cannot be compared, and a naive time is ambiguous across a change of
    daylight saving time, which could stretch or shorten the lock.

    Args:
        moment: Time to check.
        name: Name of the argument, used in the error message.

    Raises:
        LockoutError: If the time has no time zone.
    """
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise LockoutError(f"{name} must carry a time zone")


def _check_parameters(failures: int, max_failures: int, duration_min: float) -> None:
    """Reject a failure count or lockout parameters that cannot describe a valid state.

    Args:
        failures: Consecutive failures counted so far.
        max_failures: Failures that lock the name.
        duration_min: Length of the lock, in minutes.

    Raises:
        LockoutError: If `max_failures` is below 1, `duration_min` is not a finite number greater
            than 0, or `failures` is negative.
    """
    if max_failures < 1:
        raise LockoutError(f"max_failures must be at least 1, got {max_failures}")
    # A NaN passes the comparison below and an infinity overflows timedelta, so both are
    # rejected here to keep LockoutError the only error for out-of-range parameters.
    if not math.isfinite(duration_min) or duration_min <= 0:
        raise LockoutError(
            f"duration_min must be a finite number greater than 0 minutes, got {duration_min}"
        )
    if failures < 0:
        raise LockoutError(f"failures must not be negative, got {failures}")


def next_lock_state(
    failures: int,
    outcome: Outcome,
    now: datetime,
    max_failures: int,
    duration_min: float,
) -> tuple[int, datetime | None]:
    """Compute the failure count and lock after a verification ends.

    A rejection adds one failure; an acceptance or a silent alarm proves the attempt came from the
    user and clears the count. When the count reaches `max_failures`, the name is locked for
    `duration_min` minutes and the count restarts from zero, so that every lock follows exactly
    `max_failures` new failures.

    Args:
        failures: Consecutive failures before this verification, at least 0. A count already at
            or above `max_failures` (possible if the limit was lowered in the configuration)
            locks on the next rejection.
        outcome: Final decision of this verification.
        now: Time the verification ended, measured on the server, with a time zone.
        max_failures: Failures that lock the name, at least 1.
        duration_min: Length of the lock, in minutes, finite and greater than 0 (the configured
            value may be a fraction of a minute).

    Returns:
        The new failure count and the end of the lock, or `None` if the name is not locked.

    Raises:
        LockoutError: If the count or the parameters are out of range, or `now` has no time zone.
    """
    _check_parameters(failures, max_failures, duration_min)
    _require_aware(now, "now")
    if outcome is not Outcome.REJECT:
        return 0, None
    failures += 1
    if failures < max_failures:
        return failures, None
    return 0, now + timedelta(minutes=duration_min)


def is_locked(locked_until: datetime | None, now: datetime) -> bool:
    """Tell whether a name is still locked.

    Args:
        locked_until: End of the lock, with a time zone, or `None` if the name was never locked.
        now: Current time, measured on the server, with a time zone.

    Returns:
        True until `locked_until` is reached, False from that moment on or if there is no lock.

    Raises:
        LockoutError: If `now` or `locked_until` has no time zone.
    """
    _require_aware(now, "now")
    if locked_until is None:
        return False
    _require_aware(locked_until, "locked_until")
    return now < locked_until
