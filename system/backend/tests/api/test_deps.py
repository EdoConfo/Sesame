"""Tests of the wiring of the real profile, with every model constructor replaced by a stub."""

import platform
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from sesame.adapters.antispoof import aasist
from sesame.adapters.asr import faster_whisper, mlx_whisper
from sesame.adapters.audio import decoder, silero
from sesame.adapters.crypto.fernet_scrypt import KEY_ENV_VAR
from sesame.adapters.prosody import egemaps
from sesame.adapters.speaker import ecapa, gmm_ubm
from sesame.adapters.storage import supabase_attempts, supabase_profiles
from sesame.adapters.storage.memory import MemoryAttemptStore, MemoryProfileStore
from sesame.api.deps import (
    EngineNotLoadedError,
    EngineRoutedTranscriber,
    WiringError,
    available_engines,
    build_adapters,
    build_container,
    models_in_use,
)
from sesame.api.main import create_app
from sesame.config import AsrEngine, Encoder, Settings, StorageBackend, load_settings
from sesame.domain.models import AudioClip, Language, Transcript
from sesame.ports.storage import StorageError
from sesame.services.admin import EngineUnavailableError


class Built:
    """Records the stubs built during a test, with the arguments they received."""

    def __init__(self) -> None:
        """Start with no stub built and no transcription."""
        self.calls: list[tuple[str, tuple[Any, ...]]] = []
        self.transcribed_by: list[str] = []

    def names(self) -> list[str]:
        """Return the names of the stubs built, in order."""
        return [name for name, _ in self.calls]

    def args_of(self, name: str) -> tuple[Any, ...]:
        """Return the arguments of the only stub built with this name."""
        found = [args for built, args in self.calls if built == name]
        assert len(found) == 1
        return found[0]


def _stub(built: Built, name: str) -> type:
    """Return a class that records its construction instead of loading a model."""

    class Stub:
        def __init__(self, *args: Any) -> None:  # noqa: ANN401
            self.name = name
            built.calls.append((name, args))

        def transcribe(self, clip: AudioClip, language: Language) -> Transcript:
            built.transcribed_by.append(name)
            return Transcript(text=name, language=language)

    return Stub


def _store_stub(built: Built, name: str) -> Any:  # noqa: ANN401
    """Return a `from_environment` replacement that records the store it was asked for."""

    def from_environment() -> str:
        built.calls.append((name, ()))
        return name

    return from_environment


# Constructors that load a model, by the name a test uses to refer to them.
_MODELS: dict[str, tuple[Any, str]] = {
    "ecapa": (ecapa, "EcapaSpeakerEncoder"),
    "gmm_ubm": (gmm_ubm, "GmmUbmSpeakerEncoder"),
    "faster_whisper": (faster_whisper, "FasterWhisperTranscriber"),
    "mlx_whisper": (mlx_whisper, "MlxWhisperTranscriber"),
    "aasist": (aasist, "AasistSpoofDetector"),
    "egemaps": (egemaps, "EgemapsStressDetector"),
    "silero": (silero, "SileroVoiceActivityDetector"),
    "decoder": (decoder, "SoundfileAudioDecoder"),
}


def _install_stubs(monkeypatch: pytest.MonkeyPatch, keep: frozenset[str] = frozenset()) -> Built:
    """Replace the model constructors but `keep`, and the Supabase connection, with stubs.

    The encryption key is set to a fresh one, since building the ciphers needs no model.
    """
    record = Built()
    for name, (module, attribute) in _MODELS.items():
        if name not in keep:
            monkeypatch.setattr(module, attribute, _stub(record, name))
    monkeypatch.setattr(
        supabase_profiles.SupabaseProfileStore,
        "from_environment",
        _store_stub(record, "supabase_profiles"),
    )
    monkeypatch.setattr(
        supabase_attempts.SupabaseAttemptStore,
        "from_environment",
        _store_stub(record, "supabase_attempts"),
    )
    monkeypatch.setenv(KEY_ENV_VAR, Fernet.generate_key().decode("ascii"))
    return record


