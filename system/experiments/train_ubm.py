"""Train the universal background model (UBM) of the GMM-UBM speaker encoder.

The UBM is a diagonal-covariance Gaussian mixture fitted on the MFCC frames of many speakers
(Reynolds, Quatieri and Dunn, "Speaker Verification Using Adapted Gaussian Mixture Models",
Digital Signal Processing, 2000). It is trained only on the bona fide clips of the public
ASVspoof 2019 logical access dataset, downloaded by `scripts/download_datasets.py` into
`<data_dir>/datasets/asvspoof2019-la/`. The script reads nothing else: the recordings of our
volunteers, in `<data_dir>/recordings/`, are never used, so the UBM knows none of the test
speakers. Frames come from `extract_features` of the encoder, so training and verification
describe clips in exactly the same way, and the result is written with `save_ubm` to
`<models_dir>/ubm/ubm.npz`, where the encoder reads it.

Run it from `system/backend/` so that the settings and the libraries are available:

    uv run python ../experiments/train_ubm.py
    uv run python ../experiments/train_ubm.py --components 256 --partitions train
"""

from __future__ import annotations

import argparse
import math
import sys
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

import numpy as np
import soundfile as sf
from numpy.typing import NDArray

from sesame.adapters.speaker.gmm_ubm import (
    MfccSettings,
    UbmInvalidError,
    default_ubm_path,
    extract_features,
    save_ubm,
)
from sesame.config import ConfigError, load_settings
from sesame.domain.models import AudioClip, ModelError
from sesame.ports.speaker import SpeakerEncoderError

DESCRIPTION: Final = "Train the UBM of the GMM-UBM speaker encoder on ASVspoof 2019 LA."

# Layout of LA.zip once extracted by `scripts/download_datasets.py`.
DATASET_FOLDER: Final = Path("datasets") / "asvspoof2019-la" / "LA"
PROTOCOLS_FOLDER: Final = "ASVspoof2019_LA_cm_protocols"
AUDIO_FOLDER: Final = "flac"
AUDIO_SUFFIX: Final = ".flac"
# Audio folder and countermeasure protocol of every partition. Each protocol line reads
# `speaker utterance - attack key`, with key `bonafide` for genuine speech.
PARTITIONS: Final[dict[str, tuple[str, str]]] = {
    "train": ("ASVspoof2019_LA_train", "ASVspoof2019.LA.cm.train.trn.txt"),
    "dev": ("ASVspoof2019_LA_dev", "ASVspoof2019.LA.cm.dev.trl.txt"),
    "eval": ("ASVspoof2019_LA_eval", "ASVspoof2019.LA.cm.eval.trl.txt"),
}
BONA_FIDE_KEY: Final = "bonafide"
PROTOCOL_FIELDS: Final = 5

# Defaults of the command-line options. 512 components and about a million frames keep
# training within tens of minutes on a laptop CPU; Reynolds et al. (2000) used 2048 components
# on far more data, which is out of reach here. The MFCC settings are the usual ones for
# speaker recognition: 25 ms frames every 10 ms, 19 coefficients without the energy, as in
# Reynolds et al. (2000), 40 mel filters and deltas over 9 frames.
DEFAULT_PARTITIONS: Final = ("train", "dev")
DEFAULT_COMPONENTS: Final = 512
DEFAULT_MAX_FRAMES: Final = 1_000_000
DEFAULT_MAX_ITERATIONS: Final = 100
DEFAULT_SEED: Final = 0
DEFAULT_N_MFCC: Final = 19
DEFAULT_N_MELS: Final = 40
DEFAULT_FRAME_S: Final = 0.025
DEFAULT_HOP_S: Final = 0.01
DEFAULT_DELTA_WIDTH: Final = 9
# Clips are passed to the encoder as little-endian float32, the format of `AudioClip`.
CLIP_DTYPE: Final = "<f4"
BYTES_PER_MEGABYTE: Final = 1024 * 1024

Frames = NDArray[np.float64]


class TrainingError(Exception):
    """Raised when the UBM cannot be trained or saved."""


