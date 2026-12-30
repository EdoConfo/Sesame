"""Verification endpoints: session, spoken name, questions, digit challenge and decision.

Each endpoint passes the request to `VerificationService` and turns its result into a response
model; the service errors become JSON error responses in `api/errors.py`. The service decides
what is revealed: the name and answer steps return only an acknowledgement, and the outcome
comes back only from the digits step. The handlers are plain functions, so FastAPI runs them in
its thread pool: decoding, embedding and transcribing a clip take long enough to block the event
loop otherwise.

With demo mode on, the service gives the analysis of every clip, returned in the `analysis` field of
its step, and fills the details behind the decision, which the digits step returns in its `demo`
field; with demo mode off both fields are left out of the responses, so nothing but the outcome is
ever revealed. Also only in demo mode, the operator can label the attempt
with who was really speaking once the decision is taken; outside demo mode the label step answers
as for an unknown session.
"""

from typing import Annotated

from fastapi import APIRouter, Depends, File, Path, UploadFile, status

from sesame.api.deps import get_settings, get_verification_service
from sesame.api.errors import ErrorCode, error_responses
from sesame.api.schemas.analysis import analysis_fields
from sesame.api.schemas.verification import (
    ChallengeResponse,
    ClipReceivedResponse,
    DemoDetails,
    LabelRequest,
    LabelResponse,
    QuestionResponse,
    StartSessionRequest,
    StartSessionResponse,
    VerificationResultResponse,
)
from sesame.config import Settings
from sesame.services.verification import Details, VerificationService

router = APIRouter(prefix="/sessions")

Service = Annotated[VerificationService, Depends(get_verification_service)]
CurrentSettings = Annotated[Settings, Depends(get_settings)]
SessionId = Annotated[str, Path(description="Identifier returned by `POST /sessions`.")]
AudioFile = Annotated[
    UploadFile,
    File(
        description=(
            "Recorded clip, at most `audio.max_clip_s` seconds long: WAV with the fake profile; "
            "WAV, FLAC, Ogg or MP3, plus WebM when ffmpeg is installed, with the real one."
        )
    ),
]

# Every step after the start looks the session up and checks that it comes in order.
_SESSION_ERRORS = (
    ErrorCode.SESSION_NOT_FOUND,
    ErrorCode.SESSION_EXPIRED,
    ErrorCode.STEP_OUT_OF_ORDER,
)
# Every clip is checked the same way before it is used, so the clip endpoints share these codes.
_CLIP_ERRORS = (ErrorCode.CLIP_INVALID, ErrorCode.CLIP_SILENT, ErrorCode.CLIP_TOO_SHORT)


@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    summary="Start a verification",
    description=(
        "Opens a verification session in the language the user enrolled in. Use the returned "
        "`session_id` in the next steps, in this order: upload the spoken name, then ask for "
        "each question and upload its answer until `done` is true, then ask for the digit "
        "challenge and upload the spoken digits, which returns the decision. The session "
        "expires `expires_in_s` seconds after it starts."
    ),
    response_model=StartSessionResponse,
    responses=error_responses(ErrorCode.INVALID_LANGUAGE),
)
def start_session(
    body: StartSessionRequest, service: Service, settings: CurrentSettings
) -> StartSessionResponse:
    """Open a verification session.

    Args:
        body: Language of the session.
        service: Verification use case.
        settings: Current settings, read for the time limit of the session and the clip length.

    Returns:
        The session identifier, its time limit and the longest clip accepted.
    """
    session_id = service.start(body.language)
    return StartSessionResponse(
        session_id=session_id,
        expires_in_s=settings.verification.session_ttl_s,
        max_clip_s=settings.audio.max_clip_s,
    )


