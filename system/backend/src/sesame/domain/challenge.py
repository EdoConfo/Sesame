"""One-time random digit challenges, issued and checked against a server-side time limit.

At the end of a verification the user repeats a sequence of random digits shown on the spot. An
older recording of the victim cannot contain them, so the challenge defends against replay. A
challenge is valid once and only within a time limit measured on the server: the caller passes
the current time to every function, so no clock is read here and tests stay deterministic.

The digits are a one-time secret: they are never logged and are left out of `repr`.
"""

import logging
import secrets
import string
from dataclasses import dataclass, field
from datetime import datetime
from typing import Final

_DIGITS: Final = string.digits

logger = logging.getLogger(__name__)


class ChallengeError(ValueError):
    """Raised when a challenge cannot be issued or checked with the given arguments."""


def _require_aware(moment: datetime, name: str) -> None:
    """Check that a time carries a time zone.

    Naive and aware times cannot be compared, and a naive time is ambiguous across a change of
    daylight saving time, which could stretch or shorten the time limit.

    Args:
        moment: Time to check.
        name: Name of the argument, used in the error message.

    Raises:
        ChallengeError: If the time has no time zone.
    """
    if moment.tzinfo is None or moment.utcoffset() is None:
        raise ChallengeError(f"{name} must carry a time zone")


@dataclass(frozen=True)
class Challenge:
    """A digit sequence the user must repeat once, within the time limit.

    Attributes:
        id: Random identifier of the challenge, used to mark it as used.
        digits: Digits to repeat, as a string of `0`-`9` characters; hidden from `repr`.
        issued_at: Time the challenge was issued, measured on the server, with a time zone.
    """

    id: str
    digits: str = field(repr=False)
    issued_at: datetime

    def __post_init__(self) -> None:
        """Check the identifier, the digits and the issue time.

        Raises:
            ChallengeError: If the id is blank, the digits are empty or not all `0`-`9`, or the
                issue time has no time zone.
        """
        if not self.id.strip():
            raise ChallengeError("a challenge needs an id")
        if not self.digits or any(character not in _DIGITS for character in self.digits):
            raise ChallengeError("a challenge needs one or more digits, 0 to 9 only")
        _require_aware(self.issued_at, "issued_at")


def issue(length: int, now: datetime) -> Challenge:
    """Generate a new challenge of random digits.

    Each digit is drawn with `secrets.choice`: the sequence must be unpredictable to an attacker,
    which the `random` module does not guarantee.

    Args:
        length: Number of digits, at least 1 (the configured `challenge.digits`).
        now: Current server time, with a time zone; becomes the issue time.

    Returns:
        A new challenge with a random id.

    Raises:
        ChallengeError: If `length` is below 1 or `now` has no time zone.
    """
    if length < 1:
        raise ChallengeError(f"a challenge needs at least 1 digit, got {length}")
    _require_aware(now, "now")
    digits = "".join(secrets.choice(_DIGITS) for _ in range(length))
    # The default length of `secrets.token_hex` is long enough that two ids never collide.
    challenge = Challenge(id=secrets.token_hex(), digits=digits, issued_at=now)
    logger.debug("Issued challenge %s", challenge.id)
    return challenge


def check(
    challenge: Challenge, spoken_digits: str, now: datetime, timeout_s: float, used: set[str]
) -> bool:
    """Check the repeated digits and use up the challenge.

    The challenge is marked as used whatever the result: a wrong or late attempt must not leave
    it open for another try, or an attacker could keep guessing the same digits.

    Args:
        challenge: Challenge being answered.
        spoken_digits: Digits recognized in the user's clip, already normalized to a string of
            `0`-`9` characters.
        now: Current server time, with a time zone.
        timeout_s: Time allowed to repeat the digits, in seconds, greater than 0 (the configured
            challenge time limit).
        used: Ids of the challenges already answered; the id of `challenge` is added to it.

    Returns:
        True only if the challenge was not used before, `now` is within `timeout_s` seconds of
        the issue time, and the digits are exactly the same.

    Raises:
        ChallengeError: If `timeout_s` is not greater than 0 or `now` has no time zone.
    """
    if timeout_s <= 0:
        raise ChallengeError(f"the time limit must be greater than 0 seconds, got {timeout_s}")
    _require_aware(now, "now")
    if challenge.id in used:
        logger.info("Challenge %s rejected: already used", challenge.id)
        return False
    used.add(challenge.id)
    elapsed_s = (now - challenge.issued_at).total_seconds()
    # A negative elapsed time means the clock went back: treat it as invalid rather than trust it.
    if not 0 <= elapsed_s <= timeout_s:
        logger.info("Challenge %s rejected: outside the time limit", challenge.id)
        return False
    # Constant-time comparison, so the response time does not reveal how many digits match.
    if not secrets.compare_digest(spoken_digits.encode(), challenge.digits.encode()):
        logger.info("Challenge %s rejected: digits differ", challenge.id)
        return False
    logger.info("Challenge %s passed", challenge.id)
    return True
