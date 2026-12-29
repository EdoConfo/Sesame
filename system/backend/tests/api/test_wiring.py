"""Tests of the enrollment and verification wiring and of the mapping of their errors."""

import logging
import random
from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from sesame.api.deps import (
    VerificationServiceHolder,
    allow_duplicate_openmp,
    build_container,
    build_verification_service,
    get_enrollment_service,
    get_verification_service,
)
from sesame.api.errors import ERROR_MAPPINGS, ErrorCode, mapping_for
from sesame.api.main import create_app
from sesame.config import Settings, load_question_pool, load_settings
from sesame.services.enrollment import (
    AnswerExistsError,
    AnswerNotFoundError,
    ClipTooShortError,
    DuplicateNameError,
    EmptyAnswerError,
    EnrollmentError,
    EnrollmentNotFoundError,
    EnrollmentService,
    IncompleteEnrollmentError,
    InvalidClipError,
    InvalidLanguageError,
    InvalidNameError,
    SilentClipError,
    TakeNotFoundError,
    TooManyTakesError,
    UnknownQuestionError,
)
from sesame.services.verification import (
    AnswerNotRecognizedError,
    DecisionNotTakenError,
    DigitsAlreadySubmittedError,
    DigitsNotRecognizedError,
    InvalidLabelError,
    InvalidPoolError,
    LabelingDisabledError,
    NameAlreadySubmittedError,
    NameLockedError,
    NameNotRecognizedError,
    NameNotSubmittedError,
    NoChallengePendingError,
    NoQuestionPendingError,
    QuestionsNotDoneError,
    SessionExpiredError,
    SessionNotFoundError,
    SessionRepository,
    VerificationError,
    VerificationService,
)
from sesame.services.verification import ClipTooShortError as VerificationClipTooShortError
from sesame.services.verification import InvalidClipError as VerificationInvalidClipError
from sesame.services.verification import InvalidLanguageError as VerificationInvalidLanguageError
from sesame.services.verification import SilentClipError as VerificationSilentClipError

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


def _verification_probe(
    verification: Annotated[VerificationService, Depends(get_verification_service)],
) -> dict[str, object]:
    """Open a session with the verification dependency and report what it returned."""
    return {"session_id": verification.start("en")}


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
        (AnswerNotFoundError(SECRET_TEXT), 404, ErrorCode.ANSWER_NOT_FOUND),
        (TakeNotFoundError(SECRET_TEXT), 404, ErrorCode.TAKE_NOT_FOUND),
        (EmptyAnswerError(SECRET_TEXT), 422, ErrorCode.ANSWER_EMPTY),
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


def test_container_holds_a_verification_service(settings: Settings) -> None:
    """The container wires a verification service that opens sessions with the loaded pool."""
    container = build_container(settings)

    session_id = container.verification.start("en")

    assert isinstance(container.verification, VerificationService)
    assert container.verification.session(session_id).language == "en"


def test_verification_service_is_kept_while_settings_do_not_change(settings: Settings) -> None:
    """Without a runtime change the same service is reused, not rebuilt at every request."""
    container = build_container(settings)

    assert container.verification is container.verification


def test_verification_service_follows_runtime_changes(settings: Settings) -> None:
    """A change made in the admin service rebuilds the service, keeping the open sessions."""
    container = build_container(settings)
    before = container.verification
    session_id = before.start("en")

    container.admin.set_demo_mode(not settings.demo_mode)
    after = container.verification

    assert after is not before
    assert after.session(session_id).id == session_id


def test_holder_builds_on_the_settings_of_the_admin_service(settings: Settings) -> None:
    """Each service is built on the settings the admin service holds at that moment."""
    container = build_container(settings)
    pool = load_question_pool(settings.questions.pool_size)
    sessions = SessionRepository()
    used: list[Settings] = []

    def build(current: Settings) -> VerificationService:
        used.append(current)
        return build_verification_service(
            current, container.adapters, pool, sessions, random.Random(0)
        )

    holder = VerificationServiceHolder(build, container.admin)
    container.admin.set_demo_mode(not settings.demo_mode)
    holder.current()
    holder.current()

    assert [current.demo_mode for current in used] == [settings.demo_mode, not settings.demo_mode]
    assert used[-1] is container.admin.settings


def test_each_container_gets_its_own_verification_sessions(settings: Settings) -> None:
    """Two containers never share the verification sessions in progress."""
    first = build_container(settings)
    second = build_container(settings)
    session_id = first.verification.start("en")

    with pytest.raises(SessionNotFoundError):
        second.verification.session(session_id)


def test_dependency_returns_the_started_verification_service(client: TestClient) -> None:
    """Routes receive the verification service of the started app, with its sessions."""
    app = client.app
    assert isinstance(app, FastAPI)
    app.add_api_route("/probe", _verification_probe, methods=["GET"])

    session_id = client.get("/probe").json()["session_id"]

    assert app.state.container.verification.session(session_id).id == session_id


