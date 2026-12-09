"""Tests for the fake spoof detector: the contract suite plus its test-only behaviour."""

import pytest

from sesame.adapters.antispoof.fake import (
    DEFAULT_BONAFIDE_PROB,
    FAKE_DETECTOR_NAME,
    SPOOFED_BONAFIDE_PROB,
    FakeSpoofDetector,
    clip_hash,
)
from sesame.domain.models import AudioClip, ModelError, SpoofScore
from sesame.ports.antispoof import SpoofDetector, SpoofDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, silence, tone
from tests.contracts.test_spoof_detector import (
    NOISE_SEED,
    TONE_HZ,
    SpoofDetectorContract,
    short_clips,
    signal_clips,
)

CLIP_S = 1.0
# A bona fide probability between the extremes, as a detector unsure of a clip would give.
UNSURE_PROB = 0.3
OTHER_PROB = 0.8
# Probabilities just outside [0, 1].
INVALID_PROBS = [-0.1, 1.1]
# A rate a browser recording may arrive at before resampling.
OTHER_RATE_HZ = 8000


def _clip(samples: Samples, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Wrap synthetic samples in a clip.

    Args:
        samples: Mono samples in [-1, 1].
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), sample_rate_hz)


class TestFakeSpoofDetector(SpoofDetectorContract):
    """The fake detector with nothing marked passes the contract suite."""

    def make_adapter(self) -> SpoofDetector:
        """Build the fake with no marked clips.

        Returns:
            The detector.
        """
        return FakeSpoofDetector()


class TestMarkingFakeSpoofDetector(SpoofDetectorContract):
    """The fake detector with every suite clip marked also passes the contract suite."""

    def make_adapter(self) -> SpoofDetector:
        """Build the fake with the suite's clips marked as spoofed or unsure.

        Returns:
            The detector.
        """
        detector = FakeSpoofDetector(default_bonafide_prob=OTHER_PROB)
        for clip in signal_clips():
            detector.mark(clip)
        for clip in short_clips():
            detector.mark(clip, UNSURE_PROB)
        return detector


def test_name_is_the_fake_model() -> None:
    """The fake reports its own name."""
    assert FakeSpoofDetector().name == FAKE_DETECTOR_NAME


def test_unmarked_clip_is_bona_fide_by_default() -> None:
    """A clip never marked gets the default probability of a live voice."""
    score = FakeSpoofDetector().score(_clip(tone(TONE_HZ, CLIP_S)))

    assert score == SpoofScore(bonafide_prob=DEFAULT_BONAFIDE_PROB)


def test_default_probability_is_configurable() -> None:
    """The probability of unmarked clips can be set when the fake is built."""
    detector = FakeSpoofDetector(default_bonafide_prob=UNSURE_PROB)

    assert detector.score(_clip(noise(CLIP_S, NOISE_SEED))).bonafide_prob == UNSURE_PROB


def test_marked_clip_is_spoofed_by_default() -> None:
    """A clip marked without a probability is scored as a replay or a synthetic voice."""
    detector = FakeSpoofDetector()
    replayed = _clip(tone(TONE_HZ, CLIP_S))
    detector.mark(replayed)

    assert detector.score(replayed).bonafide_prob == SPOOFED_BONAFIDE_PROB


def test_marked_clip_returns_its_probability() -> None:
    """A clip with the same samples as a marked one gets the probability set for it."""
    detector = FakeSpoofDetector()
    detector.mark(_clip(tone(TONE_HZ, CLIP_S)), UNSURE_PROB)

    assert detector.score(_clip(tone(TONE_HZ, CLIP_S))).bonafide_prob == UNSURE_PROB


def test_marking_one_clip_leaves_the_others() -> None:
    """Only the marked clip changes score."""
    detector = FakeSpoofDetector()
    detector.mark(_clip(tone(TONE_HZ, CLIP_S)))

    score = detector.score(_clip(noise(CLIP_S, NOISE_SEED)))

    assert score.bonafide_prob == DEFAULT_BONAFIDE_PROB


def test_marking_again_replaces_the_probability() -> None:
    """The last probability set for a clip wins."""
    detector = FakeSpoofDetector()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    detector.mark(clip, UNSURE_PROB)
    detector.mark(clip, OTHER_PROB)

    assert detector.score(clip).bonafide_prob == OTHER_PROB


def test_marked_silence_returns_its_probability() -> None:
    """Silence is scored like any other clip that has samples."""
    detector = FakeSpoofDetector()
    clip = _clip(silence(CLIP_S))
    detector.mark(clip, UNSURE_PROB)

    assert detector.score(clip).bonafide_prob == UNSURE_PROB


def test_single_sample_is_scored() -> None:
    """The fake rejects only clips with no samples at all."""
    clip = _clip(tone(TONE_HZ, 1 / DEFAULT_SAMPLE_RATE_HZ))

    assert FakeSpoofDetector().score(clip).bonafide_prob == DEFAULT_BONAFIDE_PROB


def test_empty_clip_is_rejected_even_when_marked() -> None:
    """An empty clip cannot be scored, whatever was set for it."""
    detector = FakeSpoofDetector()
    empty = _clip(silence(0.0))
    detector.mark(empty, UNSURE_PROB)

    with pytest.raises(SpoofDetectorError):
        detector.score(empty)


@pytest.mark.parametrize("probability", INVALID_PROBS)
def test_invalid_default_probability_is_rejected(probability: float) -> None:
    """A default probability outside [0, 1] fails when the fake is built."""
    with pytest.raises(ModelError):
        FakeSpoofDetector(default_bonafide_prob=probability)


@pytest.mark.parametrize("probability", INVALID_PROBS)
def test_invalid_marked_probability_is_rejected(probability: float) -> None:
    """A probability outside [0, 1] fails when it is set, not when the clip is scored."""
    with pytest.raises(ModelError):
        FakeSpoofDetector().mark(_clip(tone(TONE_HZ, CLIP_S)), probability)


def test_same_samples_at_another_rate_are_another_clip() -> None:
    """Marking a clip does not mark the same samples at another rate."""
    detector = FakeSpoofDetector()
    samples = tone(TONE_HZ, CLIP_S)
    detector.mark(_clip(samples))

    score = detector.score(_clip(samples, OTHER_RATE_HZ))

    assert score.bonafide_prob == DEFAULT_BONAFIDE_PROB


def test_hash_depends_on_the_samples() -> None:
    """Equal samples give equal hashes and different samples different ones."""
    first = clip_hash(_clip(tone(TONE_HZ, CLIP_S)))

    assert first == clip_hash(_clip(tone(TONE_HZ, CLIP_S)))
    assert first != clip_hash(_clip(noise(CLIP_S, NOISE_SEED)))


def test_hash_depends_on_the_sample_rate() -> None:
    """The same samples at another rate give another hash."""
    samples = tone(TONE_HZ, CLIP_S)

    assert clip_hash(_clip(samples)) != clip_hash(_clip(samples, OTHER_RATE_HZ))