@dataclass(frozen=True)
class TrainingSummary:
    """What a training run produced.

    Attributes:
        path: The UBM file written.
        clips: Clips whose frames were used.
        skipped: Clips left out because they were too short to describe.
        frames: Frames the mixture was fitted on.
        seconds: Wall-clock time of feature extraction and fitting, in seconds.
        size_bytes: Size of the UBM file, in bytes.
        converged: Whether the EM iterations converged before the limit.
    """

    path: Path
    clips: int
    skipped: int
    frames: int
    seconds: float
    size_bytes: int
    converged: bool


def dataset_dir(data_dir: Path) -> Path:
    """Return the folder of the extracted ASVspoof 2019 LA dataset.

    Args:
        data_dir: The shared data folder of the settings.

    Returns:
        The path `<data_dir>/datasets/asvspoof2019-la/LA`.
    """
    return data_dir / DATASET_FOLDER


def bona_fide_clips(dataset: Path, partitions: Sequence[str]) -> list[Path]:
    """List the genuine clips of the chosen partitions, as their protocols declare them.

    Args:
        dataset: Folder from `dataset_dir`.
        partitions: Names from `PARTITIONS`, each used once.

    Returns:
        The FLAC files of the bona fide utterances, sorted, so runs are reproducible.

    Raises:
        TrainingError: If a partition is unknown, a protocol or a listed clip is missing, a
            protocol line is malformed, or no bona fide clip is found.
    """
    clips: list[Path] = []
    for partition in dict.fromkeys(partitions):
        if partition not in PARTITIONS:
            raise TrainingError(f"Unknown partition {partition!r}, expected one of {PARTITIONS}.")
        audio_folder, protocol_name = PARTITIONS[partition]
        protocol = dataset / PROTOCOLS_FOLDER / protocol_name
        if not protocol.is_file():
            raise TrainingError(
                f"Protocol {protocol} not found: download the dataset with "
                "`scripts/download_datasets.py --only asvspoof2019-la`."
            )
        audio = dataset / audio_folder / AUDIO_FOLDER
        for number, line in enumerate(protocol.read_text(encoding="utf-8").splitlines(), 1):
            fields = line.split()
            if not fields:
                continue
            if len(fields) != PROTOCOL_FIELDS:
                raise TrainingError(
                    f"{protocol}, line {number}: expected {PROTOCOL_FIELDS} fields."
                )
            if fields[-1] != BONA_FIDE_KEY:
                continue
            clip = audio / f"{fields[1]}{AUDIO_SUFFIX}"
            if not clip.is_file():
                raise TrainingError(f"Clip {clip} listed in {protocol} is missing.")
            clips.append(clip)
    if not clips:
        raise TrainingError(f"No bona fide clip found in the partitions {list(partitions)}.")
    return sorted(clips)


def read_clip(path: Path) -> AudioClip:
    """Read an audio file as a mono clip.

    Args:
        path: A FLAC (or any format soundfile reads) file.

    Returns:
        The clip at the file's own sample rate; several channels are averaged.

    Raises:
        TrainingError: If the file cannot be read.
    """
    try:
        data, sample_rate = cast(
            "tuple[NDArray[np.float32], int]",
            sf.read(str(path), dtype="float32", always_2d=True),  # pyright: ignore[reportUnknownMemberType]
        )
    except (OSError, RuntimeError, sf.LibsndfileError) as error:
        raise TrainingError(f"Cannot read {path}: {error}") from error
    mono = data.mean(axis=1).astype(CLIP_DTYPE)
    try:
        return AudioClip(samples=mono.tobytes(), sample_rate_hz=int(sample_rate))
    except ModelError as error:
        raise TrainingError(f"Cannot use {path}: {error}") from error