def test_every_verification_error_is_mapped() -> None:
    """No verification error can end as an unhandled 500, subclasses added later included."""
    for kind in _subclasses(VerificationError):
        assert kind in ERROR_MAPPINGS, kind.__name__


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (VerificationInvalidLanguageError(SECRET_TEXT), 422, ErrorCode.INVALID_LANGUAGE),
        (InvalidPoolError(SECRET_TEXT), 500, ErrorCode.CONFIGURATION_ERROR),
        (SessionNotFoundError(SECRET_TEXT), 404, ErrorCode.SESSION_NOT_FOUND),
        (SessionExpiredError(SECRET_TEXT), 410, ErrorCode.SESSION_EXPIRED),
        (NameAlreadySubmittedError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (NameNotSubmittedError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (NoQuestionPendingError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (QuestionsNotDoneError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (NoChallengePendingError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (DigitsAlreadySubmittedError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (VerificationInvalidClipError(SECRET_TEXT), 422, ErrorCode.CLIP_INVALID),
        (VerificationSilentClipError(SECRET_TEXT), 422, ErrorCode.CLIP_SILENT),
        (VerificationClipTooShortError(SECRET_TEXT), 422, ErrorCode.CLIP_TOO_SHORT),
        (NameNotRecognizedError(SECRET_TEXT), 422, ErrorCode.NAME_NOT_RECOGNIZED),
        (AnswerNotRecognizedError(SECRET_TEXT), 422, ErrorCode.ANSWER_NOT_RECOGNIZED),
        (DigitsNotRecognizedError(SECRET_TEXT), 422, ErrorCode.DIGITS_NOT_RECOGNIZED),
        (LabelingDisabledError(SECRET_TEXT), 404, ErrorCode.SESSION_NOT_FOUND),
        (InvalidLabelError(SECRET_TEXT), 422, ErrorCode.INVALID_INPUT),
        (DecisionNotTakenError(SECRET_TEXT), 409, ErrorCode.STEP_OUT_OF_ORDER),
        (VerificationError(SECRET_TEXT), 400, ErrorCode.VERIFICATION_REQUEST_FAILED),
    ],
)
def test_verification_errors_become_json_without_their_text(
    settings: Settings,
    caplog: pytest.LogCaptureFixture,
    error: VerificationError,
    status_code: int,
    code: ErrorCode,
) -> None:
    """Each verification error gets its status and code, and its text is neither sent nor logged."""
    app = create_app(lambda: settings)
    app.add_api_route("/boom", _raising(error), methods=["GET"])

    with caplog.at_level(logging.DEBUG), TestClient(app) as client:
        response = client.get("/boom")

    assert response.status_code == status_code
    assert response.json() == {"code": code.value, "message": mapping_for(error).message}
    assert "Mario" not in response.text
    assert "Mario" not in caplog.text


def test_disabled_labelling_answers_like_an_unknown_session(settings: Settings) -> None:
    """Outside demo mode a label request gets the very response of a missing session."""
    app = create_app(lambda: settings)
    app.add_api_route("/disabled", _raising(LabelingDisabledError()), methods=["GET"])
    app.add_api_route("/missing", _raising(SessionNotFoundError()), methods=["GET"])

    with TestClient(app) as client:
        disabled = client.get("/disabled")
        missing = client.get("/missing")

    assert disabled.status_code == missing.status_code == 404
    assert disabled.json() == missing.json()


def test_name_lock_response_is_the_same_for_every_locked_name(settings: Settings) -> None:
    """The end of the lock is never sent, so two locked names get identical responses."""
    app = create_app(lambda: settings)
    early = datetime(2026, 1, 1, 12, 0, tzinfo=UTC)
    late = datetime(2026, 1, 2, 18, 30, tzinfo=UTC)
    app.add_api_route("/early", _raising(NameLockedError(early)), methods=["GET"])
    app.add_api_route("/late", _raising(NameLockedError(late)), methods=["GET"])

    with TestClient(app) as client:
        first = client.get("/early")
        second = client.get("/late")

    assert first.status_code == second.status_code == 423
    assert first.json() == second.json()
    assert first.json()["code"] == ErrorCode.NAME_LOCKED.value
    assert "2026" not in first.text


def _pretend_platform(monkeypatch: pytest.MonkeyPatch, system: str, machine: str) -> None:
    """Make the wiring see the given operating system and processor."""
    monkeypatch.setattr("sesame.api.deps.platform.system", lambda: system)
    monkeypatch.setattr("sesame.api.deps.platform.machine", lambda: machine)


def test_duplicate_openmp_is_allowed_on_intel_macs(monkeypatch: pytest.MonkeyPatch) -> None:
    """On an Intel Mac, the duplicate OpenMP runtime is allowed before any model loads."""
    _pretend_platform(monkeypatch, "Darwin", "x86_64")
    environ: dict[str, str] = {}

    assert allow_duplicate_openmp(environ)
    assert environ == {"KMP_DUPLICATE_LIB_OK": "TRUE"}


def test_duplicate_openmp_keeps_a_value_set_by_hand(monkeypatch: pytest.MonkeyPatch) -> None:
    """A value already in the environment is never overwritten."""
    _pretend_platform(monkeypatch, "Darwin", "x86_64")
    environ = {"KMP_DUPLICATE_LIB_OK": "FALSE"}

    assert not allow_duplicate_openmp(environ)
    assert environ == {"KMP_DUPLICATE_LIB_OK": "FALSE"}


@pytest.mark.parametrize(
    ("system", "machine"),
    [("Darwin", "arm64"), ("Windows", "AMD64"), ("Linux", "x86_64")],
)
def test_duplicate_openmp_is_left_alone_elsewhere(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str
) -> None:
    """Windows, Apple Silicon and Linux keep their environment unchanged."""
    _pretend_platform(monkeypatch, system, machine)
    environ: dict[str, str] = {}

    assert not allow_duplicate_openmp(environ)
    assert environ == {}
