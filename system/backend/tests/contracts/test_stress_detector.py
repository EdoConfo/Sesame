"""Contract suite for the stress detector port.

An adapter runs the suite by subclassing `StressDetectorContract` in its own test module and
overriding `make_adapter`; the class here is not collected on its own, since it has no adapter
to test. Every clip is synthetic and built with `tests.audio_fixtures`.

Synthetic signals are neither calm nor stressed voices, so the suite never checks how stressed a
clip is judged: it checks that every clip is described by the same features, that every score is
in [0, 1], that a clip compared with its own features sounds calm, that extraction and scoring
are repeatable, and that clips or baselines that cannot be used are rejected only with
`StressDetectorError`.
"""

import math
from collections.abc import Mapping

import pytest

from sesame.domain.models import AudioClip, StressScore
from sesame.ports.prosody import StressDetector, StressDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, noise, silence, tone

# A tone in the middle of the speech band and a noise stand in for spoken clips.
TONE_HZ = 440.0
NOISE_SEED = 17
# Clip lengths a detector may receive after trimming, from a short name to a long answer.
DURATIONS_S = [0.5, 1.0, 3.0]
# Clips far shorter than any utterance, down to a single sample at 16 kHz: a detector may
# analyse them or reject them, but must do one of the two.
SHORT_DURATIONS_S = [1 / DEFAULT_SAMPLE_RATE_HZ, 0.01, 0.05, 0.1]
# A clip compared with its own features has nothing that departs from the baseline, so its
# score must stay well inside the calm end of the range.
CALM_SCORE_MAX = 0.1
# A feature name no detector is expected to return.
UNKNOWN_FEATURE = "not-a-prosodic-feature"


def _clip(samples: Samples) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


def signal_clips() -> list[AudioClip]:
    """Build the non-silent clips the suite analyses.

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


def _is_unit_score(score: StressScore) -> bool:
    """Tell whether a score is a stress score in [0, 1].

    Args:
        score: Score returned by a detector.

    Returns:
        True if it is a `StressScore` whose value is in [0, 1].
    """
    return isinstance(score, StressScore) and 0.0 <= score.value <= 1.0


def _mean_features(features: list[Mapping[str, float]]) -> dict[str, float]:
    """Average features per name, as the enrollment service builds a baseline.

    Args:
        features: Features of several clips, all with the same names.

    Returns:
        The per-feature mean.
    """
    return {
        name: math.fsum(values[name] for values in features) / len(features) for name in features[0]
    }


class StressDetectorContract:
    """Checks every `StressDetector` must pass."""

    def make_adapter(self) -> StressDetector:
        """Build the detector under test; adapters override this method.

        Returns:
            The detector.
        """
        raise NotImplementedError

    def test_name_is_not_blank(self) -> None:
        """The detector has a name for logs and evaluation results."""
        assert self.make_adapter().name.strip()

    def test_every_clip_has_the_same_feature_names(self) -> None:
        """Features of different clips can be compared name by name."""
        detector = self.make_adapter()

        names = [set(detector.features(clip)) for clip in signal_clips()]

        assert names[0]
        assert all(clip_names == names[0] for clip_names in names)

    def test_features_are_finite(self) -> None:
        """Every feature value is a finite number, so baselines can be averaged."""
        detector = self.make_adapter()

        for clip in signal_clips():
            assert all(math.isfinite(value) for value in detector.features(clip).values())

    def test_features_are_deterministic(self) -> None:
        """The same clip always gives the same features, even with other clips analysed between."""
        detector = self.make_adapter()
        clips = signal_clips()

        first = [dict(detector.features(clip)) for clip in clips]
        again = [dict(detector.features(clip)) for clip in reversed(clips)]

        assert first == list(reversed(again))

    def test_score_without_baseline_is_in_unit_interval(self) -> None:
        """A clip judged on its own gets a score in [0, 1]."""
        detector = self.make_adapter()

        for clip in signal_clips():
            assert _is_unit_score(detector.score(clip, None))

    def test_score_against_another_baseline_is_in_unit_interval(self) -> None:
        """A clip compared with the features of every other clip gets a score in [0, 1]."""
        detector = self.make_adapter()
        clips = signal_clips()
        baselines = [detector.features(clip) for clip in clips]

        for clip in clips:
            for baseline in baselines:
                assert _is_unit_score(detector.score(clip, baseline))

    def test_score_against_an_averaged_baseline_is_in_unit_interval(self) -> None:
        """A baseline averaged over several clips, as enrollment builds it, can be used."""
        detector = self.make_adapter()
        clips = signal_clips()
        baseline = _mean_features([detector.features(clip) for clip in clips])

        for clip in clips:
            assert _is_unit_score(detector.score(clip, baseline))

    def test_score_against_own_features_is_low(self) -> None:
        """A clip compared with its own features sounds calm."""
        detector = self.make_adapter()

        for clip in signal_clips():
            score = detector.score(clip, detector.features(clip))
            assert _is_unit_score(score)
            assert score.value <= CALM_SCORE_MAX

    def test_score_is_deterministic(self) -> None:
        """The same clip and baseline always give the same score."""
        detector = self.make_adapter()
        clips = signal_clips()
        baseline = detector.features(clips[0])

        first = [detector.score(clip, baseline) for clip in clips]
        again = [detector.score(clip, baseline) for clip in reversed(clips)]

        assert first == list(reversed(again))

    def test_score_depends_only_on_the_samples(self) -> None:
        """Two clips built from the same samples get the same features and score."""
        detector = self.make_adapter()

        for seconds in DURATIONS_S:
            first = _clip(noise(seconds, NOISE_SEED))
            second = _clip(noise(seconds, NOISE_SEED))
            assert dict(detector.features(first)) == dict(detector.features(second))
            assert detector.score(first, None) == detector.score(second, None)

    def test_baseline_missing_a_feature_is_rejected(self) -> None:
        """A baseline without one of the feature names is rejected."""
        detector = self.make_adapter()
        clip = signal_clips()[0]
        baseline = dict(detector.features(clip))
        baseline.pop(next(iter(baseline)))

        with pytest.raises(StressDetectorError):
            detector.score(clip, baseline)

    def test_baseline_with_an_unknown_feature_is_rejected(self) -> None:
        """A baseline with a feature name the detector does not return is rejected."""
        detector = self.make_adapter()
        clip = signal_clips()[0]
        baseline = {**detector.features(clip), UNKNOWN_FEATURE: 0.0}

        with pytest.raises(StressDetectorError):
            detector.score(clip, baseline)

    @pytest.mark.parametrize("index", range(len(short_clips())))
    def test_very_short_clip_is_analysed_or_rejected(self, index: int) -> None:
        """A clip with very little audio gets features and a score, or a `StressDetectorError`."""
        detector = self.make_adapter()
        clip = short_clips()[index]
        names = set(detector.features(signal_clips()[0]))

        try:
            features = detector.features(clip)
            score = detector.score(clip, None)
        except StressDetectorError:
            return
        assert set(features) == names
        assert _is_unit_score(score)

    def test_empty_clip_is_rejected(self) -> None:
        """A clip with no samples is rejected with `StressDetectorError`."""
        detector = self.make_adapter()
        empty = _clip(silence(0.0))
        baseline = detector.features(signal_clips()[0])

        with pytest.raises(StressDetectorError):
            detector.features(empty)
        with pytest.raises(StressDetectorError):
            detector.score(empty, None)
        with pytest.raises(StressDetectorError):
            detector.score(empty, baseline)
