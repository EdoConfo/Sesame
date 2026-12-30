"""Request and response bodies of the enrollment endpoints.

Audio is not described here: every clip is uploaded as a multipart file next to these models.
No model carries a name, an answer or a transcript back to the client, except the analysis of a
clip in demo mode, which holds the text heard.
"""

from pydantic import BaseModel, ConfigDict, Field

from sesame.api.schemas.analysis import (
    ANALYSIS_DESCRIPTION,
    ENROLLED_ANSWER_EXAMPLE,
    ENROLLED_TAKE_EXAMPLE,
    ClipAnalysisResponse,
)


class StartEnrollmentRequest(BaseModel):
    """Identity claimed by a new user and the language they will answer in."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"name": "Ada Lovelace", "language": "en"}}
    )

    name: str = Field(
        description=(
            "Name and surname as typed by the user; only its normalized form is kept, as a "
            "keyed hash and an encrypted copy."
        ),
    )
    language: str = Field(
        default="en",
        description=(
            "Language of the questions and of the spoken answers, `en` or `it`; answers are "
            "checked as text, so later accesses must use the same language."
        ),
    )


class AssignedQuestionResponse(BaseModel):
    """A question the user must answer, as it is shown on the enrollment screens."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"id": "q07", "text": "What was your favourite subject in primary school?"}
        }
    )

    id: str = Field(description="Identifier of the question, used when uploading its answer.")
    text: str = Field(description="The question in the language of the enrollment.")


class StartEnrollmentResponse(BaseModel):
    """Enrollment just started, with the questions the user must answer."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "enrollment_id": "3f2b8c1e-5d4a-4f6b-9c7e-1a2b3c4d5e6f",
                "question_ids": ["q07", "q21", "q33"],
                "questions": [
                    {"id": "q07", "text": "What was your favourite subject in primary school?"},
                    {"id": "q21", "text": "Which room of your childhood home did you like most?"},
                    {"id": "q33", "text": "What was your favourite picnic food as a child?"},
                ],
                "min_name_takes": 3,
                "max_name_takes": 5,
                "max_clip_s": 30.0,
            }
        }
    )

    enrollment_id: str = Field(description="Identifier passed to every later enrollment step.")
    question_ids: list[str] = Field(
        description="Questions to answer, in the order they were drawn from the pool."
    )
    questions: list[AssignedQuestionResponse] = Field(
        description=(
            "The same questions in the same order, each with its text in the language of the "
            "enrollment, to show the user what to answer."
        )
    )
    min_name_takes: int = Field(
        description="Recordings of the name and surname needed before finishing."
    )
    max_name_takes: int = Field(description="Most recordings of the name and surname accepted.")
    max_clip_s: float = Field(
        description="Longest clip accepted by every upload of the enrollment, in seconds."
    )


class NameTakeResponse(BaseModel):
    """Recording of the name and surname accepted."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"name_takes": 2, "analysis": ENROLLED_TAKE_EXAMPLE}}
    )

    name_takes: int = Field(
        description="Recordings of the name accepted so far, this one included."
    )
    analysis: ClipAnalysisResponse | None = Field(default=None, description=ANALYSIS_DESCRIPTION)


class AnswerResponse(BaseModel):
    """Spoken answer accepted, transcribed and hashed; neither its text nor its audio is kept."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"question_id": "q07", "analysis": ENROLLED_ANSWER_EXAMPLE}}
    )

    question_id: str = Field(description="Question the answer was recorded for.")
    analysis: ClipAnalysisResponse | None = Field(default=None, description=ANALYSIS_DESCRIPTION)


class FinishEnrollmentResponse(BaseModel):
    """Enrollment completed and stored as a profile."""

    model_config = ConfigDict(
        json_schema_extra={"example": {"profile_id": "9a8b7c6d-5e4f-4a3b-8c2d-1e0f9a8b7c6d"}}
    )

    profile_id: str = Field(description="Identifier of the stored profile.")
