"""Fake speaker encoder for tests: a voiceprint made of the power in a few frequency bands.

FOR TESTS ONLY. The voiceprint is the share of the signal power at a fixed set of frequencies,
so two clips with the same spectrum get the same voiceprint whoever speaks them, and a tone and
a noise are told apart as if they were two speakers. It exists so that services and API tests
run offline, with no model and no randomness; real voices always go through the real adapters.
"""

import math
from collections.abc import Sequence

from sesame.domain.models import AudioClip, Embedding
from sesame.ports.speaker import SpeakerEncoderError

FAKE_ENCODER_NAME = "fake-band-power"

# Sixteen bands give a voiceprint long enough to tell the synthetic test signals apart while
# keeping the pure Python filter bank fast on clips of a few seconds.
_BAND_COUNT = 16
# The bands span most of the telephone speech band, so they all stay below the Nyquist
# frequency of every rate the system records at (8 kHz and above).
_LOWEST_BAND_HZ = 100.0
_HIGHEST_BAND_HZ = 3800.0


class FakeSpeakerEncoder:
    """Describes a clip by how its power is spread over fixed frequency bands.

    Each component of the voiceprint is the square root of the share of the power found at one
    band, so every voiceprint has unit length and the cosine similarity of two of them is in
    [0, 1]. Loudness and duration do not change the voiceprint, only the shape of the spectrum.

    Attributes:
        name: Name of the fake model, stored in every voiceprint it produces.
    """

    def __init__(self) -> None:
        """Build the encoder."""
        self.name: str = FAKE_ENCODER_NAME

    def embed(self, clip: AudioClip) -> Embedding:
        """Compute the band power voiceprint of a single clip.

        Args:
            clip: Mono clip, at any sample rate.

        Returns:
            The voiceprint, with `model` equal to `name` and 16 components in [0, 1].

        Raises:
            SpeakerEncoderError: If the clip is empty or holds only digital silence.
        """
        samples = clip.to_floats()
        if not samples:
            raise SpeakerEncoderError("Cannot compute a voiceprint of an empty clip.")
        powers = [
            _goertzel_power(samples, frequency_hz / clip.sample_rate_hz)
            for frequency_hz in _band_frequencies_hz()
        ]
        total = math.fsum(powers)
        if total <= 0.0:
            raise SpeakerEncoderError("Cannot compute a voiceprint of a silent clip.")
        # The square root of each share makes the vector unit length, so cosine similarity
        # compares only the shape of the spectrum (the Hellinger affinity of the two spectra).
        return Embedding(
            values=tuple(math.sqrt(power / total) for power in powers), model=self.name
        )

    def score(self, enrolled: Embedding, probe: Embedding) -> float:
        """Compare two voiceprints by cosine similarity.

        Args:
            enrolled: Voiceprint stored at enrollment, from `enroll` or `embed`.
            probe: Voiceprint of the clip being verified, from `embed`.

        Returns:
            The cosine similarity, in [0, 1] for voiceprints of this encoder.

        Raises:
            SpeakerEncoderError: If either voiceprint was not produced by this encoder or their
                dimensions differ.
        """
        for embedding in (enrolled, probe):
            if embedding.model != self.name:
                raise SpeakerEncoderError(
                    f"Voiceprint of model {embedding.model!r} cannot be scored by {self.name!r}."
                )
        if enrolled.dim != probe.dim:
            raise SpeakerEncoderError(
                f"Voiceprints have different dimensions: {enrolled.dim} and {probe.dim}."
            )
        norms = _norm(enrolled.values) * _norm(probe.values)
        dot = math.fsum(a * b for a, b in zip(enrolled.values, probe.values, strict=True))
        return dot / norms

    def enroll(self, clips: Sequence[AudioClip]) -> Embedding:
        """Average the voiceprints of several takes.

        Args:
            clips: At least one clip, at any sample rate.

        Returns:
            The mean of the voiceprints of the clips, with `model` equal to `name`.

        Raises:
            SpeakerEncoderError: If `clips` is empty or any clip is empty or silent.
        """
        if not clips:
            raise SpeakerEncoderError("Enrollment needs at least one clip.")
        voiceprints = [self.embed(clip).values for clip in clips]
        mean = tuple(
            math.fsum(column) / len(voiceprints) for column in zip(*voiceprints, strict=True)
        )
        return Embedding(values=mean, model=self.name)


def _band_frequencies_hz() -> list[float]:
    """Return the centre frequency of each band, evenly spaced on a logarithmic scale.

    Returns:
        The frequencies, in Hz, in increasing order.
    """
    ratio = (_HIGHEST_BAND_HZ / _LOWEST_BAND_HZ) ** (1 / (_BAND_COUNT - 1))
    return [_LOWEST_BAND_HZ * ratio**index for index in range(_BAND_COUNT)]


def _goertzel_power(samples: Sequence[float], cycles_per_sample: float) -> float:
    """Measure the power of a signal at one frequency.

    Args:
        samples: Mono samples, at least one.
        cycles_per_sample: Frequency divided by the sample rate.

    Returns:
        The squared magnitude of the DFT term at that frequency, not negative.
    """
    # A single DFT term computed in one pass with no FFT library, following the recurrence of
    # Goertzel, "An algorithm for the evaluation of finite trigonometric series", 1958.
    coefficient = 2.0 * math.cos(2.0 * math.pi * cycles_per_sample)
    previous, before_previous = 0.0, 0.0
    for sample in samples:
        previous, before_previous = sample + coefficient * previous - before_previous, previous
    power = previous**2 + before_previous**2 - coefficient * previous * before_previous
    # Rounding can leave a tiny negative value when the true power is zero.
    return max(power, 0.0)


def _norm(values: Sequence[float]) -> float:
    """Return the Euclidean length of a vector.

    Args:
        values: Components of the vector.

    Returns:
        The length, not negative.
    """
    return math.sqrt(math.fsum(value * value for value in values))
