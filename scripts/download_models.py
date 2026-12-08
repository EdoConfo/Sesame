# pyright: strict
"""Download every pre-trained model into the shared models folder.

The folder is the one named by ``SESAME_MODELS_DIR`` (default ``~/sesame-models``),
outside the repository, so every working copy on the computer shares one copy. The
script never writes anywhere else: the Hugging Face cache is moved inside the
folder too. Each model is first downloaded into ``<name>.partial`` and renamed when
complete, so a model counts as present only once fully downloaded, and an
interrupted run resumes where it stopped.

Usage, from the repository root:
    uv run --project system/backend python scripts/download_models.py
    uv run --project system/backend python scripts/download_models.py --only ecapa
"""

from __future__ import annotations

import argparse
import os
import platform
import shutil
import sys
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from sesame.config import ConfigError, load_settings

PARTIAL_SUFFIX = ".partial"
HF_HOME_FOLDER = ".huggingface"
DOWNLOAD_CHUNK_BYTES = 1 << 20
BYTES_PER_UNIT = 1024
SIZE_UNITS = ("B", "KB", "MB", "GB", "TB")


class DownloadError(Exception):
    """Raised when a model cannot be downloaded or is not available here."""


@dataclass(frozen=True)
class HubModel:
    """A model stored as a Hugging Face Hub repository.

    Attributes:
        repo_id: Repository on the Hub, as ``owner/name``.
        revision: Commit of the repository, pinned so every computer gets the same files.
        allow_patterns: Files to download; the rest of the repository is skipped.
    """

    repo_id: str
    revision: str
    allow_patterns: tuple[str, ...]


@dataclass(frozen=True)
class FileModel:
    """A model stored as a single file at a fixed URL.

    Attributes:
        url: Address of the file, pinned to a commit or release tag.
        filename: Name of the file inside the model folder.
    """

    url: str
    filename: str


@dataclass(frozen=True)
class Model:
    """One pre-trained model and where it goes.

    Attributes:
        name: Name used with ``--only`` and as the folder inside the models folder.
        description: What the model is used for, printed before downloading it.
        source: Where the files come from.
        apple_silicon_only: Whether the model runs only on Apple Silicon Macs.
    """

    name: str
    description: str
    source: HubModel | FileModel
    apple_silicon_only: bool = False


MODELS: tuple[Model, ...] = (
    Model(
        name="ecapa",
        description="SpeechBrain ECAPA-TDNN speaker encoder (spkrec-ecapa-voxceleb)",
        source=HubModel(
            repo_id="speechbrain/spkrec-ecapa-voxceleb",
            revision="0f99f2d0ebe89ac095bcc5903c4dd8f72b367286",
            # The example clips in the repository are not needed.
            allow_patterns=("hyperparams.yaml", "*.ckpt", "label_encoder.txt", "config.json"),
        ),
    ),
    Model(
        name="faster-whisper-large-v3",
        description="Whisper large-v3 for faster-whisper (CTranslate2)",
        source=HubModel(
            repo_id="Systran/faster-whisper-large-v3",
            revision="edaa852ec7e145841d8ffdb056a99866b5f0a478",
            allow_patterns=("*.json", "model.bin"),
        ),
    ),
    Model(
        name="mlx-whisper-large-v3",
        description="Whisper large-v3 for mlx-whisper (Apple Silicon)",
        source=HubModel(
            repo_id="mlx-community/whisper-large-v3-mlx",
            revision="49e6aa286ad60c14352c404340ded53710378a11",
            allow_patterns=("config.json", "weights.npz"),
        ),
        apple_silicon_only=True,
    ),
    Model(
        name="aasist",
        description="AASIST anti-spoofing weights trained on ASVspoof 2019 LA",
        source=FileModel(
            # Same commit of the reference repository as the model code it is loaded into.
            url=(
                "https://raw.githubusercontent.com/clovaai/aasist/"
                "a04c9863f63d44471dde8a6abcb3b082b07cd1d1/models/weights/AASIST.pth"
            ),
            filename="AASIST.pth",
        ),
    ),
    Model(
        name="silero-vad",
        description="Silero voice activity detector (TorchScript)",
        source=FileModel(
            # Same release as the silero-vad package locked in uv.lock.
            url=(
                "https://raw.githubusercontent.com/snakers4/silero-vad/"
                "v6.3/src/silero_vad/data/silero_vad.jit"
            ),
            filename="silero_vad.jit",
        ),
    ),
)


def is_apple_silicon() -> bool:
    """Tell whether the script runs on a Mac with Apple Silicon.

    Returns:
        True on macOS with an arm64 processor, the only platform with mlx-whisper.
    """
    return platform.system() == "Darwin" and platform.machine() == "arm64"