@router.post(
    "/{session_id}/name",
    summary="Say the name",
    description=(
        "Uploads the user saying name and surname, which claims the identity. The clip is "
        "checked, its voice scored and its prosody measured, and the questions of the session "
        "are chosen; the response is the same whether or not the name is enrolled and however "
        "well the voice matches. A name locked after repeated failures is refused with "
        "`name_locked`, enrolled or not. Can be sent once per session; if no name is "
        "recognized, say it again. With demo mode on, `analysis` gives the text heard and the "
        "scores of the clip; `voice` is null when the name is not enrolled."
    ),
    response_model=ClipReceivedResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(
        *_SESSION_ERRORS,
        *_CLIP_ERRORS,
        ErrorCode.NAME_NOT_RECOGNIZED,
        ErrorCode.NAME_LOCKED,
        ErrorCode.STORAGE_UNAVAILABLE,
    ),
)
def submit_name(session_id: SessionId, audio: AudioFile, service: Service) -> ClipReceivedResponse:
    """Receive the spoken name and surname.

    Args:
        session_id: Identifier of the session.
        audio: The uploaded clip.
        service: Verification use case.

    Returns:
        An acknowledgement that reveals nothing about the claim, with the analysis in demo mode.
    """
    analysis = service.submit_name(session_id, audio.file.read())
    return ClipReceivedResponse(session_id=session_id, step="name", **analysis_fields(analysis))


@router.get(
    "/{session_id}/question",
    summary="Get the next question",
    description=(
        "Returns the next personal question to answer aloud and starts its time limit, or "
        "`done` once every question is answered. Asking again before answering returns the "
        "same question with the time limit unchanged. Available after the name step."
    ),
    response_model=QuestionResponse,
    responses=error_responses(*_SESSION_ERRORS),
)
def next_question(
    session_id: SessionId, service: Service, settings: CurrentSettings
) -> QuestionResponse:
    """Serve the next question of the session.

    Args:
        session_id: Identifier of the session.
        service: Verification use case.
        settings: Current settings, read for the time limit of an answer.

    Returns:
        The text of the question, or none when every question is answered.
    """
    question = service.next_question(session_id)
    return QuestionResponse(
        question=question,
        done=question is None,
        answer_timeout_s=settings.questions.answer_timeout_s,
    )


@router.post(
    "/{session_id}/answer",
    summary="Answer the question",
    description=(
        "Uploads the spoken answer to the question served last. It is transcribed, checked "
        "against the stored answer and scored for voice and stress; neither the text nor the "
        "audio is kept, and the response does not say whether the answer was right. An answer "
        "after the time limit counts as wrong. If the clip is unusable or no words are "
        "recognized, the question keeps waiting and can be answered again in time. With demo "
        "mode on, `analysis` gives the text heard, the scores of the clip and whether the "
        "answer was right; a wrong answer and an answer to a decoy look the same."
    ),
    response_model=ClipReceivedResponse,
    # An analysis the service did not give is left out rather than sent as null, so that outside
    # demo mode the reply does not even show that it exists.
    response_model_exclude_unset=True,
    responses=error_responses(*_SESSION_ERRORS, *_CLIP_ERRORS, ErrorCode.ANSWER_NOT_RECOGNIZED),
)
def submit_answer(
    session_id: SessionId, audio: AudioFile, service: Service
) -> ClipReceivedResponse:
    """Receive the spoken answer to the pending question.

    Args:
        session_id: Identifier of the session.
        audio: The uploaded clip.
        service: Verification use case.

    Returns:
        An acknowledgement that reveals nothing about the answer, with the analysis in demo mode.
    """
    analysis = service.submit_answer(session_id, audio.file.read())
    return ClipReceivedResponse(session_id=session_id, step="answer", **analysis_fields(analysis))


@router.get(
    "/{session_id}/challenge",
    summary="Get the digit challenge",
    description=(
        "Returns the one-time digit sequence to repeat aloud and starts its time limit. The "
        "digits are drawn once per session with a secure random source: asking again returns "
        "the same digits with the time limit unchanged. Available once every question is "
        "answered."
    ),
    response_model=ChallengeResponse,
    responses=error_responses(*_SESSION_ERRORS),
)
def challenge(
    session_id: SessionId, service: Service, settings: CurrentSettings
) -> ChallengeResponse:
    """Issue the digit challenge of the session.

    Args:
        session_id: Identifier of the session.
        service: Verification use case.
        settings: Current settings, read for the time limit of the challenge.

    Returns:
        The digits to repeat and the time allowed.
    """
    return ChallengeResponse(
        digits=service.challenge(session_id), timeout_s=settings.challenge.timeout_s
    )


