"""Tests for the UBM training script, on a tiny dataset of synthetic clips."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest
import soundfile as sf
from train_ubm import (
    AUDIO_FOLDER,
    BONA_FIDE_KEY,
    PARTITIONS,
    PROTOCOLS_FOLDER,
    TrainingError,
    bona_fide_clips,
    collect_frames,
    dataset_dir,
    main,
    parse_args,
    read_clip,
    train_ubm,
)

from sesame.adapters.speaker.gmm_ubm import (
    GmmUbmSpeakerEncoder,
    MfccSettings,
    default_ubm_path,
    load_ubm,
)
from sesame.config import DATA_DIR_ENV_VAR, MODELS_DIR_ENV_VAR, PathSettings
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, Samples, noise, speech_like, tone

# Small settings keep training fast; the defaults of the script are for the real dataset.
FEATURES = MfccSettings(
    sample_rate_hz=DEFAULT_SAMPLE_RATE_HZ,
    n_mfcc=12,
    n_mels=24,
    frame_s=0.025,
    hop_s=0.01,
    delta_width=9,
)
COMPONENTS = 4
CLIP_S = 1.0
# Too short for a single analysis frame, so the script must skip it.
SHORT_CLIP_S = 0.01
SEED = 0
SMALL_OPTIONS = [
    "--components",
    str(COMPONENTS),
    "--n-mfcc",
    str(FEATURES.n_mfcc),
    "--n-mels",
    str(FEATURES.n_mels),
    "--max-iterations",
    "20",
]


def _clip(index: int) -> Samples:
    """Return a different synthetic clip for every index, with no recording involved."""
    kinds = (
        speech_like(CLIP_S),
        tone(200.0 + 100.0 * index, CLIP_S),
        noise(CLIP_S, seed=index),
    )
    return kinds[index % len(kinds)]


def _write_partition(
    dataset: Path, partition: str, bona_fide: int, spoofed: int, short: int = 0
) -> list[Path]:
    """Write a partition of the ASVspoof 2019 LA layout and return its bona fide clips.

    Spoofed clips are listed in the protocol but never written: the script must not open them.
    """
    audio_folder, protocol_name = PARTITIONS[partition]
    audio = dataset / audio_folder / AUDIO_FOLDER
    audio.mkdir(parents=True, exist_ok=True)
    protocols = dataset / PROTOCOLS_FOLDER
    protocols.mkdir(parents=True, exist_ok=True)
    lines: list[str] = []
    genuine: list[Path] = []
    for index in range(bona_fide + short):
        name = f"LA_{partition}_{index:04d}"
        samples = _clip(index) if index < bona_fide else speech_like(SHORT_CLIP_S)
        path = audio / f"{name}.flac"
        sf.write(str(path), samples, DEFAULT_SAMPLE_RATE_HZ)  # pyright: ignore[reportUnknownMemberType]
        genuine.append(path)
        lines.append(f"LA_00{index % 2} {name} - - {BONA_FIDE_KEY}")
    lines.extend(f"LA_009 LA_{partition}_spoof_{index:04d} - A01 spoof" for index in range(spoofed))
    (protocols / protocol_name).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return genuine


@pytest.fixture
def data_dir(tmp_path: Path) -> Path:
    """Return a data folder holding a small train and dev partition."""
    folder = tmp_path / "data"
    dataset = dataset_dir(folder)
    _write_partition(dataset, "train", bona_fide=4, spoofed=3, short=1)
    _write_partition(dataset, "dev", bona_fide=2, spoofed=1)
    return folder


@pytest.fixture
def folders(data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> PathSettings:
    """Point the settings at the test data folder and an empty models folder."""
    models = tmp_path / "models"
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(data_dir))
    monkeypatch.setenv(MODELS_DIR_ENV_VAR, str(models))
    return PathSettings(models_dir=models, data_dir=data_dir)


def test_bona_fide_clips_keeps_only_genuine_clips_of_the_partitions(data_dir: Path) -> None:
    """Spoofed lines are ignored and only the chosen partitions are read."""
    dataset = dataset_dir(data_dir)
    train = bona_fide_clips(dataset, ["train"])
    both = bona_fide_clips(dataset, ["train", "dev"])
    assert len(train) == 5
    assert len(both) == 7
    assert all("spoof" not in path.name for path in both)
    assert both == sorted(both)


def test_bona_fide_clips_reads_a_repeated_partition_once(data_dir: Path) -> None:
    """Naming a partition twice does not count its clips twice."""
    dataset = dataset_dir(data_dir)
    assert bona_fide_clips(dataset, ["dev", "dev"]) == bona_fide_clips(dataset, ["dev"])


def test_bona_fide_clips_rejects_a_missing_protocol(data_dir: Path) -> None:
    """A partition that was not downloaded says how to download it."""
    with pytest.raises(TrainingError, match="download_datasets"):
        bona_fide_clips(dataset_dir(data_dir), ["eval"])


def test_bona_fide_clips_rejects_an_unknown_partition(data_dir: Path) -> None:
    """Only the partitions of the dataset are accepted."""
    with pytest.raises(TrainingError, match="Unknown partition"):
        bona_fide_clips(dataset_dir(data_dir), ["test"])


def test_bona_fide_clips_rejects_a_missing_clip(data_dir: Path) -> None:
    """A bona fide clip listed in the protocol but absent is an incomplete download."""
    clips = bona_fide_clips(dataset_dir(data_dir), ["dev"])
    clips[0].unlink()
    with pytest.raises(TrainingError, match="missing"):
        bona_fide_clips(dataset_dir(data_dir), ["dev"])


def test_bona_fide_clips_rejects_a_malformed_protocol(data_dir: Path) -> None:
    """A line without the five fields of the protocol stops the run."""
    protocol = dataset_dir(data_dir) / PROTOCOLS_FOLDER / PARTITIONS["dev"][1]
    protocol.write_text("LA_0001 LA_dev_0000 bonafide\n", encoding="utf-8")
    with pytest.raises(TrainingError, match="line 1"):
        bona_fide_clips(dataset_dir(data_dir), ["dev"])


def test_read_clip_returns_the_samples_at_their_rate(tmp_path: Path) -> None:
    """A FLAC file becomes a mono clip at its own sample rate."""
    path = tmp_path / "clip.flac"
    samples = tone(440.0, CLIP_S)
    sf.write(str(path), samples, DEFAULT_SAMPLE_RATE_HZ)  # pyright: ignore[reportUnknownMemberType]
    clip = read_clip(path)
    assert clip.sample_rate_hz == DEFAULT_SAMPLE_RATE_HZ
    assert len(clip.to_floats()) == samples.size


def test_read_clip_rejects_a_file_that_is_not_audio(tmp_path: Path) -> None:
    """An unreadable file raises the error of the script, not one of the library."""
    path = tmp_path / "broken.flac"
    path.write_bytes(b"not audio")
    with pytest.raises(TrainingError, match="Cannot read"):
        read_clip(path)


def test_collect_frames_caps_the_frames_and_skips_short_clips(data_dir: Path) -> None:
    """The frame budget is respected and a clip too short to describe is skipped."""
    clips = bona_fide_clips(dataset_dir(data_dir), ["train"])
    frames, skipped = collect_frames(clips, FEATURES, 100, np.random.default_rng(SEED))
    assert skipped == 1
    # Five clips share the budget of 100, so each of the four usable ones gives 20 frames.
    assert frames.shape == (80, FEATURES.feature_dim)


def test_collect_frames_is_reproducible_with_the_same_seed(data_dir: Path) -> None:
    """The random choice of frames depends only on the seed."""
    clips = bona_fide_clips(dataset_dir(data_dir), ["train"])
    first, _ = collect_frames(clips, FEATURES, 50, np.random.default_rng(SEED))
    second, _ = collect_frames(clips, FEATURES, 50, np.random.default_rng(SEED))
    np.testing.assert_array_equal(first, second)


def test_collect_frames_fails_when_no_clip_gives_frames(tmp_path: Path) -> None:
    """Clips that are all too short cannot train anything."""
    path = tmp_path / "short.flac"
    sf.write(str(path), speech_like(SHORT_CLIP_S), DEFAULT_SAMPLE_RATE_HZ)  # pyright: ignore[reportUnknownMemberType]
    with pytest.raises(TrainingError, match="long enough"):
        collect_frames([path], FEATURES, 100, np.random.default_rng(SEED))


def test_train_ubm_rejects_more_components_than_frames(data_dir: Path, tmp_path: Path) -> None:
    """A mixture needs at least one frame per component."""
    clips = bona_fide_clips(dataset_dir(data_dir), ["dev"])
    with pytest.raises(TrainingError, match="fewer components"):
        train_ubm(clips, tmp_path / "ubm.npz", FEATURES, 50, 10, 10, SEED)


def test_main_saves_a_ubm_the_encoder_can_use(
    folders: PathSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    """The script writes the UBM where the encoder reads it and reports time and size."""
    assert main(SMALL_OPTIONS) == 0
    path = default_ubm_path(folders)
    ubm = load_ubm(path)
    assert ubm.components == COMPONENTS
    assert ubm.features == FEATURES
    output = capsys.readouterr().out
    assert str(path) in output
    assert "Training time:" in output
    assert f"({path.stat().st_size} bytes)" in output
    encoder = GmmUbmSpeakerEncoder(path)
    clip = read_clip(bona_fide_clips(dataset_dir(folders.data_dir), ["train"])[0])
    voiceprint = encoder.embed(clip)
    assert np.isfinite(encoder.score(voiceprint, voiceprint))


def test_main_refuses_to_replace_a_ubm_without_overwrite(
    folders: PathSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    """An existing UBM is replaced only on request, since it invalidates stored voiceprints."""
    assert main(SMALL_OPTIONS) == 0
    assert main(SMALL_OPTIONS) == 1
    assert "--overwrite" in capsys.readouterr().err
    assert main([*SMALL_OPTIONS, "--overwrite"]) == 0


def test_main_reports_a_missing_dataset(
    folders: PathSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the downloaded partition the script fails with a hint, not a traceback."""
    assert main([*SMALL_OPTIONS, "--partitions", "eval"]) == 1
    assert "download_datasets" in capsys.readouterr().err
    assert not default_ubm_path(folders).exists()


def test_main_reports_invalid_mfcc_settings(
    folders: PathSettings, capsys: pytest.CaptureFixture[str]
) -> None:
    """An even delta width is refused before any clip is read."""
    assert main([*SMALL_OPTIONS, "--delta-width", "4"]) == 1
    assert "delta width" in capsys.readouterr().err


def test_parse_args_documents_the_defaults() -> None:
    """With no option the defaults of the script are used."""
    args = parse_args([])
    assert args.partitions == ["train", "dev"]
    assert args.components == 512
    assert args.n_mfcc == 19
    assert not args.overwrite


def test_parse_args_rejects_a_non_positive_count() -> None:
    """Counts must be above zero."""
    with pytest.raises(SystemExit):
        parse_args(["--components", "0"])
