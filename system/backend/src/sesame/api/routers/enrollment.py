"""Enrollment endpoints: start, name takes, spoken answers, their replacement and finish.

Each endpoint passes the request to `EnrollmentService` and turns its result into a response
model; the service errors become JSON error responses in `api/errors.py`. The handlers are plain
functions, so FastAPI runs them in its thread pool: decoding, embedding and transcribing a clip
take long enough to block the event loop otherwise.

The service decides whether to give the analysis of a clip, which it does only in demo mode: with
demo mode off the `analysis` field is left out of the replies.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, UploadFile, status

from sesame.api.deps import get_enrollment_service, get_settings
from sesame.api.errors import ErrorCode, error_responses
from sesame.api.schemas.analysis import analysis_fields
from sesame.api.schemas.enrollment import (
    AnswerResponse,
    AssignedQuestionResponse,
    FinishEnrollmentResponse,
    NameTakeResponse,
    StartEnrollmentRequest,
    StartEnrollmentResponse,
)
from sesame.config import Settings
from sesame.services.enrollment import EnrollmentService

router = APIRouter(prefix="/enrollments")

Service = Annotated[EnrollmentService, Depends(get_enrollment_service)]
EnrollmentId = Annotated[str, Path(description="Identifier returned by `POST /enrollments`.")]
AudioFile = Annotated[
    UploadFile,
    File(
        description=(
            "Recorded clip, at most `audio.max_clip_s` seconds long: WAV with the fake profile; "
            "WAV, FLAC, Ogg or MP3, plus WebM when ffmpeg is installed, with the real one."
        )
    ),
]

# Every clip is checked the same way before it is used, so the clip endpoints share these codes.
_CLIP_ERRORS = (ErrorCode.CLIP_INVALID, ErrorCode.CLIP_SILENT, ErrorCode.CLIP_TOO_SHORT)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Start an enrollment",
    description=(
        "Claims a name for a new user and assigns the personal questions to answer, drawn at "
        "random from the pool and returned with their texts in the chosen language. Use the "
        "returned `enrollment_id` in the next steps: record the name between `min_name_takes` "
        "and `max_name_takes` times, answer every question, then finish. An enrollment left "
        "unfinished expires after `enrollment.ttl_s` seconds."
    ),
    response_model=StartEnrollmentResponse,
    responses=error_responses(
        ErrorCode.INVALID_NAME,
        ErrorCode.INVALID_LANGUAGE,
        ErrorCode.PROFILE_EXISTS,
        ErrorCode.STORAGE_UNAVAILABLE,
        ErrorCode.INTERNAL_ERROR,
    ),
)
def start_enrollment(
    body: StartEnrollmentRequest,
    service: Service,
    settings: Annotated[Settings, Depends(get_settings)],
) -> StartEnrollmentResponse:
    """Start an enrollment and assign its questions.

    Args:
        body: Claimed name and language.
        service: Enrollment use case.
        settings: Current settings, read for the number of name takes and the clip length.

    Returns:
        The enrollment identifier, the assigned questions with their texts, the number of
        takes needed and the longest clip accepted.
    """
    started = service.start(body.name, body.language)
    takes = settings.speaker.enrollment_takes
    return StartEnrollmentResponse(
        enrollment_id=started.enrollment_id,
        question_ids=list(started.question_ids),
        questions=[
            AssignedQuestionResponse(id=question.id, text=question.text)
            for question in started.questions
        ],
        min_name_takes=takes.min,
        max_name_takes=takes.max,
        max_clip_s=settings.audio.max_clip_s,
    )


@router.post(
    "/{enrollment_id}/voice",
    summary="Add a recording of the name",
    description=(
        "Uploads one recording of the user saying name and surname. The clip is decoded, its "
        "silence removed and its prosody measured; it is kept only until the voiceprint is "
        "built at the end of the enrollment. With demo mode on, `analysis` is present, with "
        "every value null: a recording of the name is not transcribed or scored here."
    ),
    response_model=NameTakeResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(
        ErrorCode.ENROLLMENT_NOT_FOUND, ErrorCode.TOO_MANY_TAKES, *_CLIP_ERRORS
    ),
)
def add_name_take(
    enrollment_id: EnrollmentId, audio: AudioFile, service: Service
) -> NameTakeResponse:
    """Add one recording of the name and surname.

    Args:
        enrollment_id: Identifier of the enrollment.
        audio: The uploaded clip.
        service: Enrollment use case.

    Returns:
        The number of name recordings accepted so far, with the analysis in demo mode.
    """
    accepted = service.add_name_take(enrollment_id, audio.file.read())
    return NameTakeResponse(name_takes=accepted.name_takes, **analysis_fields(accepted.analysis))


@router.put(
    "/{enrollment_id}/voice/{take}",
    summary="Replace a recording of the name",
    description=(
        "Uploads again a recording of the name already sent, while the enrollment is still in "
        "progress. The new clip goes through the same checks as the first one: if it is "
        "accepted the old one is dropped, if it is refused the old one stays. With demo mode "
        "on, `analysis` is present as for the first recording."
    ),
    response_model=NameTakeResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(
        ErrorCode.ENROLLMENT_NOT_FOUND, ErrorCode.TAKE_NOT_FOUND, *_CLIP_ERRORS
    ),
)
def replace_name_take(
    enrollment_id: EnrollmentId,
    take: Annotated[
        int,
        Path(description="Recording to replace, counted from 1 in the order of sending."),
    ],
    audio: AudioFile,
    service: Service,
) -> NameTakeResponse:
    """Replace one recording of the name and surname.

    Args:
        enrollment_id: Identifier of the enrollment.
        take: Position of the recording, counted from 1.
        audio: The uploaded clip.
        service: Enrollment use case.

    Returns:
        The number of name recordings accepted so far, which a replacement does not change,
        with the analysis in demo mode.
    """
    accepted = service.replace_name_take(enrollment_id, take, audio.file.read())
    return NameTakeResponse(name_takes=accepted.name_takes, **analysis_fields(accepted.analysis))


@router.post(
    "/{enrollment_id}/answers/{question_id}",
    summary="Add a spoken answer",
    description=(
        "Uploads the spoken answer to one assigned question. It is transcribed, normalized and "
        "hashed with a fresh salt, and its voice embedding is encrypted; neither the text nor "
        "the audio is kept. Each question takes one answer. With demo mode on, `analysis` gives "
        "the text heard."
    ),
    response_model=AnswerResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(
        ErrorCode.ENROLLMENT_NOT_FOUND,
        ErrorCode.UNKNOWN_QUESTION,
        ErrorCode.ANSWER_EXISTS,
        ErrorCode.ANSWER_EMPTY,
        *_CLIP_ERRORS,
    ),
)
def add_answer(
    enrollment_id: EnrollmentId,
    question_id: Annotated[
        str, Path(description="One of the `question_ids` returned when the enrollment started.")
    ],
    audio: AudioFile,
    service: Service,
) -> AnswerResponse:
    """Add the spoken answer to an assigned question.

    Args:
        enrollment_id: Identifier of the enrollment.
        question_id: The question answered.
        audio: The uploaded clip.
        service: Enrollment use case.

    Returns:
        The question the answer was recorded for, with the analysis in demo mode.
    """
    analysis = service.add_answer(enrollment_id, question_id, audio.file.read())
    return AnswerResponse(question_id=question_id, **analysis_fields(analysis))


@router.put(
    "/{enrollment_id}/answers/{question_id}",
    summary="Replace a spoken answer",
    description=(
        "Uploads again the spoken answer to a question already answered, while the enrollment "
        "is still in progress. The new clip goes through the same checks as the first one: if "
        "it is accepted the old hash and voice embedding are dropped, if it is refused the old "
        "answer stays. With demo mode on, `analysis` gives the text heard."
    ),
    response_model=AnswerResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(
        ErrorCode.ENROLLMENT_NOT_FOUND,
        ErrorCode.UNKNOWN_QUESTION,
        ErrorCode.ANSWER_NOT_FOUND,
        ErrorCode.ANSWER_EMPTY,
        *_CLIP_ERRORS,
    ),
)
def replace_answer(
    enrollment_id: EnrollmentId,
    question_id: Annotated[str, Path(description="A question already answered.")],
    audio: AudioFile,
    service: Service,
) -> AnswerResponse:
    """Replace the spoken answer to an assigned question.

    Args:
        enrollment_id: Identifier of the enrollment.
        question_id: The question answered again.
        audio: The uploaded clip.
        service: Enrollment use case.

    Returns:
        The question the answer was recorded for, with the analysis in demo mode.
    """
    analysis = service.replace_answer(enrollment_id, question_id, audio.file.read())
    return AnswerResponse(question_id=question_id, **analysis_fields(analysis))


@router.post(
    "/{enrollment_id}/finish",
    status_code=status.HTTP_201_CREATED,
    summary="Finish an enrollment",
    description=(
        "Builds the name voiceprint and the calm prosodic baseline, encrypts them and stores "
        "the profile. Needs at least `min_name_takes` recordings of the name and an "
        "answer to every assigned question. If the voiceprint cannot be built or the storage "
        "fails, the enrollment stays open and the step can be retried."
    ),
    response_model=FinishEnrollmentResponse,
    responses=error_responses(
        ErrorCode.ENROLLMENT_NOT_FOUND,
        ErrorCode.ENROLLMENT_INCOMPLETE,
        ErrorCode.CLIP_INVALID,
        ErrorCode.PROFILE_EXISTS,
        ErrorCode.STORAGE_UNAVAILABLE,
    ),
)
def finish_enrollment(enrollment_id: EnrollmentId, service: Service) -> FinishEnrollmentResponse:
    """Store the profile of a complete enrollment.

    Args:
        enrollment_id: Identifier of the enrollment.
        service: Enrollment use case.

    Returns:
        The identifier of the stored profile.
    """
    return FinishEnrollmentResponse(profile_id=service.finish(enrollment_id))