@pytest.fixture
def built(monkeypatch: pytest.MonkeyPatch) -> Built:
    """Replace every model constructor and the Supabase connection with stubs."""
    return _install_stubs(monkeypatch)


def _on_apple_silicon(monkeypatch: pytest.MonkeyPatch, apple_silicon: bool) -> None:
    """Make the wiring see an Apple Silicon Mac, or a Windows computer."""
    system, machine = ("Darwin", "arm64") if apple_silicon else ("Windows", "AMD64")
    monkeypatch.setattr(platform, "system", lambda: system)
    monkeypatch.setattr(platform, "machine", lambda: machine)


# One second of silence at 16 kHz: the stubs never look at the samples.
_CLIP = AudioClip(bytes(4 * 16_000), 16_000)


def _real(
    models_dir: Path,
    encoder: Encoder = "ecapa",
    engine: AsrEngine = "faster_whisper",
    backend: StorageBackend = "memory",
) -> Settings:
    """Return the default settings switched to the real profile."""
    settings = load_settings()
    return replace(
        settings,
        profile="real",
        speaker=replace(settings.speaker, encoder=encoder),
        asr=replace(settings.asr, engine=engine),
        storage=replace(settings.storage, backend=backend),
        paths=replace(settings.paths, models_dir=models_dir),
    )


def test_real_profile_builds_each_model_once(built: Built, tmp_path: Path) -> None:
    """Every model of the default real choices is built exactly once.

    The Whisper engines depend on the machine running the test: Apple Silicon also loads
    mlx-whisper, so the expected engines are the ones this machine can run.
    """
    build_adapters(_real(tmp_path))

    assert sorted(built.names()) == sorted(
        ["decoder", "silero", "ecapa", "aasist", "egemaps", *available_engines()]
    )


def test_real_profile_passes_the_settings_to_the_models(built: Built, tmp_path: Path) -> None:
    """Each model receives the parts of the settings it reads."""
    settings = _real(tmp_path)

    build_adapters(settings)

    assert built.args_of("ecapa") == (settings.paths,)
    assert built.args_of("faster_whisper") == (settings.asr, settings.paths)
    assert built.args_of("silero") == (settings.paths, settings.audio.vad_margin_s)
    assert built.args_of("aasist") == (settings.paths, settings.audio)


def test_gmm_ubm_encoder_reads_the_ubm_of_the_models_folder(built: Built, tmp_path: Path) -> None:
    """The GMM-UBM encoder replaces ECAPA and reads the UBM of the models folder."""
    build_adapters(_real(tmp_path, encoder="gmm_ubm"))

    assert "ecapa" not in built.names()
    assert built.args_of("gmm_ubm") == (tmp_path / "ubm" / "ubm.npz",)


@pytest.mark.parametrize("engine", ["faster_whisper", "mlx_whisper"])
def test_apple_silicon_loads_both_engines_once(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, engine: AsrEngine
) -> None:
    """On Apple Silicon both engines are loaded once at startup, whichever is configured."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)

    build_adapters(_real(tmp_path, engine=engine))

    assert built.names().count("faster_whisper") == 1
    assert built.names().count("mlx_whisper") == 1


def test_other_computers_never_load_mlx_whisper(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Where mlx-whisper cannot run, only faster-whisper is loaded."""
    _on_apple_silicon(monkeypatch, apple_silicon=False)

    build_adapters(_real(tmp_path))

    assert "mlx_whisper" not in built.names()
    assert built.names().count("faster_whisper") == 1


