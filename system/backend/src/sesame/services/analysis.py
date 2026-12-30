"""What the system heard and measured on one clip, returned only in demo mode.

The enrollment and the verification build a `ClipAnalysis` after they accept a clip, from values
the step has already computed: nothing is computed for the analysis alone. It holds the text
heard, which is personal data, so it is only handed back to the caller and never stored or logged.
"""

from dataclasses import dataclass


# Without a generated `repr`, the text heard cannot end up in a log or in an error message.
@dataclass(frozen=True, repr=False)
class ClipAnalysis:
    """Text, scores and checks of one clip, each None when its step does not compute it.

    Attributes:
        heard: Text recognized in the clip, as the recognizer wrote it.
        voice: Score of the voice against the enrolled one, on the scale of the speaker encoder.
        t_low: Voice score on the name below which the most questions are asked; name step only.
        t_high: Voice score on the name at or above which the fewest questions are asked; name
            step only.
        t_voice: Voice score needed to accept, in [0, 1], compared at the end with the normalized
            mean over the clips of the session.
        spoof: Probability that the clip is spoofed, in [0, 1].
        spoof_threshold: Spoof probability above which the session is rejected, in [0, 1].
        stress: Stress score of the clip, in [0, 1].
        stress_threshold: Stress score above which the silent alarm is raised, in [0, 1],
            compared at the end with the mean over the clips of the session.
        answer_ok: Whether the answer matched a stored one within its time limit.
        digits_ok: Whether the digits matched the challenge within its time limit.
    """

    heard: str | None = None
    voice: float | None = None
    t_low: float | None = None
    t_high: float | None = None
    t_voice: float | None = None
    spoof: float | None = None
    spoof_threshold: float | None = None
    stress: float | None = None
    stress_threshold: float | None = None
    answer_ok: bool | None = None
    digits_ok: bool | None = None
