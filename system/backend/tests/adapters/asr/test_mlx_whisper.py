"""Tests for the mlx-whisper transcriber: the contract suite plus its own behaviour.

The tests that need the downloaded weights are marked `model` and run only on Apple Silicon
Macs, the only computers with mlx-whisper; they read the weights from the models folder of the
settings (`SESAME_MODELS_DIR`) and run with `uv run pytest -m model`. The other tests replace
mlx-whisper with a stub and pretend to be on Apple Silicon, so they run offline on every
computer and check what the adapter asks of the model and how it turns the answer into a
transcript.
"""

import platform
import subprocess
import sys
import types
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sesame.adapters.asr.mlx_whisper import (
    EngineUnavailableError,
    MlxWhisperModelMissingError,
    MlxWhisperSampleRateError,
    MlxWhisperTranscriber,
    is_apple_silicon,
    model_folder,
)
from sesame.config import AsrSettings, PathSettings, load_settings
from sesame.domain.models import AudioClip, Language
from sesame.ports.asr import Transcriber
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, silence, tone
from tests.contracts.test_transcriber import TONE_HZ, TranscriberContract

# Libraries that only the constructor may load.
HEAVY_MODULES = ("mlx", "mlx.core", "mlx_whisper")
CLIP_S = 1.0
# Whisper works at 16 kHz; the stub reports the same rate.
WHISPER_RATE_HZ = 16000
BROWSER_RATE_HZ = 48000
# Stand-in for the half-precision type of MLX.
STUB_FLOAT16 = "float16"


@dataclass
class StubMlxWhisper:
    """Records how the model was loaded and called, and returns a scripted result."""

    loads: list[tuple[str, object]] = field(default_factory=list[tuple[str, object]])
    calls: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    result: dict[str, Any] = field(
        default_factory=lambda: {"text": "", "segments": [], "language": "en"}
    )

    def get_model(self, path: str, dtype: object) -> None:
        """Record a model load.

        Args:
            path: Folder the adapter loads the model from.
            dtype: Numeric type asked for.
        """
        self.loads.append((path, dtype))

    def transcribe(self, audio: np.ndarray, **options: Any) -> dict[str, Any]:  # noqa: ANN401
        """Record the call and return the scripted result.

        Args:
            audio: Samples passed by the adapter.
            **options: Decoding options passed by the adapter.

        Returns:
            The scripted result, shaped as mlx-whisper returns it.
        """
        self.calls.append({"audio": audio, **options})
        return self.result


def _segment(text: str, words: list[tuple[str, float, float]] | None) -> dict[str, Any]:
    """Build a segment as mlx-whisper returns it.

    Args:
        text: Text of the segment.
        words: Words with their start and end in seconds, or None for no word list.

    Returns:
        The segment.
    """
    word_list = (
        None
        if words is None
        else [
            {"word": word, "start": start, "end": end, "probability": 1.0}
            for word, start, end in words
        ]
    )
    return {"text": text, "words": word_list}


def _settings(
    tmp_path: Path, weights: str | None = "weights.npz"
) -> tuple[AsrSettings, PathSettings]:
    """Build settings that point to a temporary models folder.

    Args:
        tmp_path: Temporary folder of the test.
        weights: Weights file to create next to `config.json`, or None for no model folder.

    Returns:
        The speech recognition settings (defaults) and the shared folders.
    """
    asr = load_settings().asr
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)
    if weights is not None:
        folder = model_folder(asr, paths)
        folder.mkdir(parents=True)
        (folder / "config.json").write_text("{}")
        (folder / weights).write_bytes(b"")
    return asr, paths


def _pretend_platform(monkeypatch: pytest.MonkeyPatch, system: str, machine: str) -> None:
    """Make the adapter believe it runs on another platform.

    Args:
        monkeypatch: Pytest fixture that undoes the change after the test.
        system: Value for `sys.platform`, e.g. `darwin` or `win32`.
        machine: Value for `platform.machine()`, e.g. `arm64` or `AMD64`.
    """
    monkeypatch.setattr(sys, "platform", system)
    monkeypatch.setattr(platform, "machine", lambda: machine)


@pytest.fixture
def stub_mlx(monkeypatch: pytest.MonkeyPatch) -> StubMlxWhisper:
    """Replace mlx and mlx-whisper with a stub, and pretend to be on Apple Silicon.

    Args:
        monkeypatch: Pytest fixture that undoes the replacement after the test.

    Returns:
        The stub, which records the loads and calls of the test.
    """
    stub = StubMlxWhisper()
    modules: dict[str, dict[str, object]] = {
        "mlx": {},
        "mlx.core": {"float16": STUB_FLOAT16},
        "mlx_whisper": {},
        "mlx_whisper.audio": {"SAMPLE_RATE": WHISPER_RATE_HZ},
        "mlx_whisper.transcribe": {
            "ModelHolder": types.SimpleNamespace(get_model=stub.get_model),
            "transcribe": stub.transcribe,
        },
    }
    for name, attributes in modules.items():
        module = types.ModuleType(name)
        for attribute, value in attributes.items():
            setattr(module, attribute, value)
        monkeypatch.setitem(sys.modules, name, module)
    _pretend_platform(monkeypatch, "darwin", "arm64")
    return stub


