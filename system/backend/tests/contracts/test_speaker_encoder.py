"""Contract suite for the speaker encoder port.

An adapter runs the suite by subclassing `SpeakerEncoderContract` in its own test module and
overriding `make_adapter`; the class here is not collected on its own, since it has no adapter
to test. Every clip is synthetic and built with `tests.audio_fixtures`.

The scale of the score depends on the model (cosine similarity for neural encoders, an
unbounded log-likelihood ratio for GMM-UBM), so the checks never assume a fixed range: they
compare scores of the same encoder with each other.
"""

import math
from dataclasses import replace

import pytest

from sesame.domain.models import AudioClip, Embedding
from sesame.ports.speaker import SpeakerEncoder, SpeakerEncoderError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, noise, silence, tone

# Tones across the speech band and a noise stand in for different speakers.
LOW_TONE_HZ = 220.0
MID_TONE_HZ = 440.0
HIGH_TONE_HZ = 1800.0
NOISE_SEED = 7
CLIP_S = 1.0
# Clip lengths an encoder may receive after trimming, from a short name to a long answer.
DURATIONS_S = [0.5, 1.0, 2.0]
# A probe of the same clip may score a little below its own best because of rounding.
SCORE_TOLERANCE = 1e-6
# A model name no real or fake encoder uses.
OTHER_MODEL = "another-model"


def _clip(samples: Samples) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


def _speakers() -> list[AudioClip]:
    """Build clips that differ as much as two speakers do.

    Returns:
        Three tones at different pitches and a noise, each one second long.
    """
    return [
        _clip(tone(LOW_TONE_HZ, CLIP_S)),
        _clip(tone(MID_TONE_HZ, CLIP_S)),
        _clip(tone(HIGH_TONE_HZ, CLIP_S)),
        _clip(noise(CLIP_S, NOISE_SEED)),
    ]


def _empty_clip() -> AudioClip:
    """Build a clip with no samples.

    Returns:
        The empty clip at the default rate.
    """
    return _clip(silence(0.0))


class SpeakerEncoderContract:
    """Checks every `SpeakerEncoder` must pass."""

    def make_adapter(self) -> SpeakerEncoder:
        """Build the encoder under test; adapters override this method.

        Returns:
            The encoder.
        """
        raise NotImplementedError

    def test_name_is_not_blank(self) -> None:
        """The encoder has a name to store in its voiceprints."""
        assert self.make_adapter().name.strip()

    @pytest.mark.parametrize("seconds", DURATIONS_S)
    def test_dimension_is_fixed_for_any_clip(self, seconds: float) -> None:
        """Clips of any content and length give voiceprints of one dimension."""
        encoder = self.make_adapter()
        reference = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S))).dim
        clips = [
            _clip(tone(LOW_TONE_HZ, seconds)),
            _clip(tone(HIGH_TONE_HZ, seconds)),
            _clip(noise(seconds, NOISE_SEED)),
            _clip(concat(tone(LOW_TONE_HZ, seconds / 2), noise(seconds / 2, NOISE_SEED))),
        ]

        assert [encoder.embed(clip).dim for clip in clips] == [reference] * len(clips)

    def test_embedding_is_tagged_with_the_model(self) -> None:
        """Every voiceprint carries the name of the encoder that produced it."""
        encoder = self.make_adapter()

        assert encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S))).model == encoder.name

    def test_embedding_is_deterministic(self) -> None:
        """The same clip always gives the same voiceprint."""
        encoder = self.make_adapter()
        clip = _clip(noise(CLIP_S, NOISE_SEED))

        assert encoder.embed(clip) == encoder.embed(clip)

    @pytest.mark.parametrize("index", range(len(_speakers())))
    def test_identical_clip_scores_close_to_the_maximum(self, index: int) -> None:
        """A clip scored against itself scores at least as high as against any other clip."""
        encoder = self.make_adapter()
        voiceprints = [encoder.embed(clip) for clip in _speakers()]
        enrolled = voiceprints[index]

        scores = [encoder.score(enrolled, probe) for probe in voiceprints]

        assert all(math.isfinite(score) for score in scores)
        assert scores[index] >= max(scores) - SCORE_TOLERANCE

    def test_score_is_symmetric(self) -> None:
        """Swapping the two voiceprints does not change the score."""
        encoder = self.make_adapter()
        voiceprints = [encoder.embed(clip) for clip in _speakers()]

        for first in voiceprints:
            for second in voiceprints:
                assert encoder.score(first, second) == pytest.approx(
                    encoder.score(second, first), abs=SCORE_TOLERANCE
                )

    def test_score_is_deterministic(self) -> None:
        """The same pair of voiceprints always gives the same score."""
        encoder = self.make_adapter()
        first, second = (encoder.embed(clip) for clip in _speakers()[:2])

        assert encoder.score(first, second) == encoder.score(first, second)

    @pytest.mark.parametrize("takes", [1, 3, 5])
    def test_enroll_returns_a_voiceprint_of_the_same_dimension(self, takes: int) -> None:
        """An enrolled voiceprint has the model and dimension of a single voiceprint."""
        encoder = self.make_adapter()
        clips = [_clip(tone(MID_TONE_HZ, seconds)) for seconds in DURATIONS_S * takes][:takes]

        enrolled = encoder.enroll(clips)

        assert enrolled.model == encoder.name
        assert enrolled.dim == encoder.embed(clips[0]).dim

    def test_enrolled_voiceprint_can_be_scored(self) -> None:
        """An enrolled voiceprint is compared with a probe to a finite score."""
        encoder = self.make_adapter()
        enrolled = encoder.enroll(_speakers())

        score = encoder.score(enrolled, encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S))))

        assert math.isfinite(score)

    def test_empty_clip_cannot_be_embedded(self) -> None:
        """A clip with no samples is rejected with `SpeakerEncoderError`."""
        with pytest.raises(SpeakerEncoderError):
            self.make_adapter().embed(_empty_clip())

    def test_enroll_without_clips_raises(self) -> None:
        """Enrollment with no takes is rejected with `SpeakerEncoderError`."""
        with pytest.raises(SpeakerEncoderError):
            self.make_adapter().enroll([])

    def test_enroll_with_an_empty_clip_raises(self) -> None:
        """One empty take among valid ones is rejected with `SpeakerEncoderError`."""
        clips = [_clip(tone(MID_TONE_HZ, CLIP_S)), _empty_clip()]

        with pytest.raises(SpeakerEncoderError):
            self.make_adapter().enroll(clips)

    def test_voiceprint_of_another_model_cannot_be_scored(self) -> None:
        """A voiceprint produced by another model is rejected on either side."""
        encoder = self.make_adapter()
        own = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
        foreign = replace(own, model=OTHER_MODEL)

        with pytest.raises(SpeakerEncoderError):
            encoder.score(foreign, own)
        with pytest.raises(SpeakerEncoderError):
            encoder.score(own, foreign)

    def test_voiceprints_of_different_dimensions_cannot_be_scored(self) -> None:
        """Two voiceprints whose dimensions differ are rejected."""
        encoder = self.make_adapter()
        own = encoder.embed(_clip(tone(MID_TONE_HZ, CLIP_S)))
        longer = Embedding(values=(*own.values, 0.0), model=own.model)

        with pytest.raises(SpeakerEncoderError):
            encoder.score(own, longer)
