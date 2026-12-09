"""Contract suite for the transcriber port.

An adapter runs the suite by subclassing `TranscriberContract` in its own test module and
overriding `make_adapter`; the class here is not collected on its own, since it has no adapter
to test. Every clip is synthetic and built with `tests.audio_fixtures`.

Synthetic signals carry no words, so the suite never checks what is recognized: it checks the
shape of every transcript (language, word timings) and that silence gives no text. An adapter
that recognizes nothing in tones and noise still passes; the fake scripts text for the clips of
`signal_clips` so that the timing checks have words to look at.
"""

import pytest

from sesame.domain.models import LANGUAGES, AudioClip, Language
from sesame.ports.asr import Transcriber
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, concat, noise, silence, tone

# A tone in the middle of the speech band and a noise stand in for spoken clips.
TONE_HZ = 440.0
NOISE_SEED = 11
# Clip lengths a recognizer may receive after trimming, from a short name to a long answer.
DURATIONS_S = [0.5, 1.0, 3.0]
# Recognizers round timestamps to their frame step (20 ms for Whisper), so the last word may
# end a little after the last sample.
TIMESTAMP_TOLERANCE_S = 0.02


def _clip(samples: Samples) -> AudioClip:
    """Wrap synthetic samples in a clip at the default rate.

    Args:
        samples: Mono samples in [-1, 1].

    Returns:
        The clip.
    """
    return AudioClip.from_floats(samples.tolist(), DEFAULT_SAMPLE_RATE_HZ)


def signal_clips() -> list[AudioClip]:
    """Build the non-silent clips the suite transcribes.

    Returns:
        A tone, a noise and a tone followed by a noise, of every length in `DURATIONS_S`.
    """
    clips: list[AudioClip] = []
    for seconds in DURATIONS_S:
        clips.append(_clip(tone(TONE_HZ, seconds)))
        clips.append(_clip(noise(seconds, NOISE_SEED)))
        clips.append(_clip(concat(tone(TONE_HZ, seconds / 2), noise(seconds / 2, NOISE_SEED))))
    return clips


class TranscriberContract:
    """Checks every `Transcriber` must pass."""

    def make_adapter(self) -> Transcriber:
        """Build the transcriber under test; adapters override this method.

        Returns:
            The transcriber.
        """
        raise NotImplementedError

    def test_name_is_not_blank(self) -> None:
        """The transcriber has a name for logs and evaluation results."""
        assert self.make_adapter().name.strip()

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_transcript_is_in_the_requested_language(self, language: Language) -> None:
        """The transcript carries the language asked for, not one the model detects."""
        transcriber = self.make_adapter()

        for clip in signal_clips():
            assert transcriber.transcribe(clip, language).language == language

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_words_are_in_time_order(self, language: Language) -> None:
        """Each word starts no earlier than the one before it and ends after it starts."""
        transcriber = self.make_adapter()

        for clip in signal_clips():
            words = transcriber.transcribe(clip, language).words
            starts = [word.start_s for word in words]
            assert starts == sorted(starts)
            assert all(word.start_s <= word.end_s for word in words)

    @pytest.mark.parametrize("language", LANGUAGES)
    def test_words_are_inside_the_clip(self, language: Language) -> None:
        """Word timings lie between the start and the end of the clip."""
        transcriber = self.make_adapter()

        for clip in signal_clips():
            limit_s = clip.duration_s + TIMESTAMP_TOLERANCE_S
            for word in transcriber.transcribe(clip, language).words:
                assert 0.0 <= word.start_s <= limit_s
                assert 0.0 <= word.end_s <= limit_s

    @pytest.mark.parametrize("language", LANGUAGES)
    @pytest.mark.parametrize("seconds", DURATIONS_S)
    def test_silence_gives_no_text(self, language: Language, seconds: float) -> None:
        """A clip with nothing said gives empty or blank text."""
        transcript = self.make_adapter().transcribe(_clip(silence(seconds)), language)

        assert not transcript.text.strip()
