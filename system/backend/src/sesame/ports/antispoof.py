"""Contract for the anti-spoofing check, which tells live voices from replays and synthetic speech.

Replayed recordings and synthetic voices (text-to-speech, voice cloning) can match the
claimed speaker well enough to fool speaker verification alone. A spoof detector looks
instead for the artefacts that replay and synthesis leave in the signal, and its score is
one of the inputs of the final decision.
"""

from typing import Protocol

from sesame.domain.models import AudioClip, SpoofScore


class SpoofDetectorError(ValueError):
    """Raised when a detector cannot score the clip it was given."""


class SpoofDetector(Protocol):
    """Scores how likely a clip is bona fide speech rather than a replay or a synthetic voice.

    Implementations are deterministic for a given clip and model, and never keep the audio
    they receive: the system stores no raw recordings.

    Attributes:
        name: Name of the detector and its model, such as `"aasist"`, never blank, so that
            scores and experiment results can be traced to the model that produced them.
    """

    name: str

    def score(self, clip: AudioClip) -> SpoofScore:
        """Score one clip.

        Args:
            clip: Mono audio, already pre-processed at the configured rate
                (`audio.sample_rate_hz`, 16 kHz by default); implementations may rely on it
                and do not resample.

        Returns:
            The probability that the clip is a live human voice, in [0, 1].

        Raises:
            SpoofDetectorError: If the clip holds too little audio to be scored.
        """
        ...
