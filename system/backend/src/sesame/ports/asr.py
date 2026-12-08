"""Speech-to-text contract: turns a spoken clip into raw recognized text."""

from typing import Protocol

from sesame.domain.models import AudioClip, Language, Transcript


class Transcriber(Protocol):
    """Recognizes the words spoken in an audio clip.

    Implementations wrap a speech recognition model, such as Whisper. They only recognize:
    deciding whether the text matches an expected answer or digit sequence is up to the
    services, after normalization.

    Attributes:
        name: Identifier of the recognizer and its model, used in logs and evaluation results.
    """

    name: str

    def transcribe(self, clip: AudioClip, language: Language) -> Transcript:
        """Transcribe the speech in a clip.

        Args:
            clip: Mono audio to transcribe, already pre-processed at the configured rate
                (`audio.sample_rate_hz`, 16 kHz by default); implementations may rely on it
                and do not resample.
            language: Language the user is expected to speak. It is a hint that steers the
                recognizer, not a guarantee about the content of the clip.

        Returns:
            The recognized text as the model produced it, not normalized: casing, punctuation
            and number words (for example `"seven"` or `"sette"`) are left unchanged. The text
            is empty when no speech is recognized. The transcript's `language` is the one
            passed in, never the one the model detects: answers are checked in the language
            the user enrolled in.
        """
        ...
