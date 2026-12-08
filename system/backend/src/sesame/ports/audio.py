"""Audio pre-processing contracts: decoding uploads and finding the speech in a clip.

Every other module (speaker, speech-to-text, anti-spoofing, prosody) works on the same kind of
input: mono PCM at a known sample rate, with the silence around the speech removed. A decoder
turns whatever the browser or the recorder uploaded into such a clip, and a voice activity
detector finds where the speech is so that silence and pauses do not dilute the scores.
"""

from collections.abc import Sequence
from typing import Protocol

from sesame.domain.models import AudioClip


class AudioDecodeError(ValueError):
    """Raised when a decoder cannot decode the data it was given."""


class AudioDecoder(Protocol):
    """Decodes an uploaded audio file into a mono clip at a requested sample rate.

    Implementations accept the common container and codec formats (for example WAV, FLAC,
    MP3, Ogg and WebM with Opus), mix multi-channel audio down to mono and resample it. They
    never keep the bytes they receive: the system stores no raw recordings.
    """

    def decode(self, data: bytes, sample_rate_hz: int) -> AudioClip:
        """Decode an audio file into mono PCM.

        Args:
            data: Complete content of the uploaded file, in any supported format.
            sample_rate_hz: Sampling rate of the returned clip in hertz, strictly positive,
                usually the configured `audio.sample_rate_hz` (16 kHz).

        Returns:
            The decoded mono clip at `sample_rate_hz`. Its samples may be empty when the file
            holds no audio frames.

        Raises:
            AudioDecodeError: If `data` is not a supported or valid audio file, or if
                `sample_rate_hz` is not positive.
        """
        ...


class VoiceActivityDetector(Protocol):
    """Finds the stretches of a clip that contain speech.

    Implementations wrap a voice activity model, such as Silero VAD, and are deterministic for
    a given clip and model. They accept clips at any sample rate and resample internally if
    their model needs it.
    """

    def speech_segments(self, clip: AudioClip) -> Sequence[tuple[float, float]]:
        """List the stretches of speech in a clip.

        Args:
            clip: Mono audio clip, possibly empty.

        Returns:
            The `(start, end)` times of each stretch of speech, in seconds from the start of
            the clip, with `0 <= start < end <= clip.duration_s`. Segments are sorted by
            start time and do not overlap. The sequence is empty when the clip contains no
            speech.
        """
        ...

    def trim(self, clip: AudioClip) -> AudioClip:
        """Remove the silence and pauses from a clip, keeping only its speech.

        Args:
            clip: Mono audio clip, possibly empty.

        Returns:
            A clip at the same sample rate holding the speech segments of `clip` in their
            original order. Each segment is widened by the margin of silence the
            implementation is configured with (`audio.vad_margin_s`), so that word onsets are
            not cut; margins are clipped to the bounds of `clip`, and stretches that then
            overlap are merged. Every sample of the result therefore comes from `clip` at most
            once and in order, and the result is never longer than `clip`. The samples are
            empty when the clip contains no speech.
        """
        ...
