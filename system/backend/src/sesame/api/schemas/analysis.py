"""Analysis of one clip, shared by the replies of the enrollment and of the verification.

It is the only model that carries a transcript back to the client, and only in demo mode: the
service decides whether to give it, and the replies leave it out otherwise.
"""

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from sesame.services.analysis import ClipAnalysis

ANALYSIS_DESCRIPTION = (
    "What the system heard and measured on this clip, present only while demo mode is on; the "
    "field is left out of the response otherwise."
)
# One example per step, reused by the replies that carry the analysis.
NAME_EXAMPLE: dict[str, JsonValue] = {
    "heard": "Ada Lovelace.",
    "voice": 0.82,
    "t_low": 0.3,
    "t_high": 0.6,
    "t_voice": 0.5,
    "spoof": 0.04,
    "spoof_threshold": 0.5,
    "stress": 0.21,
    "stress_threshold": 0.5,
    "answer_ok": None,
    "digits_ok": None,
}
DIGITS_EXAMPLE: dict[str, JsonValue] = {
    **NAME_EXAMPLE,
    "heard": "5 8 3 9 2 0",
    "t_low": None,
    "t_high": None,
    "digits_ok": True,
}
ENROLLED_TAKE_EXAMPLE: dict[str, JsonValue] = dict.fromkeys(NAME_EXAMPLE)
ENROLLED_ANSWER_EXAMPLE: dict[str, JsonValue] = {**ENROLLED_TAKE_EXAMPLE, "heard": "Maths."}


class ClipAnalysisResponse(BaseModel):
    """Text, scores and checks of one clip; a value its step does not compute is null."""

    model_config = ConfigDict(from_attributes=True, json_schema_extra={"example": NAME_EXAMPLE})

    heard: str | None = Field(
        repr=False,
        description=(
            "Text recognized in the clip, as the recognizer wrote it; null for the name "
            "recordings of an enrollment, which are not transcribed. It is not stored."
        ),
    )
    voice: float | None = Field(
        description=(
            "Score of the voice against the enrolled one, on the scale of the speaker encoder, "
            "before normalization. Null when nothing could be compared, and for every answer "
            "whose `answer_ok` is false."
        )
    )
    t_low: float | None = Field(
        description="`voice` on the name below which the most questions are asked; name step only."
    )
    t_high: float | None = Field(
        description=(
            "`voice` on the name at or above which the fewest questions are asked; name step only."
        )
    )
    t_voice: float | None = Field(
        description=(
            "Voice score needed to accept, in [0, 1]. It is compared at the end with the "
            "normalized mean over the clips, so one clip below it is not a failure."
        )
    )
    spoof: float | None = Field(description="Probability that the clip is spoofed, in [0, 1].")
    spoof_threshold: float | None = Field(
        description=(
            "Spoof probability above which the session is rejected, in [0, 1]; one clip is enough."
        )
    )
    stress: float | None = Field(description="Stress score of the clip, in [0, 1].")
    stress_threshold: float | None = Field(
        description=(
            "Stress score above which the silent alarm is raised, in [0, 1]. It is compared at "
            "the end with the mean over the clips."
        )
    )
    answer_ok: bool | None = Field(
        description=(
            "Whether the answer matched a stored one in time; answer step only. False also for "
            "the questions that are not of the user, which are not told apart."
        )
    )
    digits_ok: bool | None = Field(
        description="Whether the digits matched the challenge in time; digits step only."
    )


def analysis_fields(analysis: ClipAnalysis | None) -> dict[str, ClipAnalysisResponse]:
    """Turn the analysis of a clip into the optional field of a reply.

    The replies are sent without the fields that were never set, so with no analysis the reply
    is the one of a system with no demo mode, while the nulls inside an analysis are kept.

    Args:
        analysis: The analysis the service gave, which it does only in demo mode.

    Returns:
        The `analysis` field to pass to the response model, or nothing.
    """
    if analysis is None:
        return {}
    return {"analysis": ClipAnalysisResponse.model_validate(analysis)}