def collect_frames(
    clips: Sequence[Path],
    features: MfccSettings,
    max_frames: int,
    rng: np.random.Generator,
) -> tuple[Frames, int]:
    """Extract the feature frames of the clips, capped to a total number.

    Every clip may give at most `ceil(max_frames / clips)` frames, drawn at random from its
    own: memory stays bounded and every clip, so every speaker, is represented instead of the
    first clips filling the budget.

    Args:
        clips: Audio files to describe.
        features: MFCC settings, the same ones saved with the UBM.
        max_frames: Upper bound on the frames returned, positive.
        rng: Source of the random frame choice.

    Returns:
        The frames, shape (frames, `features.feature_dim`), and the number of clips skipped
        because they were too short or empty.

    Raises:
        TrainingError: If a clip cannot be read or no clip gives any frame.
    """
    quota = math.ceil(max_frames / len(clips))
    parts: list[Frames] = []
    skipped = 0
    for clip_path in clips:
        try:
            frames = extract_features(read_clip(clip_path), features)
        except SpeakerEncoderError:
            # A clip too short for the delta window says nothing about speech in general.
            skipped += 1
            continue
        if frames.shape[0] > quota:
            chosen = np.sort(rng.choice(frames.shape[0], size=quota, replace=False))
            frames = frames[chosen]
        parts.append(frames)
    if not parts:
        raise TrainingError("No clip was long enough to give feature frames.")
    return np.vstack(parts)[:max_frames], skipped


def fit_mixture(frames: Frames, components: int, max_iterations: int, seed: int) -> Any:  # noqa: ANN401
    """Fit a diagonal-covariance Gaussian mixture by expectation-maximization.

    Args:
        frames: Training frames, shape (frames, feature_dim).
        components: Number of Gaussians, positive and at most the number of frames.
        max_iterations: Upper bound on the EM iterations, positive.
        seed: Seed of the initialization, so a run can be repeated.

    Returns:
        The fitted scikit-learn `GaussianMixture`.

    Raises:
        TrainingError: If there are fewer frames than components.
    """
    from sklearn.mixture import GaussianMixture  # pyright: ignore[reportMissingTypeStubs]

    if frames.shape[0] < components:
        raise TrainingError(
            f"{frames.shape[0]} frames cannot train {components} components: use fewer "
            "components or more data."
        )
    # Initialized with k-means++ seeds rather than a full k-means: on a million frames and
    # hundreds of components the full k-means would take longer than EM itself.
    mixture = cast(
        Any,
        GaussianMixture(
            n_components=components,
            covariance_type="diag",
            max_iter=max_iterations,
            init_params="k-means++",
            random_state=seed,
        ),
    )
    mixture.fit(frames)
    return mixture


def train_ubm(
    clips: Sequence[Path],
    output: Path,
    features: MfccSettings,
    components: int,
    max_frames: int,
    max_iterations: int,
    seed: int,
) -> TrainingSummary:
    """Train a UBM on the clips and save it with its MFCC settings.

    Args:
        clips: Bona fide audio files from `bona_fide_clips`.
        output: The UBM file to write.
        features: MFCC settings of the frames.
        components: Number of Gaussians, positive.
        max_frames: Upper bound on the training frames, positive.
        max_iterations: Upper bound on the EM iterations, positive.
        seed: Seed of the frame choice and of the initialization.

    Returns:
        What was trained and how long it took.

    Raises:
        TrainingError: If the frames cannot be extracted, the mixture cannot be fitted or the
            result is not a valid UBM.
    """
    start = time.perf_counter()
    rng = np.random.default_rng(seed)
    frames, skipped = collect_frames(clips, features, max_frames, rng)
    print(f"Fitting {components} components on {frames.shape[0]} frames...", flush=True)
    mixture = fit_mixture(frames, components, max_iterations, seed)
    seconds = time.perf_counter() - start
    try:
        save_ubm(output, mixture, features)
    except UbmInvalidError as error:
        raise TrainingError(f"The trained mixture is not a valid UBM: {error}") from error
    return TrainingSummary(
        path=output,
        clips=len(clips) - skipped,
        skipped=skipped,
        frames=int(frames.shape[0]),
        seconds=seconds,
        size_bytes=output.stat().st_size,
        converged=bool(mixture.converged_),
    )


def positive_int(text: str) -> int:
    """Parse a strictly positive integer option.

    Args:
        text: The value typed on the command line.

    Returns:
        The integer.

    Raises:
        argparse.ArgumentTypeError: If the value is not an integer above zero.
    """
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from error
    if value <= 0:
        raise argparse.ArgumentTypeError(f"{value} is not positive")
    return value


