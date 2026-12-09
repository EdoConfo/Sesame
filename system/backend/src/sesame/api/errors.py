"""Map domain, port and service errors to JSON error responses with stable codes.

Every error the routers let through becomes `{"code": ..., "message": ...}` with an HTTP status
chosen here, so routers never catch errors themselves. The code is stable and meant for the
frontend, which shows its own translated text for it. The message is fixed per code and never
the text of the exception, because that text may contain a name, a transcript or a path.

Errors raised for values the server builds itself (a score, a time, a limit from the
configuration) are server bugs, so they map to `500 internal_error` and never blame the client.

The handlers are global, so a mapping that is right for one endpoint can leak information on
another: `ProfileNotFoundError` becomes `404 profile_not_found`, which suits the admin panel but
would tell a caller during a verification that the claimed name is not enrolled, before the final
decision. The verification service must therefore never let it reach these handlers and must
handle an unknown name itself, so that only the final outcome reveals it.
"""

import logging
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum

from fastapi import FastAPI, Request, status
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from sesame.config import ConfigError
from sesame.domain.challenge import ChallengeError
from sesame.domain.decision import DecisionError
from sesame.domain.decoys import DecoyError
from sesame.domain.lockout import LockoutError
from sesame.domain.models import ModelError
from sesame.domain.name_match import NameMatchError
from sesame.domain.questions import QuestionPoolError
from sesame.domain.scores import ScoreNormalizationError
from sesame.domain.stepup import StepUpError
from sesame.ports.antispoof import SpoofDetectorError
from sesame.ports.audio import AudioDecodeError
from sesame.ports.crypto import DecryptionError
from sesame.ports.prosody import StressDetectorError
from sesame.ports.speaker import SpeakerEncoderError
from sesame.ports.storage import (
    AttemptNotFoundError,
    InvalidStorageArgumentError,
    ProfileExistsError,
    ProfileNotFoundError,
    StorageError,
)
from sesame.services.admin import AdminError, EngineUnavailableError, InvalidThresholdsError
from sesame.services.enrollment import (
    AnswerExistsError,
    ClipTooShortError,
    DuplicateNameError,
    DuressAnswerExistsError,
    DuressMatchesAnswerError,
    EmptyAnswerError,
    EnrollmentError,
    EnrollmentNotFoundError,
    IncompleteEnrollmentError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidNameError,
    SilentClipError,
    TooManyTakesError,
    UnknownQuestionError,
)

logger = logging.getLogger(__name__)


class ErrorCode(StrEnum):
    """Stable codes of the error responses; never rename one, the frontend relies on them."""

    INVALID_INPUT = "invalid_input"
    AUDIO_INVALID = "audio_invalid"
    AUDIO_UNUSABLE = "audio_unusable"
    PROFILE_NOT_FOUND = "profile_not_found"
    PROFILE_EXISTS = "profile_exists"
    ATTEMPT_NOT_FOUND = "attempt_not_found"
    STORAGE_UNAVAILABLE = "storage_unavailable"
    DECRYPTION_FAILED = "decryption_failed"
    INVALID_THRESHOLDS = "invalid_thresholds"
    ENGINE_UNAVAILABLE = "engine_unavailable"
    ADMIN_REQUEST_FAILED = "admin_request_failed"
    INVALID_NAME = "invalid_name"
    INVALID_LANGUAGE = "invalid_language"
    ENROLLMENT_NOT_FOUND = "enrollment_not_found"
    CLIP_INVALID = "clip_invalid"
    CLIP_SILENT = "clip_silent"
    CLIP_TOO_SHORT = "clip_too_short"
    TOO_MANY_TAKES = "too_many_takes"
    UNKNOWN_QUESTION = "unknown_question"
    ANSWER_EXISTS = "answer_exists"
    DURESS_ANSWER_EXISTS = "duress_answer_exists"
    ANSWER_EMPTY = "answer_empty"
    DURESS_MATCHES_ANSWER = "duress_matches_answer"
    ENROLLMENT_INCOMPLETE = "enrollment_incomplete"
    ENROLLMENT_REQUEST_FAILED = "enrollment_request_failed"
    CONFIGURATION_ERROR = "configuration_error"
    INTERNAL_ERROR = "internal_error"


class ErrorResponse(BaseModel):
    """Body of every error response of the API."""

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "code": "profile_not_found",
                "message": "No enrolled user has this identifier.",
            }
        }
    )

    code: ErrorCode = Field(description="Stable machine-readable error code.")
    message: str = Field(description="Short English description of the error.")


