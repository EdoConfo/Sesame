"""Request and response bodies of the verification endpoints.

Audio is not described here: every clip is uploaded as a multipart file next to these models.
No response before the last one says whether a step went well: the name and answer steps only
acknowledge that the clip was received, and only the digits step returns the outcome. No model
carries a name, an answer or a transcript back to the client. The one exception is demo mode:
each clip then comes back with its analysis, which holds the text heard, the outcome comes with the
scores, thresholds and checks of every step behind it, and the operator can then label who was
really speaking.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, JsonValue

from sesame.api.schemas.analysis import (
    ANALYSIS_DESCRIPTION,
    DIGITS_EXAMPLE,
    NAME_EXAMPLE,
    ClipAnalysisResponse,
)

ClipStep = Literal["name", "answer"]
# The values of the final outcome, as the verification service returns them.
OutcomeValue = Literal["accept", "reject", "alarm"]
# The values of the ground truth of an attempt, as the verification service accepts them.
TrueLabelValue = Literal["genuine", "impostor", "replay", "clone"]
# Shared by the details model and the result that carries them, so the two examples agree.
_DEMO_EXAMPLE: dict[str, JsonValue] = {
    "voice": 0.82,
    "answers_ok": 2,
    "answers_asked": 2,
    "duress": False,
    "digits_ok": True,
    "spoof": 0.04,
    "stress": 0.21,
    "fused": 0.88,
    "t_final": 0.5,
    "t_voice": 0.5,
    "spoof_threshold": 0.5,
    "stress_threshold": 0.5,
}


class StartSessionRequest(BaseModel):
    """Language the user will speak during the verification."""

    model_config = ConfigDict(json_schema_extra={"example": {"language": "en"}})

    language: str = Field(
        default="en",
        description=(
            "Language of the questions and of the spoken clips, `en` or `it`; it must be the "
            "language the user enrolled in, since answers are checked as text."
        ),
    )


class StartSessionResponse(BaseModel):
    """Verification session just opened."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f",
                "expires_in_s": 300.0,
                "max_clip_s": 30.0,
            }
        }
    )

    session_id: str = Field(description="Identifier passed to every later verification step.")
    expires_in_s: float = Field(
        description="Seconds after which the whole session expires, measured on the server."
    )
    max_clip_s: float = Field(
        description="Longest clip accepted by every upload of the session, in seconds."
    )


class ClipReceivedResponse(BaseModel):
    """Clip received and processed; outside demo mode the reply reveals nothing more."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f",
                "step": "name",
                "analysis": NAME_EXAMPLE,
            }
        }
    )

    session_id: str = Field(description="Session the clip was received for.")
    step: ClipStep = Field(description="Step the clip was received for: `name` or `answer`.")
    analysis: ClipAnalysisResponse | None = Field(default=None, description=ANALYSIS_DESCRIPTION)


class QuestionResponse(BaseModel):
    """Next personal question to answer aloud, or none when every question is answered."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "question": "What was the name of your first pet?",
                "done": False,
                "answer_timeout_s": 20.0,
            }
        }
    )

    question: str | None = Field(
        description=(
            "Text of the question in the language of the session, or null when every question "
            "is answered. Asking again before answering returns the same question with the "
            "same time limit."
        )
    )
    done: bool = Field(
        description="True when every question is answered: request the digit challenge next."
    )
    answer_timeout_s: float = Field(
        description=(
            "Seconds allowed to answer, counted on the server from the first time the question "
            "was served; a late answer counts as wrong."
        )
    )


class ChallengeResponse(BaseModel):
    """One-time digit sequence to repeat aloud."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"digits": "583920", "timeout_s": 10.0}}
    )

    digits: str = Field(
        description=(
            "Digits to repeat, as `0`-`9` characters; drawn once per session, so asking again "
            "returns the same digits with the same time limit."
        )
    )
    timeout_s: float = Field(
        description=(
            "Seconds allowed to repeat the digits, counted on the server from the first time "
            "the challenge was issued; late digits count as wrong."
        )
    )


class DemoDetails(BaseModel):
    """Scores, thresholds and checks behind a decision, returned only in demo mode."""

    model_config = ConfigDict(json_schema_extra={"example": _DEMO_EXAMPLE})

    voice: float = Field(
        description=(
            "Identity score of the voice over the session, normalized, in [0, 1]; 0 when no "
            "clip could be scored against a voiceprint."
        )
    )
    answers_ok: int = Field(description="Real questions answered correctly and in time.")
    answers_asked: int = Field(description="Real questions asked, decoys excluded.")
    duress: bool = Field(
        description=(
            "Whether coercion was signalled: every answer to the real questions wrong with a "
            "matching voice."
        )
    )
    digits_ok: bool = Field(
        description="Whether the spoken digits matched the challenge within its time limit."
    )
    spoof: float = Field(
        description="Highest spoof probability over the clips of the session, in [0, 1]."
    )
    stress: float = Field(description="Mean stress score over the clips of the session, in [0, 1].")
    fused: float = Field(description="Fused identity score of the session, in [0, 1].")
    t_final: float = Field(description="Fused identity score needed to accept, in [0, 1].")
    t_voice: float = Field(
        description=(
            "Voice score needed to accept, in [0, 1]; `voice` below it is rejected whatever the "
            "fused score."
        )
    )
    spoof_threshold: float = Field(
        description="Spoof probability above which the session is rejected, in [0, 1]."
    )
    stress_threshold: float = Field(
        description="Stress score above which the silent alarm is raised, in [0, 1]."
    )


class VerificationResultResponse(BaseModel):
    """Final decision of the verification."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "outcome": "accept",
                "demo": _DEMO_EXAMPLE,
                "analysis": DIGITS_EXAMPLE,
            }
        }
    )

    outcome: OutcomeValue = Field(
        description=(
            "`accept`, `reject` or `alarm`. `alarm` grants access with a silent alarm, so a "
            "client must show it to the user exactly as `accept`."
        )
    )
    demo: DemoDetails | None = Field(
        default=None,
        description=(
            "Scores, thresholds and checks behind the outcome, present only when `demo_mode` "
            "is on in the settings; the field is left out of the response otherwise."
        ),
    )
    analysis: ClipAnalysisResponse | None = Field(default=None, description=ANALYSIS_DESCRIPTION)


class LabelRequest(BaseModel):
    """Who was really speaking during a verification, sent by the operator in demo mode."""

    model_config = ConfigDict(json_schema_extra={"example": {"true_label": "genuine"}})

    true_label: TrueLabelValue = Field(
        description=(
            "`genuine` when the claimed person was really speaking; otherwise the kind of "
            "attack: `impostor` (another person speaking live), `replay` (a recording of the "
            "claimed person played back) or `clone` (a synthetic voice). Never a name."
        )
    )


class LabelResponse(BaseModel):
    """Label stored on the attempt of the session."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "session_id": "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f",
                "true_label": "genuine",
            }
        }
    )

    session_id: str = Field(description="Session whose attempt was labelled.")
    true_label: TrueLabelValue = Field(description="Label now stored on the attempt.")
