"""Tests for the faster-whisper transcriber: the contract suite plus its own behaviour.

The tests that need the downloaded weights are marked `model`; they read them from the models
folder of the settings (`SESAME_MODELS_DIR`) and run with `uv run pytest -m model`. The other
tests replace the `faster_whisper` package with a stub, so they run offline and check what the
adapter asks of the model and how it turns the answer into a transcript.
"""

import subprocess
import sys
import types
from collections.abc import Iterator
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

import numpy as np
import pytest

from sesame.adapters.asr.faster_whisper import (
    FasterWhisperModelMissingError,
    FasterWhisperSampleRateError,
    FasterWhisperTranscriber,
    model_folder,
)
from sesame.config import AsrSettings, PathSettings, load_settings
from sesame.domain.models import AudioClip, Language
from sesame.ports.asr import Transcriber
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, silence, tone
from tests.contracts.test_transcriber import TONE_HZ, TranscriberContract

# Libraries that only the constructor may load.
HEAVY_MODULES = ("faster_whisper", "ctranslate2")
CLIP_S = 1.0
# Whisper works at 16 kHz; the stub model reports the same rate.
WHISPER_RATE_HZ = 16000
BROWSER_RATE_HZ = 48000


@dataclass
class StubWord:
    """A word as faster-whisper returns it."""

    word: str
    start: float
    end: float


@dataclass
class StubSegment:
    """A segment as faster-whisper returns it."""

    text: str
    words: list[StubWord] | None


@dataclass
class StubFeatureExtractor:
    """The part of the feature extractor the adapter reads."""

    sampling_rate: int = WHISPER_RATE_HZ


@dataclass
class StubWhisperModel:
    """Records how it was built and called, and returns scripted segments."""

    path: str
    options: dict[str, Any]
    segments: list[StubSegment] = field(default_factory=list[StubSegment])
    calls: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    feature_extractor: StubFeatureExtractor = field(default_factory=StubFeatureExtractor)

    def transcribe(self, audio: np.ndarray, **options: Any) -> tuple[Iterator[StubSegment], None]:  # noqa: ANN401
        """Record the call and return the scripted segments lazily, as faster-whisper does.

        Args:
            audio: Samples passed by the adapter.
            **options: Decoding options passed by the adapter.

        Returns:
            A generator over the scripted segments, and no information.
        """
        self.calls.append({"audio": audio, **options})
        return iter(self.segments), None


def _settings(tmp_path: Path, with_weights: bool = True) -> tuple[AsrSettings, PathSettings]:
    """Build settings that point to a temporary models folder.

    Args:
        tmp_path: Temporary folder of the test.
        with_weights: Whether to create the weights file the adapter looks for.

    Returns:
        The speech recognition settings (defaults) and the shared folders.
    """
    asr = load_settings().asr
    paths = PathSettings(models_dir=tmp_path, data_dir=tmp_path)
    if with_weights:
        folder = model_folder(asr, paths)
        folder.mkdir(parents=True)
        (folder / "model.bin").write_bytes(b"")
    return asr, paths


@pytest.fixture
def stub_model(monkeypatch: pytest.MonkeyPatch) -> list[StubWhisperModel]:
    """Replace the `faster_whisper` package with a stub that records the models it builds.

    Args:
        monkeypatch: Pytest fixture that undoes the replacement after the test.

    Returns:
        The models built during the test, in order.
    """
    built: list[StubWhisperModel] = []

    def build(path: str, **options: Any) -> StubWhisperModel:  # noqa: ANN401
        model = StubWhisperModel(path=path, options=options)
        built.append(model)
        return model

    module = types.ModuleType("faster_whisper")
    module.WhisperModel = build  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "faster_whisper", module)
    return built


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
    """Importing the module leaves faster-whisper and CTranslate2 unloaded."""
    # A fresh interpreter, because the test session may already have loaded them.
    check = (
        "import sys\n"
        "import sesame.adapters.asr.faster_whisper\n"
        f"loaded = [name for name in {HEAVY_MODULES!r} if name in sys.modules]\n"
        "sys.exit(1 if loaded else 0)\n"
    )
    result = subprocess.run([sys.executable, "-c", check], check=False)

    assert result.returncode == 0


def test_model_folder_follows_the_download_script(tmp_path: Path) -> None:
    """The weights are looked up where `scripts/download_models.py` saves them."""
    asr, paths = _settings(tmp_path, with_weights=False)

    assert model_folder(asr, paths) == tmp_path / f"faster-whisper-{asr.model}"


def test_missing_weights_raise_with_the_download_command(tmp_path: Path) -> None:
    """Without downloaded weights the transcriber says how to get them."""
    asr, paths = _settings(tmp_path, with_weights=False)

    with pytest.raises(FasterWhisperModelMissingError, match="download_models.py"):
        FasterWhisperTranscriber(asr, paths)


def test_incomplete_download_counts_as_missing(tmp_path: Path) -> None:
    """A model folder without the weights file is not loaded."""
    asr, paths = _settings(tmp_path, with_weights=False)
    model_folder(asr, paths).mkdir(parents=True)

    with pytest.raises(FasterWhisperModelMissingError):
        FasterWhisperTranscriber(asr, paths)