def test_configured_engine_is_used_without_a_switch(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without an admin switch, transcriptions use the configured engine."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)
    adapters = build_adapters(_real(tmp_path, engine="mlx_whisper"))

    adapters.transcriber.transcribe(_CLIP, "en")

    assert built.transcribed_by == ["mlx_whisper"]


@pytest.mark.parametrize(
    ("configured", "chosen"),
    [("faster_whisper", "mlx_whisper"), ("mlx_whisper", "faster_whisper")],
)
def test_switched_engine_is_used_for_new_transcriptions(
    built: Built,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    configured: AsrEngine,
    chosen: AsrEngine,
) -> None:
    """After an admin switch, new transcriptions use the chosen engine and load no model."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)
    container = build_container(_real(tmp_path, engine=configured))
    loaded = list(built.names())

    container.adapters.transcriber.transcribe(_CLIP, "en")
    container.admin.switch_engine(chosen)
    transcript = container.adapters.transcriber.transcribe(_CLIP, "it")

    assert built.transcribed_by == [configured, chosen]
    assert transcript.text == chosen
    assert built.names() == loaded


def test_enrollment_transcribes_with_the_switched_engine(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The enrollment service shares the routed transcriber of the container."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)

    container = build_container(_real(tmp_path))

    assert isinstance(container.adapters.transcriber, EngineRoutedTranscriber)
    assert container.enrollment._transcriber is container.adapters.transcriber  # noqa: SLF001


def test_unavailable_engine_is_never_offered_or_used(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Off Apple Silicon, switching to mlx-whisper is refused and faster-whisper stays in use."""
    _on_apple_silicon(monkeypatch, apple_silicon=False)
    container = build_container(_real(tmp_path))

    assert tuple(container.admin.available_engines()) == ("faster_whisper",)
    with pytest.raises(EngineUnavailableError):
        container.admin.switch_engine("mlx_whisper")
    container.adapters.transcriber.transcribe(_CLIP, "en")

    assert built.transcribed_by == ["faster_whisper"]


def test_engine_not_loaded_is_refused_without_fallback(built: Built) -> None:
    """An engine that was not loaded is refused instead of replaced by another one."""
    loaded = _stub(built, "faster_whisper")()
    router = EngineRoutedTranscriber({"faster_whisper": loaded}, lambda: "mlx_whisper")

    with pytest.raises(EngineNotLoadedError, match="mlx_whisper"):
        router.transcribe(_CLIP, "en")
    assert built.transcribed_by == []


def test_routed_transcriber_is_named_after_the_loaded_engines(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The routed transcriber's name lists the loaded transcribers, configured one first."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)

    adapters = build_adapters(_real(tmp_path, engine="mlx_whisper"))

    assert adapters.transcriber.name == "mlx_whisper+faster_whisper"


def test_models_in_use_follow_the_engine(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Only the recognizer of the engine in use is named, and a switch changes it."""
    _on_apple_silicon(monkeypatch, apple_silicon=True)
    container = build_container(_real(tmp_path, engine="faster_whisper"))

    before = models_in_use(container.adapters)
    container.admin.switch_engine("mlx_whisper")
    after = models_in_use(container.adapters)

    assert before.asr == "faster_whisper"
    assert after.asr == "mlx_whisper"
    assert after.speaker == before.speaker


def test_memory_backend_keeps_the_stores_in_memory(built: Built, tmp_path: Path) -> None:
    """The memory backend uses the in-memory stores and never connects to Supabase."""
    adapters = build_adapters(_real(tmp_path, backend="memory"))

    assert isinstance(adapters.profiles, MemoryProfileStore)
    assert isinstance(adapters.attempts, MemoryAttemptStore)
    assert "supabase_profiles" not in built.names()


def test_supabase_backend_builds_both_stores(built: Built, tmp_path: Path) -> None:
    """The Supabase backend builds both the profile and the attempt store."""
    adapters = build_adapters(_real(tmp_path, backend="supabase"))

    assert adapters.profiles == "supabase_profiles"
    assert adapters.attempts == "supabase_attempts"


def test_fake_profile_loads_no_model(built: Built, tmp_path: Path) -> None:
    """The fake profile builds none of the real adapters."""
    build_adapters(replace(_real(tmp_path), profile="fake"))

    assert built.names() == []


def test_started_app_loads_the_models_once(built: Built, tmp_path: Path) -> None:
    """Starting the app loads each model once, not once per request."""
    settings = _real(tmp_path)

    with TestClient(create_app(lambda: settings)) as client:
        client.get("/health")
        client.get("/health")

    assert built.names().count("ecapa") == 1
    assert built.names().count("faster_whisper") == 1


def test_missing_key_stops_the_wiring(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing encryption key stops the wiring before any model loads."""
    monkeypatch.delenv(KEY_ENV_VAR)

    with pytest.raises(WiringError, match=KEY_ENV_VAR):
        build_adapters(_real(tmp_path))
    assert built.names() == []


def test_missing_whisper_model_names_it_and_the_download_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing Whisper weights give an error naming the model and the download command."""
    _install_stubs(monkeypatch, keep=frozenset({"faster_whisper"}))
    settings = _real(tmp_path)

    with pytest.raises(WiringError) as raised:
        build_adapters(settings)

    message = str(raised.value)
    assert f"faster-whisper-{settings.asr.model}" in message
    assert "scripts/download_models.py" in message


def test_missing_ecapa_model_names_it_and_the_download_command(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing ECAPA weights give an error naming the model and the download command."""
    _install_stubs(monkeypatch, keep=frozenset({"ecapa"}))

    with pytest.raises(WiringError, match=r"ECAPA-TDNN.*download_models\.py --only ecapa"):
        build_adapters(_real(tmp_path))


def test_mlx_whisper_without_apple_silicon_fails_without_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """mlx-whisper off Apple Silicon fails with the adapter message, without fallback."""
    built = _install_stubs(monkeypatch, keep=frozenset({"mlx_whisper"}))
    monkeypatch.setattr(mlx_whisper, "is_apple_silicon", lambda: False)

    with pytest.raises(WiringError, match="only on Apple Silicon") as raised:
        build_adapters(_real(tmp_path, engine="mlx_whisper"))

    assert isinstance(raised.value.__cause__, mlx_whisper.EngineUnavailableError)
    assert "faster_whisper" not in built.names()


def test_missing_supabase_settings_stop_the_wiring(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Missing Supabase variables stop the wiring with the store's message."""

    def refuse() -> None:
        raise StorageError("SUPABASE_URL is not set.")

    monkeypatch.setattr(supabase_profiles.SupabaseProfileStore, "from_environment", refuse)

    with pytest.raises(WiringError, match="SUPABASE_URL"):
        build_adapters(_real(tmp_path, backend="supabase"))


def test_missing_library_names_the_install_command(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing library gives an error naming it and the install command."""

    def missing() -> None:
        raise ImportError("No module named 'opensmile'", name="opensmile")

    monkeypatch.setattr(egemaps, "EgemapsStressDetector", missing)

    with pytest.raises(WiringError, match=r"opensmile.*uv sync --all-extras"):
        build_adapters(_real(tmp_path))


def test_unexpected_errors_are_not_hidden(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Errors that do not mean something is missing pass through unchanged."""

    def broken() -> None:
        raise ZeroDivisionError

    monkeypatch.setattr(egemaps, "EgemapsStressDetector", broken)

    with pytest.raises(ZeroDivisionError):
        build_adapters(_real(tmp_path))


def test_real_app_does_not_start_without_its_key(
    built: Built, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The app with the real profile refuses to start without its key."""
    monkeypatch.delenv(KEY_ENV_VAR)
    settings = _real(tmp_path)

    with pytest.raises(WiringError), TestClient(create_app(lambda: settings)):
        pass
    assert built.names() == []


def test_container_of_the_real_profile_holds_the_real_adapters(
    built: Built, tmp_path: Path
) -> None:
    """The container of the real profile is built on the real adapters."""
    container = build_container(_real(tmp_path))

    assert type(container.adapters.encoder).__name__ == "Stub"
    assert container.admin.settings.profile == "real"
