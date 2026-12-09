"""Tests of the FastAPI app, its dependency wiring and its error handlers."""

import logging
from collections.abc import Callable, Iterator
from dataclasses import replace
from typing import Annotated

import pytest
from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.api import deps
from sesame.api.deps import (
    ContainerMissingError,
    WiringError,
    available_engines,
    build_container,
    get_admin_service,
    get_settings,
)
from sesame.api.errors import ERROR_MAPPINGS, ErrorCode, error_responses
from sesame.api.main import API_TITLE, API_VERSION, OPENAPI_TAGS, create_app
from sesame.config import Settings, load_settings
from sesame.domain.models import ModelError
from sesame.domain.stepup import StepUpError
from sesame.ports.storage import ProfileNotFoundError, StorageError
from sesame.services.admin import AdminService, EngineUnavailableError, InvalidThresholdsError

ERROR_MAPPINGS_BY_CODE: dict[ErrorCode, str] = {
    mapping.code: mapping.message for mapping in ERROR_MAPPINGS.values()
}


@pytest.fixture
def settings() -> Settings:
    """Return the default settings, which use the fake profile."""
    return load_settings()


@pytest.fixture
def client(settings: Settings) -> Iterator[TestClient]:
    """Return a client of a started app wired with the fake profile."""
    with TestClient(create_app(lambda: settings)) as started:
        yield started


def _raising(error: Exception) -> Callable[[], None]:
    """Return a route handler that raises the given error."""

    def route() -> None:
        raise error

    return route


def _client_raising(settings: Settings, error: Exception) -> TestClient:
    """Return a client of an app whose `/boom` route raises the given error."""
    app: FastAPI = create_app(lambda: settings)
    app.add_api_route("/boom", _raising(error), methods=["GET"])
    return TestClient(app)


def test_health_reports_ok_version_and_profile(client: TestClient) -> None:
    """GET /health answers ok with the package version and the fake profile."""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": API_VERSION, "profile": "fake"}


@pytest.mark.parametrize("path", ["/docs", "/redoc"])
def test_documentation_pages_are_served(client: TestClient, path: str) -> None:
    """Swagger UI and ReDoc are served as HTML pages."""
    response = client.get(path)

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]


def test_openapi_has_title_version_and_tag_descriptions(client: TestClient) -> None:
    """The OpenAPI schema carries the title, the version and a description for every tag."""
    schema = client.get("/openapi.json").json()

    assert schema["info"]["title"] == API_TITLE
    assert schema["info"]["version"] == API_VERSION
    assert schema["tags"] == OPENAPI_TAGS
    assert all(tag["description"] for tag in schema["tags"])
    assert schema["paths"]["/health"]["get"]["tags"] == ["health"]


def test_openapi_is_built_without_starting_the_app() -> None:
    """The schema can be exported without loading settings or building adapters."""
    schema = create_app(load_settings).openapi()

    assert "/health" in schema["paths"]


def test_fake_profile_uses_fakes_and_memory_stores(settings: Settings) -> None:
    """The fake profile wires the fake adapters, the in-memory stores and the admin service."""
    container = build_container(settings)

    assert isinstance(container.adapters.profiles, MemoryProfileStore)
    assert isinstance(container.adapters.attempts, MemoryAttemptStore)
    assert type(container.adapters.encoder).__name__.startswith("Fake")
    assert type(container.adapters.transcriber).__name__.startswith("Fake")
    assert container.admin.settings is settings
    assert tuple(container.admin.available_engines()) == tuple(sorted(available_engines()))


def test_each_container_gets_its_own_empty_stores(settings: Settings) -> None:
    """Two containers never share state, so tests stay independent."""
    first = build_container(settings)
    second = build_container(settings)

    assert first.adapters.profiles is not second.adapters.profiles
    assert list(first.adapters.profiles.list_profiles()) == []


def test_real_profile_is_refused_until_wired(settings: Settings) -> None:
    """The real profile fails with a clear wiring error until its adapters exist."""
    with pytest.raises(WiringError):
        build_container(replace(settings, profile="real"))


def test_faster_whisper_is_always_available() -> None:
    """faster-whisper is offered on every platform."""
    assert "faster_whisper" in available_engines()


