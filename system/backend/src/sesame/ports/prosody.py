"""Contract for the prosodic stress check used against coercion.

Stress detection from voice is only a supporting signal: answering every question wrongly on
purpose is the primary defence against coercion, so a stress score alone can raise the silent alarm
but never rejects a verification.
"""

from collections.abc import Mapping
from typing import Protocol

from sesame.domain.models import AudioClip, StressScore


class StressDetectorError(ValueError):
    """Raised when a detector cannot analyse a clip or compare it with the baseline given."""


class StressDetector(Protocol):
    """Measures prosodic features of a clip and how far they depart from a calm baseline.

    Features are prosodic parameters such as pitch, loudness, speaking rate and pauses, as in
    the eGeMAPS set (Eyben et al., 2016). Enrollment records several calm clips: the baseline
    is the per-feature mean of `features` over those clips, computed by the enrollment service.
    At verification `score` compares a new clip with that baseline.

    Implementations must be deterministic: the same clip always gives the same features, and the
    same clip and baseline always give the same score.

    Attributes:
        name: Short identifier of the implementation, e.g. ``"egemaps"``, not blank.
    """

    name: str

    def features(self, clip: AudioClip) -> Mapping[str, float]:
        """Extract the prosodic features of a clip.

        The enrollment service averages the result over the user's calm clips to build the
        baseline later passed to `score`.

        Args:
            clip: Mono audio clip to analyse.

        Returns:
            Feature values by feature name. The same implementation always returns the same
            names, so that results of different clips can be compared.

        Raises:
            StressDetectorError: If the clip holds too little speech to measure its prosody.
        """
        ...

    def score(self, clip: AudioClip, baseline: Mapping[str, float] | None) -> StressScore:
        """Estimate how stressed the speaker of a clip sounds.

        A baseline from enrollment can be passed to compare the clip against the user's own calm
        voice; without one the clip is judged on its own, which is less reliable.

        Args:
            clip: Mono audio clip to analyse.
            baseline: Calm prosodic features of the claimed user, the per-feature mean of
                `features` over the calm enrollment clips, or ``None`` if no baseline is
                available.

        Returns:
            Stress score in [0, 1], where 0 is calm.

        Raises:
            StressDetectorError: If the clip holds too little speech to measure its prosody, or
                the keys of `baseline` differ from the feature names returned by `features`.
        """
        ...