@dataclass(frozen=True)
class ErrorMapping:
    """HTTP status and body returned for one kind of error.

    Attributes:
        status_code: HTTP status of the response.
        code: Stable error code.
        message: Fixed English message, safe to show and to log.
    """

    status_code: int
    code: ErrorCode
    message: str


_INVALID_INPUT = ErrorMapping(
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    ErrorCode.INVALID_INPUT,
    "The request holds an invalid value.",
)
_AUDIO_UNUSABLE = ErrorMapping(
    status.HTTP_422_UNPROCESSABLE_CONTENT,
    ErrorCode.AUDIO_UNUSABLE,
    "The audio clip cannot be analysed.",
)
_INTERNAL_ERROR = ErrorMapping(
    status.HTTP_500_INTERNAL_SERVER_ERROR,
    ErrorCode.INTERNAL_ERROR,
    "The server could not complete the request.",
)
_PROFILE_EXISTS = ErrorMapping(
    status.HTTP_409_CONFLICT,
    ErrorCode.PROFILE_EXISTS,
    "A user with this name is already enrolled.",
)

# Starlette picks the handler of the closest class in the exception's hierarchy, so a subclass
# listed here wins over its base class whatever the order.
ERROR_MAPPINGS: Mapping[type[Exception], ErrorMapping] = {
    # Model values can be built from what the client sent, so the client is told.
    ModelError: _INVALID_INPUT,
    # The other domain rules only receive values the server builds (scores, times, limits from
    # the configuration, the question pool): a failure there is a server bug, and a 422 would
    # also hand an intermediate failure back during a verification.
    ChallengeError: _INTERNAL_ERROR,
    DecisionError: _INTERNAL_ERROR,
    DecoyError: _INTERNAL_ERROR,
    LockoutError: _INTERNAL_ERROR,
    NameMatchError: _INTERNAL_ERROR,
    QuestionPoolError: _INTERNAL_ERROR,
    ScoreNormalizationError: _INTERNAL_ERROR,
    StepUpError: _INTERNAL_ERROR,
    # Audio processing.
    AudioDecodeError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.AUDIO_INVALID,
        "The uploaded file is not a readable audio clip.",
    ),
    SpeakerEncoderError: _AUDIO_UNUSABLE,
    SpoofDetectorError: _AUDIO_UNUSABLE,
    StressDetectorError: _AUDIO_UNUSABLE,
    # Storage.
    ProfileNotFoundError: ErrorMapping(
        status.HTTP_404_NOT_FOUND,
        ErrorCode.PROFILE_NOT_FOUND,
        "No enrolled user has this identifier.",
    ),
    ProfileExistsError: _PROFILE_EXISTS,
    AttemptNotFoundError: ErrorMapping(
        status.HTTP_404_NOT_FOUND,
        ErrorCode.ATTEMPT_NOT_FOUND,
        "No verification attempt has this identifier.",
    ),
    InvalidStorageArgumentError: _INVALID_INPUT,
    StorageError: ErrorMapping(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        ErrorCode.STORAGE_UNAVAILABLE,
        "The profile storage cannot be reached.",
    ),
    # Crypto.
    DecryptionError: ErrorMapping(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        ErrorCode.DECRYPTION_FAILED,
        "Stored data cannot be decrypted with the current key.",
    ),
    # Admin service.
    InvalidThresholdsError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.INVALID_THRESHOLDS,
        "Thresholds must be finite and t_low must not exceed t_high.",
    ),
    EngineUnavailableError: ErrorMapping(
        status.HTTP_409_CONFLICT,
        ErrorCode.ENGINE_UNAVAILABLE,
        "This Whisper engine cannot run on this machine.",
    ),
    AdminError: ErrorMapping(
        status.HTTP_400_BAD_REQUEST,
        ErrorCode.ADMIN_REQUEST_FAILED,
        "The admin request cannot be carried out.",
    ),
    # Enrollment service. A duplicate name is the same conflict as in the profile store, so the
    # frontend handles one code whichever layer noticed it.
    InvalidNameError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.INVALID_NAME,
        "The name is empty once normalized.",
    ),
    InvalidLanguageError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.INVALID_LANGUAGE,
        "The language is not supported.",
    ),
    DuplicateNameError: _PROFILE_EXISTS,
    EnrollmentNotFoundError: ErrorMapping(
        status.HTTP_404_NOT_FOUND,
        ErrorCode.ENROLLMENT_NOT_FOUND,
        "No enrollment in progress has this identifier.",
    ),
    InvalidClipError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.CLIP_INVALID,
        "The clip is unreadable, too long or cannot be analysed.",
    ),
    SilentClipError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.CLIP_SILENT,
        "No speech was found in the clip.",
    ),
    ClipTooShortError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.CLIP_TOO_SHORT,
        "The clip holds too little speech.",
    ),
    TooManyTakesError: ErrorMapping(
        status.HTTP_409_CONFLICT,
        ErrorCode.TOO_MANY_TAKES,
        "The maximum number of name takes was already reached.",
    ),
    UnknownQuestionError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.UNKNOWN_QUESTION,
        "This question was not assigned to the enrollment.",
    ),
    AnswerExistsError: ErrorMapping(
        status.HTTP_409_CONFLICT,
        ErrorCode.ANSWER_EXISTS,
        "This question already has an answer of this kind.",
    ),
    DuressAnswerExistsError: ErrorMapping(
        status.HTTP_409_CONFLICT,
        ErrorCode.DURESS_ANSWER_EXISTS,
        "A duress answer was already given.",
    ),
    EmptyAnswerError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.ANSWER_EMPTY,
        "No words were recognized in the answer.",
    ),
    DuressMatchesAnswerError: ErrorMapping(
        status.HTTP_422_UNPROCESSABLE_CONTENT,
        ErrorCode.DURESS_MATCHES_ANSWER,
        "The duress answer must differ from the regular answer.",
    ),
    IncompleteEnrollmentError: ErrorMapping(
        status.HTTP_409_CONFLICT,
        ErrorCode.ENROLLMENT_INCOMPLETE,
        "The enrollment lacks name takes or answers.",
    ),
    EnrollmentError: ErrorMapping(
        status.HTTP_400_BAD_REQUEST,
        ErrorCode.ENROLLMENT_REQUEST_FAILED,
        "The enrollment request cannot be carried out.",
    ),
    # Configuration.
    ConfigError: ErrorMapping(
        status.HTTP_500_INTERNAL_SERVER_ERROR,
        ErrorCode.CONFIGURATION_ERROR,
        "The server configuration is invalid.",
    ),
}


