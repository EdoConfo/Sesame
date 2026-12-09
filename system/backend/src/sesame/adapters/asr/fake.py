"""Fake transcriber for tests: returns the text scripted for a clip, recognized by its hash.

FOR TESTS ONLY. Nothing is recognized: a test registers the text it wants for a clip, and the
fake returns that text whenever it receives a clip with the same samples and rate. It exists so
that services and API tests run offline, with no model and no randomness; real voices always go
through the real adapters.
"""

import hashlib

from sesame.domain.models import AudioClip, Language, Transcript, Word

FAKE_TRANSCRIBER_NAME = "fake-scripted"

# Eight bytes hold any sample rate, so the rate and the samples never run into each other.
_RATE_BYTES = 8


def clip_hash(clip: AudioClip) -> str:
    """Compute the key under which a scripted transcript is stored.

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


class FakeTranscriber:
    """Returns scripted text for registered clips and empty text for every other clip.

    The words of a scripted text are spread evenly over the clip, one equal slot each, so
    their timestamps are in time order and inside the clip.

    Attributes:
        name: Name of the fake recognizer, used in logs and evaluation results.
    """

    def __init__(self) -> None:
        """Build a transcriber with no scripted clips."""
        self.name: str = FAKE_TRANSCRIBER_NAME
        self._scripts: dict[str, str] = {}

    def register(self, clip: AudioClip, text: str) -> None:
        """Script the text returned for a clip, replacing any text scripted before.

        Args:
            clip: Clip whose samples and rate identify it.
            text: Text to return for it, as a recognizer would produce it, not normalized.
        """
        self._scripts[clip_hash(clip)] = text

    def transcribe(self, clip: AudioClip, language: Language) -> Transcript:
        """Return the text scripted for a clip.

        Args:
            clip: Mono clip, at any sample rate.
            language: Language of the returned transcript; it does not change the text.

        Returns:
            The scripted text with one word per whitespace-separated token, or an empty
            transcript with no words when the clip was never registered.
        """
        text = self._scripts.get(clip_hash(clip), "")
        return Transcript(text=text, language=language, words=_spread_words(text, clip.duration_s))


def _spread_words(text: str, duration_s: float) -> tuple[Word, ...]:
    """Give each word of a text an equal slot of the clip, in order.

    Args:
        text: Text whose words are separated by whitespace.
        duration_s: Length of the clip, in seconds, not negative.

    Returns:
        The words with their timings, empty when the text is blank.
    """
    tokens = text.split()
    count = len(tokens)
    # Bounded by the duration: the product and the division may round just past the end.
    return tuple(
        Word(
            text=token,
            start_s=min(duration_s, duration_s * index / count),
            end_s=min(duration_s, duration_s * (index + 1) / count),
        )
        for index, token in enumerate(tokens)
    )