def test_model_is_loaded_from_the_folder_with_the_settings(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """The model is read in place, on the automatic device, with the configured precision."""
    asr, paths = _settings(tmp_path)

    transcriber = FasterWhisperTranscriber(asr, paths)

    (model,) = stub_model
    assert Path(model.path) == model_folder(asr, paths)
    assert model.options == {
        "device": "auto",
        "compute_type": asr.compute_type,
        "local_files_only": True,
    }
    assert transcriber.name == f"faster-whisper-{asr.model}"


@pytest.mark.parametrize("language", ["en", "it"])
def test_language_and_word_timestamps_are_passed(
    tmp_path: Path, stub_model: list[StubWhisperModel], language: Language
) -> None:
    """The model gets the language asked for, word timestamps and the voice activity filter."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))
    clip = _clip()

    transcript = transcriber.transcribe(clip, language)

    (call,) = stub_model[0].calls
    assert call["language"] == language
    assert call["word_timestamps"] is True
    assert call["vad_filter"] is True
    assert np.array_equal(call["audio"], np.array(clip.to_floats(), dtype=np.float32))
    assert transcript.language == language


def test_text_and_words_are_kept_as_the_model_wrote_them(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """Segments are joined and words stripped, with case, punctuation and numbers unchanged."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))
    stub_model[0].segments = [
        StubSegment(" My dog's name", [StubWord(" My", 0.0, 0.2), StubWord(" dog's", 0.2, 0.4)]),
        StubSegment(" is Seven.", [StubWord(" is", 0.5, 0.6), StubWord(" Seven.", 0.6, 0.9)]),
    ]

    transcript = transcriber.transcribe(_clip(), "en")

    assert transcript.text == "My dog's name is Seven."
    assert [word.text for word in transcript.words] == ["My", "dog's", "is", "Seven."]
    assert [(word.start_s, word.end_s) for word in transcript.words] == [
        (0.0, 0.2),
        (0.2, 0.4),
        (0.5, 0.6),
        (0.6, 0.9),
    ]


def test_word_timings_are_clipped_and_ordered(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """Timings past the clip are clipped, and a word never starts before the previous one."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))
    stub_model[0].segments = [
        StubSegment(
            " one two three",
            [
                StubWord(" one", 0.30, 0.50),
                StubWord(" two", 0.28, 0.60),
                StubWord(" three", 0.9, 1.02),
            ],
        ),
    ]

    words = transcriber.transcribe(_clip(), "en").words

    assert [(word.start_s, word.end_s) for word in words] == [
        (0.30, 0.50),
        (0.30, 0.60),
        (0.9, CLIP_S),
    ]


def test_blank_words_and_missing_word_lists_are_skipped(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """Blank words are dropped and a segment without words adds none."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))
    stub_model[0].segments = [
        StubSegment(" hello", [StubWord(" ", 0.0, 0.1), StubWord(" hello", 0.1, 0.4)]),
        StubSegment(" there", None),
    ]

    transcript = transcriber.transcribe(_clip(), "en")

    assert transcript.text == "hello there"
    assert [word.text for word in transcript.words] == ["hello"]


def test_no_segments_give_empty_text(tmp_path: Path, stub_model: list[StubWhisperModel]) -> None:
    """When the filter finds no speech, the transcript is empty."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))

    transcript = transcriber.transcribe(_clip(), "it")

    assert transcript.text == ""
    assert transcript.words == ()


def test_empty_clip_is_not_sent_to_the_model(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """A clip without samples gives an empty transcript without decoding."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))
    empty = AudioClip.from_floats(silence(0.0).tolist(), DEFAULT_SAMPLE_RATE_HZ)

    transcript = transcriber.transcribe(empty, "en")

    assert transcript.text == ""
    assert stub_model[0].calls == []


def test_clip_at_another_rate_is_rejected(
    tmp_path: Path, stub_model: list[StubWhisperModel]
) -> None:
    """Whisper reads 16 kHz audio only, so a clip at another rate is refused, not misread."""
    transcriber = FasterWhisperTranscriber(*_settings(tmp_path))

    with pytest.raises(FasterWhisperSampleRateError):
        transcriber.transcribe(_clip(sample_rate_hz=BROWSER_RATE_HZ), "en")

    assert stub_model[0].calls == []


@cache
def _transcriber() -> FasterWhisperTranscriber:
    """Load the real transcriber once for every model test, since loading takes seconds.

    Returns:
        The transcriber built from the settings and their models folder.
    """
    settings = load_settings()
    return FasterWhisperTranscriber(settings.asr, settings.paths)


@pytest.mark.model
class TestFasterWhisperTranscriber(TranscriberContract):
    """The faster-whisper transcriber passes the contract suite with the downloaded weights."""

    def make_adapter(self) -> Transcriber:
        """Return the transcriber loaded from the models folder.

        Returns:
            The transcriber.
        """
        return _transcriber()
