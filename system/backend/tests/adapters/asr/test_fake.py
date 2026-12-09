"""Tests for the fake transcriber: the contract suite plus its test-only behaviour."""

import pytest

from sesame.adapters.asr.fake import FAKE_TRANSCRIBER_NAME, FakeTranscriber, clip_hash
from sesame.domain.models import AudioClip
from sesame.ports.asr import Transcriber
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, silence, tone
from tests.contracts.test_transcriber import (
    NOISE_SEED,
    TONE_HZ,
    TranscriberContract,
    signal_clips,
)

# Text a recognizer could produce for an answer, with a number word left unnormalized.
SCRIPTED_TEXT = "My first dog was called Seven"
OTHER_TEXT = "sette due nove"
CLIP_S = 1.0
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


class TestFakeTranscriber(TranscriberContract):
    """The fake transcriber passes the contract suite, with text scripted for every signal."""

    def make_adapter(self) -> Transcriber:
        """Build the fake with text scripted for the suite's non-silent clips.

        Returns:
            The transcriber.
        """
        transcriber = FakeTranscriber()
        for clip in signal_clips():
            transcriber.register(clip, SCRIPTED_TEXT)
        return transcriber


class TestUnscriptedFakeTranscriber(TranscriberContract):
    """The fake transcriber with nothing scripted also passes the contract suite."""

    def make_adapter(self) -> Transcriber:
        """Build the fake with no scripted clips.

        Returns:
            The transcriber.
        """
        return FakeTranscriber()


def test_name_is_the_fake_model() -> None:
    """The fake reports its own name."""
    assert FakeTranscriber().name == FAKE_TRANSCRIBER_NAME


def test_registered_clip_returns_its_text() -> None:
    """A clip with the same samples as a registered one gets the scripted text unchanged."""
    transcriber = FakeTranscriber()
    transcriber.register(_clip(tone(TONE_HZ, CLIP_S)), SCRIPTED_TEXT)

    transcript = transcriber.transcribe(_clip(tone(TONE_HZ, CLIP_S)), "en")

    assert transcript.text == SCRIPTED_TEXT
    assert [word.text for word in transcript.words] == SCRIPTED_TEXT.split()


def test_unknown_clip_returns_empty_text() -> None:
    """A clip that was never registered gives an empty transcript with no words."""
    transcriber = FakeTranscriber()
    transcriber.register(_clip(tone(TONE_HZ, CLIP_S)), SCRIPTED_TEXT)

    transcript = transcriber.transcribe(_clip(noise(CLIP_S, NOISE_SEED)), "it")

    assert transcript.text == ""
    assert transcript.words == ()


def test_language_does_not_change_the_text() -> None:
    """The language only tags the transcript."""
    transcriber = FakeTranscriber()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    transcriber.register(clip, OTHER_TEXT)

    english = transcriber.transcribe(clip, "en")
    italian = transcriber.transcribe(clip, "it")

    assert english.text == italian.text == OTHER_TEXT
    assert (english.language, italian.language) == ("en", "it")


def test_registering_again_replaces_the_text() -> None:
    """The last text scripted for a clip wins."""
    transcriber = FakeTranscriber()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    transcriber.register(clip, SCRIPTED_TEXT)
    transcriber.register(clip, OTHER_TEXT)

    assert transcriber.transcribe(clip, "en").text == OTHER_TEXT


def test_scripted_silence_returns_its_text() -> None:
    """Silence gives no text only because nothing was scripted for it."""
    transcriber = FakeTranscriber()
    clip = _clip(silence(CLIP_S))
    transcriber.register(clip, OTHER_TEXT)

    assert transcriber.transcribe(clip, "it").text == OTHER_TEXT


def test_words_split_the_clip_evenly() -> None:
    """Each word gets an equal slot, the first at the start and the last at the end."""
    transcriber = FakeTranscriber()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    transcriber.register(clip, OTHER_TEXT)
    slot_s = CLIP_S / len(OTHER_TEXT.split())

    words = transcriber.transcribe(clip, "it").words

    assert [word.start_s for word in words] == pytest.approx([0.0, slot_s, 2 * slot_s])
    assert [word.end_s for word in words] == pytest.approx([slot_s, 2 * slot_s, CLIP_S])
    assert words[-1].end_s <= clip.duration_s


def test_blank_text_has_no_words() -> None:
    """Whitespace scripted for a clip is returned as it is, with no words."""
    transcriber = FakeTranscriber()
    clip = _clip(tone(TONE_HZ, CLIP_S))
    transcriber.register(clip, "  ")

    transcript = transcriber.transcribe(clip, "en")

    assert transcript.text == "  "
    assert transcript.words == ()


def test_transcription_is_deterministic() -> None:
    """The same clip always gives the same transcript."""
    transcriber = FakeTranscriber()
    clip = _clip(noise(CLIP_S, NOISE_SEED))
    transcriber.register(clip, SCRIPTED_TEXT)

    assert transcriber.transcribe(clip, "en") == transcriber.transcribe(clip, "en")


def test_hash_depends_on_the_samples() -> None:
    """Equal samples give equal hashes and different samples different ones."""
    first = clip_hash(_clip(tone(TONE_HZ, CLIP_S)))

    assert first == clip_hash(_clip(tone(TONE_HZ, CLIP_S)))
    assert first != clip_hash(_clip(noise(CLIP_S, NOISE_SEED)))


def test_hash_depends_on_the_sample_rate() -> None:
    """The same samples at another rate are another clip."""
    samples = tone(TONE_HZ, CLIP_S)

    assert clip_hash(_clip(samples)) != clip_hash(_clip(samples, OTHER_RATE_HZ))
