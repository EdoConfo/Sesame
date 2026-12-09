"""Fake spoof detector for tests: returns the probability set for a clip, found by its hash.

FOR TESTS ONLY. Nothing is analysed: a test marks the clips it wants treated as replays or
synthetic voices with the bona fide probability they should get, and every other clip gets a
default probability. It exists so that services and API tests run offline, with no model and
no randomness; real voices always go through the real adapters.
"""

import hashlib

from sesame.domain.models import AudioClip, SpoofScore
from sesame.ports.antispoof import SpoofDetectorError

FAKE_DETECTOR_NAME = "fake-lookup"
# Unmarked clips are live voices, so tests that do not care about spoofing are never stopped
# by it.
DEFAULT_BONAFIDE_PROB = 1.0
# A replayed or synthetic clip marked without a probability is certainly not live.
SPOOFED_BONAFIDE_PROB = 0.0

# Eight bytes hold any sample rate, so the rate and the samples never run into each other.
_RATE_BYTES = 8


def clip_hash(clip: AudioClip) -> str:
    """Compute the key under which the probability of a marked clip is stored.

    Args:
        clip: Mono clip, at any sample rate.

    Returns:
        The SHA-256 hex digest of the sample rate and the samples, so the same samples at
        another rate are another clip.
    """
    digest = hashlib.sha256()
    digest.update(clip.sample_rate_hz.to_bytes(_RATE_BYTES, "little"))
    digest.update(clip.samples)
    return digest.hexdigest()


class FakeSpoofDetector:
    """Scores marked clips with the probability set for them and every other clip by default.

    Attributes:
        name: Name of the fake detector, used in logs and evaluation results.
    """

    def __init__(self, default_bonafide_prob: float = DEFAULT_BONAFIDE_PROB) -> None:
        """Build a detector with no marked clips.

        Args:
            default_bonafide_prob: Probability returned for clips never marked, in [0, 1].

        Raises:
            ModelError: If `default_bonafide_prob` is not in [0, 1].
        """
        self.name: str = FAKE_DETECTOR_NAME
        self._default: SpoofScore = SpoofScore(bonafide_prob=default_bonafide_prob)
        self._marked: dict[str, SpoofScore] = {}

    def mark(self, clip: AudioClip, bonafide_prob: float = SPOOFED_BONAFIDE_PROB) -> None:
        """Set the probability returned for a clip, replacing any probability set before.

        Args:
            clip: Clip whose samples and rate identify it.
            bonafide_prob: Probability that the clip is a live voice, in [0, 1]; by default
                0, as for a replay or a synthetic voice.

        Raises:
            ModelError: If `bonafide_prob` is not in [0, 1].
        """
        # Built here rather than when scoring, so a wrong probability fails in the test that
        # sets it.
        self._marked[clip_hash(clip)] = SpoofScore(bonafide_prob=bonafide_prob)

    def score(self, clip: AudioClip) -> SpoofScore:
        """Return the probability set for a clip.

        Args:
            clip: Mono clip, at any sample rate.

        Returns:
            The probability the clip was marked with, or the default one if it never was.

        Raises:
            SpoofDetectorError: If the clip has no samples.
        """
        if not clip.samples:
            raise SpoofDetectorError("Cannot score an empty clip.")
        return self._marked.get(clip_hash(clip), self._default)