def select_models(only: str | None, apple_silicon: bool) -> list[Model]:
    """Choose the models to download on this computer.

    Args:
        only: Name of the single model to download, or None for every model.
        apple_silicon: Whether the computer is an Apple Silicon Mac.

    Returns:
        The models to download, in the order of ``MODELS``.

    Raises:
        DownloadError: If ``only`` names a model that does not exist or does not
            run on this computer.
    """
    if only is None:
        return [model for model in MODELS if apple_silicon or not model.apple_silicon_only]
    for model in MODELS:
        if model.name == only:
            if model.apple_silicon_only and not apple_silicon:
                raise DownloadError(f"'{only}' runs only on Apple Silicon Macs.")
            return [model]
    names = ", ".join(model.name for model in MODELS)
    raise DownloadError(f"Unknown model '{only}'. Choose one of: {names}.")


def folder_size(path: Path) -> int:
    """Return the total size of the files under a folder.

    Args:
        path: Folder to measure.

    Returns:
        Size in bytes.
    """
    return sum(item.stat().st_size for item in path.rglob("*") if item.is_file())


def format_size(size: int) -> str:
    """Format a size in bytes for people.

    Args:
        size: Size in bytes, non-negative.

    Returns:
        The size with one decimal and a binary unit, e.g. ``2.9 GB``.
    """
    value = float(size)
    for unit in SIZE_UNITS[:-1]:
        if value < BYTES_PER_UNIT:
            return f"{value:.1f} {unit}"
        value /= BYTES_PER_UNIT
    return f"{value:.1f} {SIZE_UNITS[-1]}"


def download_from_hub(source: HubModel, target: Path, models_dir: Path) -> None:
    """Download the files of a Hub repository into a folder.

    Args:
        source: Repository, revision and files to download.
        target: Folder that receives the files.
        models_dir: Shared models folder, which also holds the Hugging Face cache.

    Raises:
        DownloadError: If the download fails.
    """
    # Without this the Hub library keeps a cache in the home folder, outside the models folder.
    os.environ["HF_HOME"] = str(models_dir / HF_HOME_FOLDER)
    os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
    # Imported here: it is heavy and only needed when a Hub model is missing.
    # The library leaves some parameter types unannotated.
    from huggingface_hub import snapshot_download  # pyright: ignore[reportUnknownVariableType]

    try:
        snapshot_download(
            repo_id=source.repo_id,
            revision=source.revision,
            allow_patterns=list(source.allow_patterns),
            local_dir=target,
        )
    # Network and Hub errors derive from OSError; a wrong revision or pattern raises ValueError.
    except (OSError, ValueError) as error:
        raise DownloadError(f"Cannot download {source.repo_id}: {error}") from error


def download_file(source: FileModel, target: Path) -> None:
    """Download a single file into a folder.

    Args:
        source: URL and file name.
        target: Folder that receives the file.

    Raises:
        DownloadError: If the download fails.
    """
    destination = target / source.filename
    try:
        with urllib.request.urlopen(source.url) as response, destination.open("wb") as file:
            shutil.copyfileobj(response, file, DOWNLOAD_CHUNK_BYTES)
    except OSError as error:
        raise DownloadError(f"Cannot download {source.url}: {error}") from error


def download_model(model: Model, models_dir: Path) -> Path:
    """Download one model into its folder, unless it is already there.

    Args:
        model: Model to download.
        models_dir: Shared models folder.

    Returns:
        The folder of the model.

    Raises:
        DownloadError: If the download fails; the partial folder is kept so the
            next run resumes it.
    """
    final = models_dir / model.name
    if final.is_dir():
        print(f"[skip] {model.name}: already present", flush=True)
        return final
    print(f"[get]  {model.name}: {model.description}", flush=True)
    partial = models_dir / f"{model.name}{PARTIAL_SUFFIX}"
    partial.mkdir(parents=True, exist_ok=True)
    if isinstance(model.source, HubModel):
        download_from_hub(model.source, partial, models_dir)
    else:
        download_file(model.source, partial)
    partial.rename(final)
    return final


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Read the command-line options.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(
        description="Download the pre-trained models into the shared models folder."
    )
    parser.add_argument(
        "--only",
        metavar="NAME",
        choices=[model.name for model in MODELS],
        help="download only this model",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Download the selected models and print the size and folder of each.

    Args:
        argv: Arguments without the program name, or None for ``sys.argv``.

    Returns:
        The exit code: 0 on success, 1 if a download failed, 2 on a wrong option
        or configuration.
    """
    args = parse_args(argv)
    try:
        models_dir = load_settings().paths.models_dir
        models = select_models(args.only, is_apple_silicon())
    except (ConfigError, DownloadError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"Models folder: {models_dir}", flush=True)
    models_dir.mkdir(parents=True, exist_ok=True)
    for model in models:
        try:
            folder = download_model(model, models_dir)
        except DownloadError as error:
            print(f"error: {error}", file=sys.stderr)
            print("Run the script again to resume.", file=sys.stderr)
            return 1
        print(f"{model.name}: {format_size(folder_size(folder))} in {folder}", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