def _clip(seconds: float = CLIP_S, sample_rate_hz: int = DEFAULT_SAMPLE_RATE_HZ) -> AudioClip:
    """Build a tone clip.

    Args:
        seconds: Duration, in seconds.
        sample_rate_hz: Sampling rate, in Hz.

    Returns:
        The clip.
    """
    return AudioClip.from_floats(tone(TONE_HZ, seconds, sample_rate_hz).tolist(), sample_rate_hz)


def test_import_does_not_load_heavy_libraries() -> None:
    """Importing the module leaves MLX and mlx-whisper unloaded."""
    # A fresh interpreter, because the test session may already have loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.asr.mlx_whisper\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


@pytest.mark.parametrize(
    ("system", "machine", "expected"),
    [
        ("darwin", "arm64", True),
        ("darwin", "x86_64", False),
        ("win32", "AMD64", False),
        ("win32", "ARM64", False),
        ("linux", "aarch64", False),
    ],
)
def test_only_apple_silicon_is_recognized(
    monkeypatch: pytest.MonkeyPatch, system: str, machine: str, expected: bool
) -> None:
    """Only macOS on arm64 counts as Apple Silicon, as in the marker of the dependency."""
    _pretend_platform(monkeypatch, system, machine)

    assert is_apple_silicon() is expected


@pytest.mark.parametrize(("system", "machine"), [("darwin", "x86_64"), ("win32", "AMD64")])
def test_other_platforms_raise_engine_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, system: str, machine: str
) -> None:
    """On Intel Macs and Windows the transcriber refuses to be built, before any import."""
    _pretend_platform(monkeypatch, system, machine)
    asr, paths = _settings(tmp_path)

    with pytest.raises(EngineUnavailableError, match="faster_whisper"):
        MlxWhisperTranscriber(asr, paths)


def test_engine_unavailable_is_a_runtime_error() -> None:
    """The wiring can catch the error as a `RuntimeError`, as decided on the issue."""
    assert issubclass(EngineUnavailableError, RuntimeError)


def test_model_folder_follows_the_download_script(tmp_path: Path) -> None:
    """The weights are looked up where `scripts/download_models.py` saves them."""
    asr, paths = _settings(tmp_path, weights=None)

    assert model_folder(asr, paths) == tmp_path / f"mlx-whisper-{asr.model}"


def test_missing_weights_raise_with_the_download_command(
    tmp_path: Path, stub_mlx: StubMlxWhisper
) -> None:
    """Without downloaded weights the transcriber says how to get them and loads nothing."""
    asr, paths = _settings(tmp_path, weights=None)

    with pytest.raises(MlxWhisperModelMissingError, match="download_models.py"):
        MlxWhisperTranscriber(asr, paths)

    assert stub_mlx.loads == []


@pytest.mark.parametrize("present", ["config.json", "weights.npz"])
def test_incomplete_download_counts_as_missing(
    tmp_path: Path, stub_mlx: StubMlxWhisper, present: str
) -> None:
    """A model folder without the configuration or the weights is not loaded."""
    asr, paths = _settings(tmp_path, weights=None)
    folder = model_folder(asr, paths)
    folder.mkdir(parents=True)
    (folder / present).write_bytes(b"")

    with pytest.raises(MlxWhisperModelMissingError):
        MlxWhisperTranscriber(asr, paths)


@pytest.mark.parametrize("weights", ["weights.npz", "weights.safetensors"])
def test_model_is_loaded_from_the_folder_at_construction(
    tmp_path: Path, stub_mlx: StubMlxWhisper, weights: str
) -> None:
    """The model is read in place, in half precision, as soon as the transcriber is built."""
    asr, paths = _settings(tmp_path, weights=weights)

    transcriber = MlxWhisperTranscriber(asr, paths)

    assert stub_mlx.loads == [(str(model_folder(asr, paths)), STUB_FLOAT16)]
    assert transcriber.name == f"mlx-whisper-{asr.model}"


