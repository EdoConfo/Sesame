"""Tests of the admin endpoints, on an app wired with the fake profile."""

from collections.abc import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from sesame.api import deps
from sesame.api.deps import Container
from sesame.api.main import create_app
from sesame.config import Language, Settings, load_settings
from sesame.domain.models import Profile, StoredAnswer

ADMIN_PATHS: dict[str, str] = {
    "/admin/users": "get",
    "/admin/users/{profile_id}": "delete",
    "/admin/settings": "get",
    "/admin/asr-engine": "put",
    "/admin/demo-mode": "put",
    "/admin/thresholds": "put",
}


@pytest.fixture
def settings() -> Settings:
    """Return the default settings, which use the fake profile."""
    return load_settings()


@pytest.fixture
def client(settings: Settings, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Return a client of a started app on a machine where only faster-whisper runs."""
    monkeypatch.setattr(deps.platform, "system", lambda: "Windows")
    monkeypatch.setattr(deps.platform, "machine", lambda: "AMD64")
    with TestClient(create_app(lambda: settings)) as started:
        yield started


def _container(client: TestClient) -> Container:
    """Return the container the started app built."""
    app = client.app
    assert isinstance(app, FastAPI)
    container = app.state.container
    assert isinstance(container, Container)
    return container


def _enroll(client: TestClient, profile_id: str, name: str, language: Language) -> None:
    """Store a profile directly, with its name encrypted by the wired cipher."""
    adapters = _container(client).adapters
    answer = StoredAnswer(
        question_id="q01",
        answer_hash=b"hash",
        salt=b"salt",
        embedding_ciphertext=None,
    )
    adapters.profiles.add(
        Profile(
            id=profile_id,
            name_key=adapters.name_keyer.name_key(name),
            name_ciphertext=adapters.name_cipher.encrypt_name(name),
            language=language,
            name_embedding_ciphertext=b"voiceprint",
            prosody_baseline_ciphertext=b"baseline",
            embedding_model="test-encoder",
            answers=(answer,),
        )
    )


def test_list_users_is_empty_without_profiles(client: TestClient) -> None:
    """With nobody enrolled the list is empty."""
    response = client.get("/admin/users")

    assert response.status_code == 200
    assert response.json() == {"users": []}


def test_list_users_shows_decrypted_names_sorted(client: TestClient) -> None:
    """Each user comes with identifier, decrypted name and language, sorted by name."""
    _enroll(client, "profile-mario", "mario rossi", "it")
    _enroll(client, "profile-alice", "alice smith", "en")

    response = client.get("/admin/users")

    assert response.status_code == 200
    assert response.json() == {
        "users": [
            {"id": "profile-alice", "name": "alice smith", "language": "en"},
            {"id": "profile-mario", "name": "mario rossi", "language": "it"},
        ]
    }


def test_delete_user_by_listed_identifier(client: TestClient) -> None:
    """A user is deleted with the identifier returned by the list, and leaves the list."""
    _enroll(client, "profile-mario", "mario rossi", "it")
    profile_id = client.get("/admin/users").json()["users"][0]["id"]

    response = client.delete(f"/admin/users/{profile_id}")

    assert response.status_code == 200
    assert response.json() == {"id": "profile-mario"}
    assert client.get("/admin/users").json() == {"users": []}


def test_delete_unknown_user_is_not_found(client: TestClient) -> None:
    """Deleting an identifier nobody has answers 404 with a stable code."""
    response = client.delete("/admin/users/profile-nobody")

    assert response.status_code == 404
    assert response.json()["code"] == "profile_not_found"


def test_settings_show_runtime_options(client: TestClient, settings: Settings) -> None:
    """The settings show profile, demo mode, engine, available engines and thresholds."""
    response = client.get("/admin/settings")

    assert response.status_code == 200
    assert response.json() == {
        "profile": "fake",
        "demo_mode": settings.demo_mode,
        "asr_engine": settings.asr.engine,
        "available_engines": ["faster_whisper"],
        "thresholds": {
            "t_low": settings.verification.t_low,
            "t_high": settings.verification.t_high,
            "t_final": settings.verification.t_final,
            "t_voice": settings.verification.t_voice,
        },
        "models": {
            "speaker": "fake-band-power",
            "asr": "fake-scripted",
            "antispoof": "fake-lookup",
            "prosody": "fake-energy-zcr",
        },
    }


def test_demo_mode_is_turned_on_and_off(client: TestClient) -> None:
    """Demo mode follows the request and the settings show the change."""
    on = client.put("/admin/demo-mode", json={"enabled": True})

    assert on.status_code == 200
    assert on.json() == {"enabled": True}
    assert client.get("/admin/settings").json()["demo_mode"] is True

    off = client.put("/admin/demo-mode", json={"enabled": False})

    assert off.json() == {"enabled": False}
    assert client.get("/admin/settings").json()["demo_mode"] is False


def test_switch_to_available_engine(client: TestClient) -> None:
    """Switching to an engine that runs here answers with it and the available ones."""
    response = client.put("/admin/asr-engine", json={"engine": "faster_whisper"})

    assert response.status_code == 200
    assert response.json() == {
        "engine": "faster_whisper",
        "available_engines": ["faster_whisper"],
    }
    assert client.get("/admin/settings").json()["asr_engine"] == "faster_whisper"


def test_switch_to_unavailable_engine_is_refused(client: TestClient) -> None:
    """mlx-whisper is refused off Apple Silicon and the engine does not change."""
    before = client.get("/admin/settings").json()["asr_engine"]

    response = client.put("/admin/asr-engine", json={"engine": "mlx_whisper"})

    assert response.status_code == 409
    assert response.json()["code"] == "engine_unavailable"
    assert client.get("/admin/settings").json()["asr_engine"] == before


def test_unknown_engine_is_rejected(client: TestClient) -> None:
    """An engine name outside the known ones fails request validation."""
    response = client.put("/admin/asr-engine", json={"engine": "whisper_cpp"})

    assert response.status_code == 422


def test_change_some_thresholds(client: TestClient, settings: Settings) -> None:
    """Thresholds sent are changed, the others keep their value."""
    t_high = settings.verification.t_high
    t_low = t_high / 2

    response = client.put("/admin/thresholds", json={"t_low": t_low})

    assert response.status_code == 200
    assert response.json() == {
        "t_low": t_low,
        "t_high": t_high,
        "t_final": settings.verification.t_final,
        "t_voice": settings.verification.t_voice,
    }
    assert client.get("/admin/settings").json()["thresholds"] == response.json()


def test_change_t_voice(client: TestClient) -> None:
    """The voice threshold is changed alone and the settings show it."""
    before = client.get("/admin/settings").json()["thresholds"]
    t_voice = before["t_voice"] / 2

    response = client.put("/admin/thresholds", json={"t_voice": t_voice})

    assert response.status_code == 200
    assert response.json() == before | {"t_voice": t_voice}
    assert client.get("/admin/settings").json()["thresholds"] == response.json()


@pytest.mark.parametrize("t_voice", [-0.1, 0.0, 1.1])
def test_t_voice_out_of_range_is_refused(client: TestClient, t_voice: float) -> None:
    """A voice threshold outside (0, 1] is refused with a stable code and nothing changes."""
    before = client.get("/admin/settings").json()["thresholds"]

    response = client.put("/admin/thresholds", json={"t_voice": t_voice})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_thresholds"
    assert client.get("/admin/settings").json()["thresholds"] == before


def test_invalid_thresholds_message_gives_t_voice_range(client: TestClient) -> None:
    """The refusal message gives the voice threshold range that the configuration accepts."""
    response = client.put("/admin/thresholds", json={"t_voice": 0.0})

    assert "t_voice must be in (0, 1]" in response.json()["message"]


def test_invalid_thresholds_change_nothing(client: TestClient) -> None:
    """t_low above t_high is refused with a stable code and nothing changes."""
    before = client.get("/admin/settings").json()["thresholds"]

    response = client.put(
        "/admin/thresholds", json={"t_low": before["t_high"] + 0.1, "t_high": before["t_high"]}
    )

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_thresholds"
    assert client.get("/admin/settings").json()["thresholds"] == before


def test_t_final_reached_without_voice_is_refused(client: TestClient, settings: Settings) -> None:
    """A t_final that answers and digits alone reach is refused and nothing changes."""
    before = client.get("/admin/settings").json()["thresholds"]
    weights = settings.verification.weights

    response = client.put("/admin/thresholds", json={"t_final": weights.answers + weights.digits})

    assert response.status_code == 422
    assert response.json()["code"] == "invalid_thresholds"
    assert client.get("/admin/settings").json()["thresholds"] == before


def test_invalid_thresholds_message_names_every_rule(client: TestClient) -> None:
    """The refusal message names every rule, so the admin can tell which one was broken."""
    response = client.put("/admin/thresholds", json={"t_low": 1.0, "t_high": 0.0})

    message = response.json()["message"]
    assert "finite" in message
    assert "t_low" in message
    assert "t_voice" in message
    assert "t_final" in message


def test_unknown_threshold_field_is_rejected(client: TestClient) -> None:
    """A misspelt threshold is rejected instead of being silently ignored."""
    response = client.put("/admin/thresholds", json={"tlow": 0.1})

    assert response.status_code == 422


def test_runtime_changes_do_not_outlive_the_app(settings: Settings) -> None:
    """A new app starts again from the values in the configuration."""
    with TestClient(create_app(lambda: settings)) as first:
        first.put("/admin/demo-mode", json={"enabled": not settings.demo_mode})
    with TestClient(create_app(lambda: settings)) as second:
        assert second.get("/admin/settings").json()["demo_mode"] is settings.demo_mode


def test_openapi_documents_every_admin_endpoint(client: TestClient) -> None:
    """Every admin endpoint has the admin tag, a summary, a description and a response model."""
    paths = client.get("/openapi.json").json()["paths"]

    for path, method in ADMIN_PATHS.items():
        operation = paths[path][method]
        assert operation["tags"] == ["admin"]
        assert operation["summary"]
        assert operation["description"]
        assert "$ref" in operation["responses"]["200"]["content"]["application/json"]["schema"]


def test_openapi_declares_error_responses(client: TestClient) -> None:
    """Expected errors appear in the schema with the shared error body."""
    paths = client.get("/openapi.json").json()["paths"]

    assert "404" in paths["/admin/users/{profile_id}"]["delete"]["responses"]
    assert "409" in paths["/admin/asr-engine"]["put"]["responses"]
    assert "422" in paths["/admin/thresholds"]["put"]["responses"]


def test_no_admin_path_carries_a_name() -> None:
    """Users are addressed by identifier only, so names never reach the access logs."""
    schema = create_app(load_settings).openapi()

    admin_paths = [path for path in schema["paths"] if path.startswith("/admin")]
    assert sorted(admin_paths) == sorted(ADMIN_PATHS)
    assert not any("name" in path for path in admin_paths)