def positive_float(text: str) -> float:
    """Parse a strictly positive, finite number option.

    Args:
        text: The value typed on the command line.

    Returns:
        The number.

    Raises:
        argparse.ArgumentTypeError: If the value is not a finite number above zero.
    """
    try:
        value = float(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a number") from error
    if not math.isfinite(value) or value <= 0:
        raise argparse.ArgumentTypeError(f"{value} is not a positive number")
    return value


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    """Read the command-line options.

    Args:
        argv: Arguments without the program name; None reads `sys.argv`.

    Returns:
        The parsed options.
    """
    parser = argparse.ArgumentParser(
        description=DESCRIPTION, formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    parser.add_argument(
        "--partitions",
        nargs="+",
        choices=tuple(PARTITIONS),
        default=list(DEFAULT_PARTITIONS),
        help="ASVspoof 2019 LA partitions whose bona fide clips are used",
    )
    parser.add_argument(
        "--components", type=positive_int, default=DEFAULT_COMPONENTS, help="Gaussians in the UBM"
    )
    parser.add_argument(
        "--max-frames",
        type=positive_int,
        default=DEFAULT_MAX_FRAMES,
        help="upper bound on the training frames, spread evenly over the clips",
    )
    parser.add_argument(
        "--max-iterations",
        type=positive_int,
        default=DEFAULT_MAX_ITERATIONS,
        help="upper bound on the EM iterations",
    )
    parser.add_argument(
        "--seed", type=int, default=DEFAULT_SEED, help="seed of frame choice and initialization"
    )
    parser.add_argument(
        "--n-mfcc",
        type=positive_int,
        default=DEFAULT_N_MFCC,
        help="cepstral coefficients per frame, without the zeroth (energy)",
    )
    parser.add_argument(
        "--n-mels", type=positive_int, default=DEFAULT_N_MELS, help="filters of the mel bank"
    )
    parser.add_argument(
        "--frame-s",
        type=positive_float,
        default=DEFAULT_FRAME_S,
        help="length of an analysis frame, in seconds",
    )
    parser.add_argument(
        "--hop-s",
        type=positive_float,
        default=DEFAULT_HOP_S,
        help="step between frames, in seconds",
    )
    parser.add_argument(
        "--delta-width",
        type=positive_int,
        default=DEFAULT_DELTA_WIDTH,
        help="frames over which the deltas are computed, odd and at least 3",
    )
    parser.add_argument(
        "--overwrite",
        action="store_true",
        help="replace an existing UBM; voiceprints enrolled with the old one become useless",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Train the UBM and report where it was saved, how long it took and its size.

    Args:
        argv: Arguments without the program name; None reads `sys.argv`.

    Returns:
        The exit status: 0 on success, 1 on failure.
    """
    args = parse_args(argv)
    try:
        settings = load_settings()
        features = MfccSettings(
            sample_rate_hz=settings.audio.sample_rate_hz,
            n_mfcc=cast(int, args.n_mfcc),
            n_mels=cast(int, args.n_mels),
            frame_s=cast(float, args.frame_s),
            hop_s=cast(float, args.hop_s),
            delta_width=cast(int, args.delta_width),
        )
        output = default_ubm_path(settings.paths)
        if output.exists() and not args.overwrite:
            raise TrainingError(
                f"A UBM already exists at {output}: pass --overwrite to replace it, then "
                "enroll every user again."
            )
        clips = bona_fide_clips(
            dataset_dir(settings.paths.data_dir), cast("list[str]", args.partitions)
        )
        print(f"Training on {len(clips)} bona fide clips of ASVspoof 2019 LA.", flush=True)
        summary = train_ubm(
            clips,
            output,
            features,
            components=cast(int, args.components),
            max_frames=cast(int, args.max_frames),
            max_iterations=cast(int, args.max_iterations),
            seed=cast(int, args.seed),
        )
    except (ConfigError, UbmInvalidError, TrainingError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    if summary.skipped:
        print(f"Skipped {summary.skipped} clips too short for the delta window.")
    if not summary.converged:
        print("Warning: EM stopped at --max-iterations before converging.")
    print(f"Saved the UBM to {summary.path}")
    print(f"Training time: {summary.seconds:.1f} s")
    print(f"Size: {summary.size_bytes / BYTES_PER_MEGABYTE:.2f} MB ({summary.size_bytes} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