@pytest.mark.parametrize("language", ["en", "it"])
def test_language_folder_and_word_timestamps_are_passed(
    tmp_path: Path, stub_mlx: StubMlxWhisper, language: Language
) -> None:
    """The model gets the samples, the folder, the language, word timings and the silence rule."""
    asr, paths = _settings(tmp_path)
    transcriber = MlxWhisperTranscriber(asr, paths)
    clip = _clip()

    transcript = transcriber.transcribe(clip, language)

    (call,) = stub_mlx.calls
    assert call["path_or_hf_repo"] == str(model_folder(asr, paths))
    assert call["language"] == language
    assert call["word_timestamps"] is True
    assert call["logprob_threshold"] is None
    assert call["verbose"] is None
    assert np.array_equal(call["audio"], np.array(clip.to_floats(), dtype=np.float32))
    assert transcript.language == language


def test_text_and_words_are_kept_as_the_model_wrote_them(
    tmp_path: Path, stub_mlx: StubMlxWhisper
) -> None:
    """The text is only stripped and words keep their case, punctuation and numbers."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))
    stub_mlx.result = {
        "text": " My dog's name is Seven.",
        "segments": [
            _segment(" My dog's name", [(" My", 0.0, 0.2), (" dog's", 0.2, 0.4)]),
            _segment(" is Seven.", [(" is", 0.5, 0.6), (" Seven.", 0.6, 0.9)]),
        ],
        "language": "en",
    }

    transcript = transcriber.transcribe(_clip(), "en")

    assert transcript.text == "My dog's name is Seven."
    assert [word.text for word in transcript.words] == ["My", "dog's", "is", "Seven."]
    assert [(word.start_s, word.end_s) for word in transcript.words] == [
        (0.0, 0.2),
        (0.2, 0.4),
        (0.5, 0.6),
        (0.6, 0.9),
    ]


def test_word_timings_are_clipped_and_ordered(tmp_path: Path, stub_mlx: StubMlxWhisper) -> None:
    """Timings past the clip are clipped, and a word never starts before the previous one."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))
    stub_mlx.result = {
        "text": " one two three",
        "segments": [
            _segment(
                " one two three",
                [(" one", 0.30, 0.50), (" two", 0.28, 0.60), (" three", 0.9, 1.02)],
            )
        ],
        "language": "en",
    }

    words = transcriber.transcribe(_clip(), "en").words

    assert [(word.start_s, word.end_s) for word in words] == [
        (0.30, 0.50),
        (0.30, 0.60),
        (0.9, CLIP_S),
    ]


def test_blank_words_and_missing_word_lists_are_skipped(
    tmp_path: Path, stub_mlx: StubMlxWhisper
) -> None:
    """Blank words are dropped and a segment without words adds none."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))
    stub_mlx.result = {
        "text": " hello there",
        "segments": [
            _segment(" hello", [(" ", 0.0, 0.1), (" hello", 0.1, 0.4)]),
            _segment(" there", None),
        ],
        "language": "en",
    }

    transcript = transcriber.transcribe(_clip(), "en")

    assert transcript.text == "hello there"
    assert [word.text for word in transcript.words] == ["hello"]


def test_no_segments_give_empty_text(tmp_path: Path, stub_mlx: StubMlxWhisper) -> None:
    """When the model finds no speech, the transcript is empty."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))

    transcript = transcriber.transcribe(_clip(), "it")

    assert transcript.text == ""
    assert transcript.words == ()


def test_empty_clip_is_not_sent_to_the_model(tmp_path: Path, stub_mlx: StubMlxWhisper) -> None:
    """A clip without samples gives an empty transcript without decoding."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))
    empty = AudioClip.from_floats(silence(0.0).tolist(), DEFAULT_SAMPLE_RATE_HZ)

    transcript = transcriber.transcribe(empty, "en")

    assert transcript.text == ""
    assert stub_mlx.calls == []


def test_clip_at_another_rate_is_rejected(tmp_path: Path, stub_mlx: StubMlxWhisper) -> None:
    """Whisper reads 16 kHz audio only, so a clip at another rate is refused, not misread."""
    transcriber = MlxWhisperTranscriber(*_settings(tmp_path))

    with pytest.raises(MlxWhisperSampleRateError):
        transcriber.transcribe(_clip(sample_rate_hz=BROWSER_RATE_HZ), "en")

    assert stub_mlx.calls == []


@cache
def _transcriber() -> MlxWhisperTranscriber:
    """Load the real transcriber once for every model test, since loading takes seconds.

    Returns:
        The transcriber built from the settings and their models folder.
    """
    settings = load_settings()
    return MlxWhisperTranscriber(settings.asr, settings.paths)


@pytest.mark.model
@pytest.mark.skipif(not is_apple_silicon(), reason="mlx-whisper runs only on Apple Silicon Macs")
class TestMlxWhisperTranscriber(TranscriberContract):
    """The mlx-whisper transcriber passes the contract suite with the downloaded weights."""

    def make_adapter(self) -> Transcriber:
        """Return the transcriber loaded from the models folder.

        Returns:
            The transcriber.
        """
        return _transcriber()
