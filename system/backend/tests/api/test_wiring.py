"""Tests of the enrollment wiring and of the mapping of its errors."""

import logging
from collections.abc import Callable, Iterator
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from sesame.api.deps import build_container, get_enrollment_service
from sesame.api.errors import ERROR_MAPPINGS, ErrorCode, mapping_for
from sesame.api.main import create_app
from sesame.config import Settings, load_question_pool, load_settings
from sesame.services.enrollment import (
    AnswerExistsError,
    ClipTooShortError,
    DuplicateNameError,
    DuressAnswerExistsError,
    DuressMatchesAnswerError,
    EmptyAnswerError,
    EnrollmentError,
    EnrollmentNotFoundError,
    EnrollmentService,
    IncompleteEnrollmentError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidNameError,
    SilentClipError,
    TooManyTakesError,
    UnknownQuestionError,
)

SECRET_TEXT = "Mario Rossi said pizza"


@pytest.fixture
def settings() -> Settings:
    """Return the default settings, which use the fake profile."""
    return load_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    """Return a client of a started app wired with the fake profile."""
    with TestClient(create_app(lambda: settings)) as started:
        yield started


def _subclasses(kind: type[Exception]) -> set[type[Exception]]:
    """Return a class and all its subclasses, at any depth."""
    found: set[type[Exception]] = {kind}
    for child in kind.__subclasses__():
        found |= _subclasses(child)
    return found


def _raising(error: Exception) -> Callable[[], None]:
    """Return a route handler that raises the given error."""

    def route() -> None:
        raise error

    return route


def _probe(
    enrollment: Annotated[EnrollmentService, Depends(get_enrollment_service)],
) -> dict[str, object]:
    """Report what the enrollment dependency returned."""
    return {"enrollment": isinstance(enrollment, EnrollmentService)}


def test_container_holds_an_enrollment_service(settings: Settings) -> None:
    """The container wires an enrollment service next to the admin service."""
    container = build_container(settings)

    assert isinstance(container.enrollment, EnrollmentService)


def test_enrollment_assigns_questions_from_the_loaded_pool(settings: Settings) -> None:
    """The wired service draws its questions from the pool in the question files."""
    container = build_container(settings)
    pool_ids = {question.id for question in load_question_pool(settings.questions.pool_size)}

    started = container.enrollment.start("Ada Lovelace", "en")

    assert len(started.question_ids) == settings.questions.assigned_per_user
    assert len(set(started.question_ids)) == len(started.question_ids)
    assert set(started.question_ids) <= pool_ids


def test_each_container_gets_its_own_enrollment_service(settings: Settings) -> None:
    """Two containers never share the enrollments in progress."""
    first = build_container(settings)
    second = build_container(settings)
    started = first.enrollment.start("Ada Lovelace", "en")

    assert first.enrollment is not second.enrollment
    with pytest.raises(EnrollmentNotFoundError):
        second.enrollment.cancel(started.enrollment_id)


def test_dependency_returns_the_started_enrollment_service(client: TestClient) -> None:
    """Routes receive the enrollment service built at startup."""
    app = client.app
    assert isinstance(app, FastAPI)
    app.add_api_route("/probe", _probe, methods=["GET"])

    response = client.get("/probe")

    assert response.json() == {"enrollment": True}
    assert isinstance(app.state.container.enrollment, EnrollmentService)


def test_every_enrollment_error_is_mapped() -> None:
    """No enrollment error can end as an unhandled 500, subclasses added later included."""
    for kind in _subclasses(EnrollmentError):
        assert kind in ERROR_MAPPINGS, kind.__name__


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (InvalidNameError(SECRET_TEXT), 422, ErrorCode.INVALID_NAME),
        (InvalidLanguageError(SECRET_TEXT), 422, ErrorCode.INVALID_LANGUAGE),
        (DuplicateNameError(SECRET_TEXT), 409, ErrorCode.PROFILE_EXISTS),
        (EnrollmentNotFoundError(SECRET_TEXT), 404, ErrorCode.ENROLLMENT_NOT_FOUND),
        (InvalidClipError(SECRET_TEXT), 422, ErrorCode.CLIP_INVALID),
        (SilentClipError(SECRET_TEXT), 422, ErrorCode.CLIP_SILENT),
        (ClipTooShortError(SECRET_TEXT), 422, ErrorCode.CLIP_TOO_SHORT),
        (TooManyTakesError(SECRET_TEXT), 409, ErrorCode.TOO_MANY_TAKES),
        (UnknownQuestionError(SECRET_TEXT), 422, ErrorCode.UNKNOWN_QUESTION),
        (AnswerExistsError(SECRET_TEXT), 409, ErrorCode.ANSWER_EXISTS),
        (DuressAnswerExistsError(SECRET_TEXT), 409, ErrorCode.DURESS_ANSWER_EXISTS),
        (EmptyAnswerError(SECRET_TEXT), 422, ErrorCode.ANSWER_EMPTY),
        (DuressMatchesAnswerError(SECRET_TEXT), 422, ErrorCode.DURESS_MATCHES_ANSWER),
        (IncompleteEnrollmentError(SECRET_TEXT), 409, ErrorCode.ENROLLMENT_INCOMPLETE),
        (EnrollmentError(SECRET_TEXT), 400, ErrorCode.ENROLLMENT_REQUEST_FAILED),
    ],
)
def test_enrollment_errors_become_json_without_their_text(
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
    error: EnrollmentError,
    status_code: int,
    code: ErrorCode,
) -> None:
    """Each enrollment error gets its status and code, and its text is neither sent nor logged."""
    app = create_app(lambda: settings)
    app.add_api_route("/boom", _raising(error), methods=["GET"])

    with caplog.at_level(logging.DEBUG), TestClient(app) as client:
        response = client.get("/boom")

    assert response.status_code == status_code
    assert response.json() == {"code": code.value, "message": mapping_for(error).message}
    assert "Mario" not in response.text
    assert "Mario" not in caplog.text
