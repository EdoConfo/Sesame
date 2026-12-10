"""Request and response bodies of the verification endpoints.

Audio is not described here: every clip is uploaded as a multipart file next to these models.
No response before the last one says whether a step went well: the name and answer steps only
acknowledge that the clip was received, and only the digits step returns the outcome. No model
carries a name, an answer or a transcript back to the client.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ClipStep = Literal["name", "answer"]
# The values of the final outcome, as the verification service returns them.
OutcomeValue = Literal["accept", "reject", "alarm"]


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
            }
        }
    )

    session_id: str = Field(description="Identifier passed to every later verification step.")
    expires_in_s: float = Field(
        description="Seconds after which the whole session expires, measured on the server."
    )


class ClipReceivedResponse(BaseModel):
    """Clip received and processed; whether it matched is revealed only at the end."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"session_id": "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f", "step": "name"}
        }
    )

    session_id: str = Field(description="Session the clip was received for.")
    step: ClipStep = Field(description="Step the clip was received for: `name` or `answer`.")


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


class VerificationResultResponse(BaseModel):
    """Final decision of the verification."""

    model_config = ConfigDict(json_schema_extra={"example": {"outcome": "accept"}})

    outcome: OutcomeValue = Field(
        description=(
            "`accept`, `reject` or `alarm`. `alarm` grants access with a silent alarm, so a "
            "client must show it to the user exactly as `accept`."
        )
    )