def test_mlx_whisper_only_on_apple_silicon(monkeypatch: pytest.MonkeyPatch) -> None:
    """mlx-whisper is offered only on Apple Silicon."""
    monkeypatch.setattr(deps.platform, "system", lambda: "Windows")
    monkeypatch.setattr(deps.platform, "machine", lambda: "AMD64")

    assert available_engines() == ("faster_whisper",)

    monkeypatch.setattr(deps.platform, "system", lambda: "Darwin")
    monkeypatch.setattr(deps.platform, "machine", lambda: "arm64")

    assert available_engines() == ("faster_whisper", "mlx_whisper")


def test_dependencies_return_the_started_container(client: TestClient) -> None:
    """Route dependencies receive the settings and the admin service built at startup."""
    app = client.app
    assert isinstance(app, FastAPI)
    app.add_api_route("/probe", _probe, methods=["GET"])

    response = client.get("/probe")

    assert response.json() == {"profile": "fake", "demo_mode": False, "admin": True}


def test_settings_follow_runtime_changes(client: TestClient) -> None:
    """Settings changed from the admin panel reach the routers, not the startup copy."""
    app = client.app
    assert isinstance(app, FastAPI)
    app.add_api_route("/probe", _probe, methods=["GET"])

    app.state.container.admin.set_demo_mode(True)
    response = client.get("/probe")

    assert response.json()["demo_mode"] is True


def _probe(
    settings: Annotated[Settings, Depends(get_settings)],
    admin: Annotated[AdminService, Depends(get_admin_service)],
) -> dict[str, object]:
    """Report what the dependencies returned."""
    return {
        "profile": settings.profile,
        "demo_mode": settings.demo_mode,
        "admin": isinstance(admin, AdminService),
    }


def test_request_before_startup_is_refused(settings: Settings) -> None:
    """A request on an app that was never started fails instead of building adapters."""
    app = create_app(lambda: settings)
    app.add_api_route("/probe", _probe, methods=["GET"])
    client = TestClient(app)

    with pytest.raises(ContainerMissingError):
        client.get("/probe")


@pytest.mark.parametrize(
    ("error", "status_code", "code"),
    [
        (ModelError("bad value"), 422, ErrorCode.INVALID_INPUT),
        (StepUpError("score out of range"), 500, ErrorCode.INTERNAL_ERROR),
        (ProfileNotFoundError("missing"), 404, ErrorCode.PROFILE_NOT_FOUND),
        (StorageError("down"), 503, ErrorCode.STORAGE_UNAVAILABLE),
        (InvalidThresholdsError("t_low > t_high"), 422, ErrorCode.INVALID_THRESHOLDS),
        (EngineUnavailableError("mlx"), 409, ErrorCode.ENGINE_UNAVAILABLE),
    ],
)
def test_errors_become_json_with_stable_codes(
    settings: Settings, error: Exception, status_code: int, code: ErrorCode
) -> None:
    """Domain, port and service errors become JSON bodies with their status and code."""
    with _client_raising(settings, error) as client:
        response = client.get("/boom")

    assert response.status_code == status_code
    assert response.json() == {"code": code.value, "message": ERROR_MAPPINGS_BY_CODE[code]}


def test_error_text_is_never_returned_nor_logged(
    settings: Settings, caplog: pytest.LogCaptureFixture
) -> None:
    """The text of an error, which may hold a name, reaches neither the response nor the log."""
    with (
        caplog.at_level(logging.DEBUG),
        _client_raising(settings, ProfileNotFoundError("Mario Rossi")) as client,
    ):
        response = client.get("/boom")

    assert "Mario" not in response.text
    assert "profile_not_found" in caplog.text
    assert "Mario" not in caplog.text


def test_error_responses_describe_each_status_once() -> None:
    """The OpenAPI description groups the requested codes by HTTP status."""
    responses = error_responses(ErrorCode.PROFILE_NOT_FOUND, ErrorCode.INVALID_INPUT)

    assert sorted(responses) == [404, 422]
    assert "profile_not_found" in str(responses[404]["description"])


def test_error_codes_are_unique_per_message() -> None:
    """Each code always comes with the same message."""
    messages: dict[ErrorCode, str] = {}
    for mapping in ERROR_MAPPINGS.values():
        assert messages.setdefault(mapping.code, mapping.message) == mapping.message