class UnmappedErrorError(Exception):
    """Raised when an error handler receives an error type that has no mapping."""


def mapping_for(error: Exception) -> ErrorMapping:
    """Find the mapping of an error, walking up its class hierarchy.

    Args:
        error: The error raised while handling a request.

    Returns:
        The mapping of the closest mapped class.

    Raises:
        UnmappedErrorError: If no class in the hierarchy of the error is mapped.
    """
    for kind in type(error).__mro__:
        if kind in ERROR_MAPPINGS:
            return ERROR_MAPPINGS[kind]
    raise UnmappedErrorError(f"No error mapping for {type(error).__name__}.")


def error_response(mapping: ErrorMapping) -> JSONResponse:
    """Build the JSON response of a mapping.

    Args:
        mapping: Status, code and message to return.

    Returns:
        The response with an `ErrorResponse` body.
    """
    body = ErrorResponse(code=mapping.code, message=mapping.message)
    return JSONResponse(status_code=mapping.status_code, content=body.model_dump(mode="json"))


async def handle_error(request: Request, error: Exception) -> JSONResponse:
    """Turn a mapped error into its JSON response.

    Args:
        request: The request that failed.
        error: The error raised by a router or a service.

    Returns:
        The error response.
    """
    mapping = mapping_for(error)
    # Log the type and the code only: the text of the error may hold personal data.
    logger.warning(
        "%s %s failed with %s (%s).",
        request.method,
        request.url.path,
        type(error).__name__,
        mapping.code,
    )
    return error_response(mapping)


def register_error_handlers(app: FastAPI) -> None:
    """Install the handler of every mapped error on the app.

    Args:
        app: The FastAPI app.
    """
    for kind in ERROR_MAPPINGS:
        app.add_exception_handler(kind, handle_error)


def error_responses(*codes: ErrorCode) -> dict[int | str, dict[str, object]]:
    """Describe the error responses of an endpoint for the OpenAPI schema.

    Args:
        codes: Error codes the endpoint can return.

    Returns:
        The `responses` argument of a FastAPI route, one entry per HTTP status.
    """
    by_status: dict[int, list[ErrorMapping]] = {}
    for mapping in ERROR_MAPPINGS.values():
        if mapping.code in codes and mapping not in by_status.get(mapping.status_code, []):
            by_status.setdefault(mapping.status_code, []).append(mapping)
    return {
        status_code: {
            "model": ErrorResponse,
            "description": " ".join(f"`{mapping.code}`: {mapping.message}" for mapping in mappings),
        }
        for status_code, mappings in sorted(by_status.items())
    }
