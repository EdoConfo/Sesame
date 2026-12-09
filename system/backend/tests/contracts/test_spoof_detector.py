"""Contract suite for the spoof detector port.

An adapter runs the suite by subclassing `SpoofDetectorContract` in its own test module and
overriding `make_adapter`; the class here is not collected on its own, since it has no adapter
to test. Every clip is synthetic and built with `tests.audio_fixtures`.

Synthetic signals are neither live voices nor replays, so the suite never checks whether a clip
is judged bona fide: it checks that every score is a probability, that scoring is repeatable,
and that clips too short to score are rejected only with `SpoofDetectorError`.
"""

import pytest

from sesame.domain.models import AudioClip, SpoofScore
from sesame.ports.antispoof import SpoofDetector, SpoofDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, noise, silence, tone

# A tone in the middle of the speech band and a noise stand in for spoken clips.
TONE_HZ = 440.0
NOISE_SEED = 13
# Clip lengths a detector may receive after trimming, from a short name to a long answer.
DURATIONS_S = [0.5, 1.0, 3.0]
# Clips far shorter than any utterance, down to a single sample at 16 kHz: a detector may
# score them or reject them, but must do one of the two.
SHORT_DURATIONS_S = [1 / DEFAULT_SAMPLE_RATE_HZ, 0.01, 0.05, 0.1]


def _clip(samples: Samples) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


def signal_clips() -> list[AudioClip]:
    """Build the non-silent clips the suite scores.

    Returns:
        A tone, a noise and a tone followed by a noise, of every length in `DURATIONS_S`.
    """
    clips: list[AudioClip] = []
    for seconds in DURATIONS_S:
        clips.append(_clip(tone(TONE_HZ, seconds)))
        clips.append(_clip(noise(seconds, NOISE_SEED)))
        clips.append(_clip(concat(tone(TONE_HZ, seconds / 2), noise(seconds / 2, NOISE_SEED))))
    return clips


def short_clips() -> list[AudioClip]:
    """Build clips with very little audio in them.

    Returns:
        A tone, a noise and a silence of every length in `SHORT_DURATIONS_S`.
    """
    clips: list[AudioClip] = []
    for seconds in SHORT_DURATIONS_S:
        clips.append(_clip(tone(TONE_HZ, seconds)))
        clips.append(_clip(noise(seconds, NOISE_SEED)))
        clips.append(_clip(silence(seconds)))
    return clips


def _is_probability(score: SpoofScore) -> bool:
    """Tell whether a score is a bona fide probability.

    Args:
        score: Score returned by a detector.

    Returns:
        True if it is a `SpoofScore` whose probability is in [0, 1].
    """
    return isinstance(score, SpoofScore) and 0.0 <= score.bonafide_prob <= 1.0


class SpoofDetectorContract:
    """Checks every `SpoofDetector` must pass."""

    def make_adapter(self) -> SpoofDetector:
        """Build the detector under test; adapters override this method.

        Returns:
            The detector.
        """
        raise NotImplementedError

    def test_name_is_not_blank(self) -> None:
        """The detector has a name for logs and evaluation results."""
        assert self.make_adapter().name.strip()

    def test_score_is_a_probability(self) -> None:
        """Every clip of normal length gets a bona fide probability in [0, 1]."""
        detector = self.make_adapter()

        for clip in signal_clips():
            assert _is_probability(detector.score(clip))

    def test_score_is_deterministic(self) -> None:
        """The same clip always gives the same score, even with other clips scored between."""
        detector = self.make_adapter()
        clips = signal_clips()

        first = [detector.score(clip) for clip in clips]
        again = [detector.score(clip) for clip in reversed(clips)]

        assert first == list(reversed(again))

    def test_score_depends_only_on_the_samples(self) -> None:
        """Two clips built from the same samples get the same score."""
        detector = self.make_adapter()

        for seconds in DURATIONS_S:
            first = detector.score(_clip(noise(seconds, NOISE_SEED)))
            second = detector.score(_clip(noise(seconds, NOISE_SEED)))
            assert first == second

    @pytest.mark.parametrize("index", range(len(short_clips())))
    def test_very_short_clip_is_scored_or_rejected(self, index: int) -> None:
        """A clip with very little audio gets a probability or a `SpoofDetectorError`."""
        clip = short_clips()[index]

        try:
            score = self.make_adapter().score(clip)
        except SpoofDetectorError:
            return
        assert _is_probability(score)

    def test_empty_clip_is_rejected(self) -> None:
        """A clip with no samples is rejected with `SpoofDetectorError`."""
        with pytest.raises(SpoofDetectorError):
            self.make_adapter().score(_clip(silence(0.0)))