@router.post(
    "/{session_id}/digits",
    summary="Repeat the digits and get the decision",
    description=(
        "Uploads the spoken digits, checks them against the challenge and takes the single "
        "final decision from the whole session: voice, answers, digits, anti-spoofing and "
        "stress. The challenge is used up whatever the result. `alarm` grants access with a "
        "silent alarm and must be shown to the user exactly as `accept`. If the clip is "
        "unusable or no digits are recognized, the challenge keeps waiting and the digits can "
        "be repeated in time. With demo mode on, `demo` carries the scores, thresholds and "
        "checks of every step behind the decision and `analysis` the text heard and the scores "
        "of this clip; both are left out otherwise."
    ),
    response_model=VerificationResultResponse,
    # Leave out the `demo` and `analysis` fields rather than sending them as null, so that a
    # client cannot even tell from the shape of the response whether demo mode exists. Only
    # unset fields are left out: the nulls inside an analysis say what the step did not compute.
    response_model_exclude_unset=True,
    responses=error_responses(
        *_SESSION_ERRORS,
        *_CLIP_ERRORS,
        ErrorCode.DIGITS_NOT_RECOGNIZED,
        ErrorCode.STORAGE_UNAVAILABLE,
    ),
)
def submit_digits(
    session_id: SessionId, audio: AudioFile, service: Service
) -> VerificationResultResponse:
    """Receive the spoken digits and return the final decision.

    Args:
        session_id: Identifier of the session.
        audio: The uploaded clip.
        service: Verification use case.

    Returns:
        The outcome of the verification, with the details behind it in demo mode.
    """
    result = service.submit_digits(session_id, audio.file.read())
    body: dict[str, object] = {"outcome": result.outcome.value, **analysis_fields(result.analysis)}
    demo = _demo(result.details)
    if demo is not None:
        body["demo"] = demo
    return VerificationResultResponse.model_validate(body)


@router.post(
    "/{session_id}/label",
    summary="Label who was speaking (demo mode)",
    description=(
        "Stores on the attempt of the session who was really speaking, so that FAR, FRR and "
        "EER can be computed from live accesses: `genuine` when the claimed person was "
        "speaking, otherwise the kind of attack. Available only in demo mode and only after "
        "the digits step has returned the decision, while the session lasts; sending it again "
        "replaces the label. With demo mode off it answers `session_not_found` for every "
        "session, so that it reveals nothing. Before the decision it answers "
        "`step_out_of_order`."
    ),
    response_model=LabelResponse,
    responses=error_responses(
        ErrorCode.SESSION_NOT_FOUND,
        ErrorCode.SESSION_EXPIRED,
        ErrorCode.STEP_OUT_OF_ORDER,
        ErrorCode.INVALID_INPUT,
        ErrorCode.ATTEMPT_NOT_FOUND,
        ErrorCode.STORAGE_UNAVAILABLE,
    ),
)
def label(session_id: SessionId, body: LabelRequest, service: Service) -> LabelResponse:
    """Label the attempt of a decided session with who was really speaking.

    Args:
        session_id: Identifier of the session.
        body: The ground truth of the attempt.
        service: Verification use case.

    Returns:
        The session and the label stored on its attempt.
    """
    service.label(session_id, body.true_label)
    return LabelResponse(session_id=session_id, true_label=body.true_label)


def _demo(details: Details | None) -> DemoDetails | None:
    """Turn the details of a decision into their response model.

    Args:
        details: The details the service filled, which it does only in demo mode.

    Returns:
        The details to return, or None when the service gave none.
    """
    if details is None:
        return None
    return DemoDetails(
        voice=details.voice,
        answers_ok=details.answers_ok,
        answers_asked=details.answers_asked,
        duress=details.duress,
        digits_ok=details.digits_ok,
        spoof=details.spoof,
        stress=details.stress,
        fused=details.fused,
        t_final=details.t_final,
        t_voice=details.t_voice,
        spoof_threshold=details.spoof_threshold,
        stress_threshold=details.stress_threshold,
    )
