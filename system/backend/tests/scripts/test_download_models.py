"""Tests for the model download script, offline, with fake downloads."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[4] / "scripts" / "download_models.py"
APPLE_ONLY = "mlx-whisper-large-v3"
ENV_VARS = ("SESAME_CONFIG", "SESAME_MODELS_DIR", "SESAME_DATA_DIR")


def load_script() -> ModuleType:
    """Import scripts/download_models.py, which is not part of the package."""
    spec = importlib.util.spec_from_file_location("download_models", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    # Dataclasses look the module up by name while the class is created.
    sys.modules["download_models"] = module
    spec.loader.exec_module(module)
    return module


download_models = load_script()


@pytest.fixture(autouse=True)
def _clean_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every test independent of the variables set on the machine running it."""
    for name in ENV_VARS:
        monkeypatch.delenv(name, raising=False)


def names(models: list[Any]) -> list[str]:
    """Return the names of a list of models."""
    return [model.name for model in models]


def fake_download(target: Path) -> None:
    """Stand in for a real download by writing one small file into the target."""
    (target / "weights.bin").write_bytes(b"\0" * 10)


@pytest.fixture
def fake_downloads(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace both download functions with fakes and record the folders they filled."""
    calls: list[str] = []

    def from_hub(source: object, target: Path, models_dir: Path) -> None:
        calls.append(target.name)
        fake_download(target)

    def from_url(source: object, target: Path) -> None:
        calls.append(target.name)
        fake_download(target)

    monkeypatch.setattr(download_models, "download_from_hub", from_hub)
    monkeypatch.setattr(download_models, "download_file", from_url)
    return calls


@pytest.fixture
def failing_downloads(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace both download functions with fakes that fail halfway through."""

    def fail(source: object, target: Path, *rest: object) -> None:
        fake_download(target)
        raise download_models.DownloadError("connection lost")

    monkeypatch.setattr(download_models, "download_from_hub", fail)
    monkeypatch.setattr(download_models, "download_file", fail)


def model_named(name: str) -> object:
    """Return the model with the given name."""
    return next(model for model in download_models.MODELS if model.name == name)


def test_every_model_on_apple_silicon() -> None:
    """On Apple Silicon every model is selected, in the declared order."""
    selected = download_models.select_models(None, apple_silicon=True)
    assert names(selected) == names(list(download_models.MODELS))


def test_no_mlx_model_elsewhere() -> None:
    """Elsewhere every model but the Apple Silicon one is selected."""
    selected = names(download_models.select_models(None, apple_silicon=False))
    assert APPLE_ONLY not in selected
    assert len(selected) == len(download_models.MODELS) - 1


def test_only_selects_one_model() -> None:
    """--only selects just the named model."""
    assert names(download_models.select_models("ecapa", apple_silicon=False)) == ["ecapa"]


def test_apple_model_rejected_elsewhere() -> None:
    """Asking for the Apple Silicon model on another computer is an error."""
    with pytest.raises(download_models.DownloadError):
        download_models.select_models(APPLE_ONLY, apple_silicon=False)


def test_unknown_model_rejected() -> None:
    """An unknown name is an error."""
    with pytest.raises(download_models.DownloadError):
        download_models.select_models("wav2vec", apple_silicon=True)


@pytest.mark.parametrize(
    ("size", "expected"),
    [
        (0, "0.0 B"),
        (1023, "1023.0 B"),
        (1024, "1.0 KB"),
        (1536 * 1024, "1.5 MB"),
        (3 * 1024**3, "3.0 GB"),
        (2 * 1024**5, "2048.0 TB"),
    ],
)
def test_format_size(size: int, expected: str) -> None:
    """Sizes are shown with one decimal and a binary unit."""
    assert download_models.format_size(size) == expected


def test_folder_size(tmp_path: Path) -> None:
    """The size of a folder counts every file below it, nested ones included."""
    (tmp_path / "a.bin").write_bytes(b"\0" * 100)
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "b.bin").write_bytes(b"\0" * 23)
    assert download_models.folder_size(tmp_path) == 123


def test_present_model_skipped(tmp_path: Path, fake_downloads: list[str]) -> None:
    """A model whose folder exists is not downloaded again."""
    (tmp_path / "ecapa").mkdir()
    folder = download_models.download_model(model_named("ecapa"), tmp_path)
    assert folder == tmp_path / "ecapa"
    assert fake_downloads == []


@pytest.mark.parametrize("name", ["ecapa", "aasist"])
def test_partial_renamed_on_success(tmp_path: Path, fake_downloads: list[str], name: str) -> None:
    """A complete download, from the Hub or a URL, is renamed to the model folder."""
    folder = download_models.download_model(model_named(name), tmp_path)
    assert folder == tmp_path / name
    assert (folder / "weights.bin").is_file()
    assert not (tmp_path / f"{name}.partial").exists()
    assert len(fake_downloads) == 1


def test_partial_kept_after_failure(tmp_path: Path, failing_downloads: None) -> None:
    """A failed download keeps the partial folder for the next run and no model folder."""
    with pytest.raises(download_models.DownloadError):
        download_models.download_model(model_named("ecapa"), tmp_path)
    assert (tmp_path / "ecapa.partial" / "weights.bin").is_file()
    assert not (tmp_path / "ecapa").exists()


def test_nothing_written_outside_models_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_downloads: list[str]
) -> None:
    """Every file the script writes is inside the models folder."""
    models_dir = tmp_path / "models"
    monkeypatch.setenv("SESAME_MODELS_DIR", str(models_dir))
    monkeypatch.setattr(download_models, "is_apple_silicon", lambda: True)
    assert download_models.main([]) == 0
    assert [path.name for path in tmp_path.iterdir()] == ["models"]
    assert sorted(path.name for path in models_dir.iterdir()) == sorted(
        names(list(download_models.MODELS))
    )


def test_main_reads_folder_from_env(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_downloads: list[str]
) -> None:
    """The models folder comes from SESAME_MODELS_DIR, and success returns 0."""
    monkeypatch.setenv("SESAME_MODELS_DIR", str(tmp_path))
    assert download_models.main(["--only", "silero-vad"]) == 0
    assert (tmp_path / "silero-vad" / "weights.bin").is_file()


def test_main_returns_1_on_failed_download(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failing_downloads: None
) -> None:
    """A failed download returns 1."""
    monkeypatch.setenv("SESAME_MODELS_DIR", str(tmp_path))
    assert download_models.main(["--only", "aasist"]) == 1


def test_main_returns_2_for_apple_model_elsewhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_downloads: list[str]
) -> None:
    """Asking for the Apple Silicon model on another computer returns 2 and downloads nothing."""
    monkeypatch.setenv("SESAME_MODELS_DIR", str(tmp_path))
    monkeypatch.setattr(download_models, "is_apple_silicon", lambda: False)
    assert download_models.main(["--only", APPLE_ONLY]) == 2
    assert fake_downloads == []


def test_main_returns_2_on_wrong_configuration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fake_downloads: list[str]
) -> None:
    """A configuration file that cannot be read returns 2."""
    monkeypatch.setenv("SESAME_CONFIG", str(tmp_path / "missing.yaml"))
    assert download_models.main([]) == 2
    assert fake_downloads == []


def test_main_rejects_unknown_option_value() -> None:
    """An unknown model name on the command line exits with code 2."""
    with pytest.raises(SystemExit) as raised:
        download_models.main(["--only", "wav2vec"])
    assert raised.value.code == 2
