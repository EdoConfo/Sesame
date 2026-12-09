"""Evaluate the AASIST spoof detector on the ASVspoof 2019 logical access benchmark.

Every clip of the evaluation partition of ASVspoof 2019 LA, downloaded by
`scripts/download_datasets.py` into `<data_dir>/datasets/asvspoof2019-la/`, is scored by the
AASIST adapter of the system (`sesame/adapters/antispoof/aasist.py`), exactly as a
verification would score it. The bona fide probabilities give the equal error rate (EER), the
APCER and BPCER of ISO/IEC 30107-3 at the configured threshold (`antispoof.threshold`), the
same figures for each attack, and a comparison with the EER published for AASIST (Jung et al.,
"AASIST: Audio Anti-Spoofing using Integrated Spectro-Temporal Graph Attention Networks",
ICASSP 2022).

Scores are cached in the ignored `runs/asvspoof/` folder next to this script, so an interrupted
run resumes where it stopped. Figures are written as PDF to
`assets/generated/figures/asvspoof/` and the numbers as LaTeX macros and tables to
`assets/generated/results/asvspoof.tex`. Only utterance identifiers, attack labels and scores
are written: no audio and nothing about the speakers.

Run it from `system/backend/` so that the settings and the libraries are available:

    uv run python ../experiments/asvspoof.py
    uv run python ../experiments/asvspoof.py --limit 200
"""

from __future__ import annotations

import argparse
import sys
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, cast

import numpy as np
import soundfile as sf
from latex_export import LatexExportError, write_results
from metrics import MetricsError, apcer, bpcer, det_points, eer
from numpy.typing import NDArray

from sesame.adapters.antispoof.aasist import AasistSpoofDetector
from sesame.config import ConfigError, load_settings
from sesame.domain.models import AudioClip, ModelError
from sesame.ports.antispoof import SpoofDetectorError

DESCRIPTION: Final = "Evaluate AASIST on the evaluation partition of ASVspoof 2019 LA."

# Layout of LA.zip once extracted by `scripts/download_datasets.py`. Each line of the
# countermeasure protocol reads `speaker utterance - attack key`: the attack is `-` and the key
# `bonafide` for genuine speech, the attack is A07 to A19 and the key `spoof` otherwise.
DATASET_FOLDER: Final = Path("datasets") / "asvspoof2019-la" / "LA"
PROTOCOL: Final = Path("ASVspoof2019_LA_cm_protocols") / "ASVspoof2019.LA.cm.eval.trl.txt"
AUDIO_FOLDER: Final = Path("ASVspoof2019_LA_eval") / "flac"
AUDIO_SUFFIX: Final = ".flac"
PROTOCOL_FIELDS: Final = 5
BONA_FIDE_KEY: Final = "bonafide"
SPOOF_KEY: Final = "spoof"
BONA_FIDE_ATTACK: Final = "-"

# Pooled EER of AASIST on the ASVspoof 2019 LA evaluation partition, in percent, as published
# by Jung et al. (2022), table 2, for the same weights the adapter loads.
PUBLISHED_EER_PERCENT: Final = 0.83
PUBLISHED_SOURCE: Final = "Jung et al., ICASSP 2022"

EXPERIMENTS_DIR: Final = Path(__file__).resolve().parent
REPOSITORY_DIR: Final = EXPERIMENTS_DIR.parents[1]
RUNS_DIR: Final = EXPERIMENTS_DIR / "runs" / "asvspoof"
SCORES_FILE: Final = "scores_eval.tsv"
FIGURES_DIR: Final = REPOSITORY_DIR / "assets" / "generated" / "figures" / "asvspoof"
RESULTS_FILE: Final = REPOSITORY_DIR / "assets" / "generated" / "results" / "asvspoof.tex"

# Clips are passed to the detector as little-endian float32, the format of `AudioClip`.
CLIP_DTYPE: Final = "<f4"
PERCENT: Final = 100.0
# Cached scores are flushed to disk this often, so an interruption loses little work.
FLUSH_EVERY: Final = 100
PROGRESS_EVERY: Final = 1000
# Decimals of the exported numbers: rates in percent and probability thresholds.
PERCENT_FORMAT: Final = ".2f"
THRESHOLD_FORMAT: Final = ".4f"
SCORE_FORMAT: Final = ".8f"
# Probability axis of the score histogram, in [0, 1].
HISTOGRAM_BINS: Final = 50
# Error rates shown on the DET axes, in percent, and the plot's clipping margin.
DET_TICKS_PERCENT: Final = (0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 20.0, 40.0)
DET_CLIP: Final = 1e-4
FIGURE_SIZE_IN: Final = (4.5, 3.5)


class ExperimentError(Exception):
    """Raised when the dataset, the cached scores or the outputs cannot be used."""


@dataclass(frozen=True)
class Trial:
    """One clip of the evaluation protocol.

    Attributes:
        utterance: Identifier of the clip, such as `LA_E_2834763`.
        attack: Attack identifier (`A07` to `A19`), or `-` for bona fide speech.
        bonafide: Whether the clip is genuine speech.
    """

    utterance: str
    attack: str
    bonafide: bool


@dataclass(frozen=True)
class AttackResult:
    """Error rates against one attack, all bona fide clips included.

    Attributes:
        attack: Attack identifier, `A07` to `A19`.
        trials: Spoofed clips of this attack that were scored.
        eer: Equal error rate of bona fide clips against this attack, in [0, 1].
        apcer: Share of this attack accepted at the configured threshold, in [0, 1].
    """

    attack: str
    trials: int
    eer: float
    apcer: float


@dataclass(frozen=True)
class Evaluation:
    """Results on the whole evaluation partition.

    Attributes:
        bonafide_trials: Bona fide clips scored.
        spoof_trials: Spoofed clips scored.
        skipped: Clips the detector refused, too short to be checked.
        eer: Pooled equal error rate, in [0, 1].
        eer_threshold: Bona fide probability at the EER, in [0, 1].
        threshold: Configured threshold `antispoof.threshold`, in [0, 1].
        apcer: Share of all attacks accepted at `threshold`, in [0, 1].
        bpcer: Share of bona fide clips rejected at `threshold`, in [0, 1].
        apcer_at_eer: Share of all attacks accepted at `eer_threshold`, in [0, 1].
        bpcer_at_eer: Share of bona fide clips rejected at `eer_threshold`, in [0, 1].
        attacks: Results for each attack, sorted by identifier.
    """

    bonafide_trials: int
    spoof_trials: int
    skipped: int
    eer: float
    eer_threshold: float
    threshold: float
    apcer: float
    bpcer: float
    apcer_at_eer: float
    bpcer_at_eer: float
    attacks: tuple[AttackResult, ...]

    @property
    def worst_attack(self) -> AttackResult:
        """Return the attack with the highest APCER, as ISO/IEC 30107-3 reports the worst case."""
        return max(self.attacks, key=lambda result: (result.apcer, result.attack))


Scores = dict[str, float]
FloatArray = NDArray[np.float64]


def read_protocol(dataset: Path) -> list[Trial]:
    """Read the trials of the evaluation partition from its countermeasure protocol.

    Args:
        dataset: The folder `<data_dir>/datasets/asvspoof2019-la/LA`.

    Returns:
        The trials in protocol order.

    Raises:
        ExperimentError: If the protocol is missing, a line is malformed, or no trial is found.
    """
    protocol = dataset / PROTOCOL
    if not protocol.is_file():
        raise ExperimentError(
            f"Protocol {protocol} not found: download the dataset with "
            "`scripts/download_datasets.py --only asvspoof2019-la`."
        )
    trials: list[Trial] = []
    for number, line in enumerate(protocol.read_text(encoding="utf-8").splitlines(), 1):
        fields = line.split()
        if not fields:
            continue
        if len(fields) != PROTOCOL_FIELDS or fields[-1] not in (BONA_FIDE_KEY, SPOOF_KEY):
            raise ExperimentError(f"{protocol}, line {number}: malformed trial.")
        bonafide = fields[-1] == BONA_FIDE_KEY
        if bonafide != (fields[3] == BONA_FIDE_ATTACK):
            raise ExperimentError(f"{protocol}, line {number}: attack and key disagree.")
        trials.append(Trial(utterance=fields[1], attack=fields[3], bonafide=bonafide))
    if not trials:
        raise ExperimentError(f"No trial found in {protocol}.")
    return trials


def read_clip(path: Path) -> AudioClip:
    """Read an audio file as a mono clip.

    Args:
        path: A FLAC (or any format soundfile reads) file.

    Returns:
        The clip at the file's own sample rate; several channels are averaged.

    Raises:
        ExperimentError: If the file cannot be read.
    """
    try:
        data, sample_rate = cast(
            "tuple[NDArray[np.float32], int]",
            sf.read(str(path), dtype="float32", always_2d=True),  # pyright: ignore[reportUnknownMemberType]
        )
    except (OSError, RuntimeError, sf.LibsndfileError) as error:
        raise ExperimentError(f"Cannot read {path}: {error}") from error
    mono = data.mean(axis=1).astype(CLIP_DTYPE)
    try:
        return AudioClip(samples=mono.tobytes(), sample_rate_hz=int(sample_rate))
    except ModelError as error:
        raise ExperimentError(f"Cannot use {path}: {error}") from error


def load_scores(path: Path) -> tuple[Scores, set[str]]:
    """Read the scores cached by an earlier run.

    Each line holds an utterance and its bona fide probability, or `skipped` for a clip the
    detector refused.

    Args:
        path: The cache file; it may not exist yet.

    Returns:
        The cached scores by utterance, and the utterances that were skipped.

    Raises:
        ExperimentError: If a line is malformed.
    """
    scores: Scores = {}
    skipped: set[str] = set()
    if not path.is_file():
        return scores, skipped
    for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        fields = line.split("\t")
        if len(fields) != 2:
            # A run killed while writing leaves a partial last line: score that clip again.
            continue
        utterance, value = fields
        if value == "skipped":
            skipped.add(utterance)
            continue
        try:
            score = float(value)
        except ValueError as error:
            raise ExperimentError(f"{path}, line {number}: {value!r} is not a score.") from error
        if not 0.0 <= score <= 1.0:
            raise ExperimentError(f"{path}, line {number}: {score} is outside [0, 1].")
        scores[utterance] = score
    return scores, skipped


def score_trials(
    trials: Sequence[Trial],
    audio: Path,
    score: Callable[[AudioClip], float],
    cache: Path,
) -> tuple[Scores, set[str]]:
    """Score every trial not already in the cache, appending each result to it.

    Args:
        trials: Trials from `read_protocol`.
        audio: Folder of the FLAC clips.
        score: Returns the bona fide probability of a clip, in [0, 1]; raises
            `SpoofDetectorError` for a clip it cannot check.
        cache: File of the cached scores, created if missing.

    Returns:
        The scores of the trials by utterance, and the utterances the detector refused.

    Raises:
        ExperimentError: If a clip is missing or cannot be read, or the cache is malformed.
    """
    scores, skipped = load_scores(cache)
    pending = [t for t in trials if t.utterance not in scores and t.utterance not in skipped]
    if len(pending) < len(trials):
        print(f"Reusing {len(trials) - len(pending)} cached scores from {cache}.", flush=True)
    cache.parent.mkdir(parents=True, exist_ok=True)
    start = time.perf_counter()
    with cache.open("a", encoding="utf-8") as output:
        for done, trial in enumerate(pending, 1):
            clip_path = audio / f"{trial.utterance}{AUDIO_SUFFIX}"
            if not clip_path.is_file():
                raise ExperimentError(f"Clip {clip_path} listed in the protocol is missing.")
            try:
                value = score(read_clip(clip_path))
            except SpoofDetectorError:
                skipped.add(trial.utterance)
                output.write(f"{trial.utterance}\tskipped\n")
            else:
                scores[trial.utterance] = value
                output.write(f"{trial.utterance}\t{value:{SCORE_FORMAT}}\n")
            if done % FLUSH_EVERY == 0:
                output.flush()
            if done % PROGRESS_EVERY == 0 or done == len(pending):
                elapsed = time.perf_counter() - start
                remaining = elapsed / done * (len(pending) - done)
                print(
                    f"Scored {done}/{len(pending)} clips, {remaining / 60:.0f} min left.",
                    flush=True,
                )
    return scores, skipped


def split_scores(
    trials: Sequence[Trial], scores: Mapping[str, float]
) -> tuple[FloatArray, dict[str, FloatArray]]:
    """Separate the scores of bona fide clips from those of each attack.

    Args:
        trials: Trials of the protocol; those without a score are left out.
        scores: Bona fide probabilities by utterance.

    Returns:
        The bona fide scores, and the spoof scores of each attack, sorted by attack.

    Raises:
        ExperimentError: If there are no bona fide or no spoofed scores.
    """
    bonafide: list[float] = []
    attacks: dict[str, list[float]] = {}
    for trial in trials:
        if trial.utterance not in scores:
            continue
        value = scores[trial.utterance]
        if trial.bonafide:
            bonafide.append(value)
        else:
            attacks.setdefault(trial.attack, []).append(value)
    if not bonafide or not attacks:
        raise ExperimentError("Both bona fide and spoofed clips are needed to evaluate.")
    return (
        np.asarray(bonafide, dtype=np.float64),
        {name: np.asarray(attacks[name], dtype=np.float64) for name in sorted(attacks)},
    )


def evaluate(
    bonafide: FloatArray, attacks: Mapping[str, FloatArray], threshold: float, skipped: int
) -> Evaluation:
    """Compute the pooled and per-attack error rates.

    Args:
        bonafide: Bona fide probabilities of the genuine clips.
        attacks: Bona fide probabilities of the spoofed clips, by attack.
        threshold: Configured decision threshold, in [0, 1].
        skipped: Clips the detector refused.

    Returns:
        The evaluation.

    Raises:
        MetricsError: If the scores cannot be evaluated.
    """
    spoof = np.concatenate(list(attacks.values()))
    pooled = eer(bonafide, spoof)
    per_attack = tuple(
        AttackResult(
            attack=name,
            trials=int(values.size),
            eer=eer(bonafide, values).eer,
            apcer=apcer(values, threshold),
        )
        for name, values in attacks.items()
    )
    return Evaluation(
        bonafide_trials=int(bonafide.size),
        spoof_trials=int(spoof.size),
        skipped=skipped,
        eer=pooled.eer,
        eer_threshold=pooled.threshold,
        threshold=threshold,
        apcer=apcer(spoof, threshold),
        bpcer=bpcer(bonafide, threshold),
        apcer_at_eer=apcer(spoof, pooled.threshold),
        bpcer_at_eer=bpcer(bonafide, pooled.threshold),
        attacks=per_attack,
    )


def percent(rate: float) -> str:
    """Format a rate in [0, 1] as a percentage with the exported precision.

    Args:
        rate: A rate in [0, 1].

    Returns:
        The percentage, without the sign, such as `0.83`.
    """
    return format(rate * PERCENT, PERCENT_FORMAT)


def write_latex(result: Evaluation, path: Path) -> Path:
    r"""Write every number of the evaluation as LaTeX macros and tables.

    Rates are in percent. The macros all start with `asvspoof`, such as `\asvspoofEer`.

    Args:
        result: The evaluation.
        path: The `.tex` file to write.

    Returns:
        The file written.

    Raises:
        LatexExportError: If a value cannot be exported.
    """
    worst = result.worst_attack
    values: dict[str, float | str] = {
        "asvspoof_eer": percent(result.eer),
        "asvspoof_published_eer": format(PUBLISHED_EER_PERCENT, PERCENT_FORMAT),
        "asvspoof_eer_difference": format(
            result.eer * PERCENT - PUBLISHED_EER_PERCENT, PERCENT_FORMAT
        ),
        "asvspoof_eer_threshold": format(result.eer_threshold, THRESHOLD_FORMAT),
        "asvspoof_threshold": format(result.threshold, THRESHOLD_FORMAT),
        "asvspoof_apcer": percent(result.apcer),
        "asvspoof_bpcer": percent(result.bpcer),
        "asvspoof_apcer_at_eer": percent(result.apcer_at_eer),
        "asvspoof_bpcer_at_eer": percent(result.bpcer_at_eer),
        "asvspoof_worst_attack": worst.attack,
        "asvspoof_worst_apcer": percent(worst.apcer),
        "asvspoof_bonafide_trials": str(result.bonafide_trials),
        "asvspoof_spoof_trials": str(result.spoof_trials),
        "asvspoof_skipped_trials": str(result.skipped),
    }
    tables: dict[str, list[list[str]]] = {
        # Columns: attack, spoofed clips, EER (%), APCER at the configured threshold (%).
        "asvspoof_attack_table": [
            [item.attack, str(item.trials), percent(item.eer), percent(item.apcer)]
            for item in result.attacks
        ],
        # Columns: system, pooled EER (%).
        "asvspoof_comparison_table": [
            [f"AASIST ({PUBLISHED_SOURCE})", format(PUBLISHED_EER_PERCENT, PERCENT_FORMAT)],
            ["AASIST in Sesame", percent(result.eer)],
        ],
    }
    return write_results(path, values, tables)


def _save(figure: Any, path: Path) -> None:  # noqa: ANN401
    """Save a figure as PDF without a creation date, so reruns give the same file.

    Args:
        figure: A matplotlib figure.
        path: The PDF file to write.
    """
    import matplotlib.pyplot as plt

    figure.tight_layout()
    figure.savefig(path, format="pdf", metadata={"CreationDate": None})
    plt.close(figure)


def plot_det(bonafide: FloatArray, spoof: FloatArray, result: Evaluation, path: Path) -> None:
    """Plot the detection error tradeoff curve, with the EER and the configured threshold.

    Args:
        bonafide: Bona fide probabilities of the genuine clips.
        spoof: Bona fide probabilities of all spoofed clips.
        result: The evaluation, for the marked operating points.
        path: The PDF file to write.
    """
    import matplotlib.pyplot as plt

    curve = det_points(bonafide, spoof, clip_eps=DET_CLIP)
    figure, axes = plt.subplots(figsize=FIGURE_SIZE_IN)
    axes.plot(curve.far_normal_deviate, curve.frr_normal_deviate, color="black", linewidth=1)
    deviate = curve_deviate()
    axes.plot(
        deviate(result.eer),
        deviate(result.eer),
        "o",
        color="tab:blue",
        label=f"EER {percent(result.eer)}%",
    )
    axes.plot(
        deviate(result.apcer),
        deviate(result.bpcer),
        "s",
        color="tab:red",
        label=f"Threshold {format(result.threshold, THRESHOLD_FORMAT)}",
    )
    ticks = [deviate(value / PERCENT) for value in DET_TICKS_PERCENT]
    labels = [f"{value:g}" for value in DET_TICKS_PERCENT]
    axes.set_xticks(ticks, labels)
    axes.set_yticks(ticks, labels)
    axes.set_xlim(ticks[0], ticks[-1])
    axes.set_ylim(ticks[0], ticks[-1])
    axes.set_xlabel("APCER (%)")
    axes.set_ylabel("BPCER (%)")
    axes.grid(True, linewidth=0.3)
    axes.legend(loc="upper right")
    _save(figure, path)


def curve_deviate() -> Callable[[float], float]:
    """Return the probit transform of the DET axes, clipped like `det_points`.

    Returns:
        A function from an error rate in [0, 1] to its standard normal deviate.
    """
    from statistics import NormalDist

    normal = NormalDist()
    return lambda rate: normal.inv_cdf(min(1.0 - DET_CLIP, max(DET_CLIP, rate)))


def plot_scores(bonafide: FloatArray, spoof: FloatArray, result: Evaluation, path: Path) -> None:
    """Plot the score distributions of bona fide and spoofed clips, with both thresholds.

    Args:
        bonafide: Bona fide probabilities of the genuine clips.
        spoof: Bona fide probabilities of all spoofed clips.
        result: The evaluation, for the thresholds.
        path: The PDF file to write.
    """
    import matplotlib.pyplot as plt

    bins = cast("list[float]", np.linspace(0.0, 1.0, HISTOGRAM_BINS + 1).tolist())
    figure, axes = plt.subplots(figsize=FIGURE_SIZE_IN)
    # Densities, not counts: there are about nine spoofed clips for each bona fide one.
    axes.hist(spoof, bins=bins, density=True, alpha=0.6, color="tab:red", label="Spoof")
    axes.hist(bonafide, bins=bins, density=True, alpha=0.6, color="tab:blue", label="Bona fide")
    axes.axvline(result.threshold, color="black", linestyle="--", linewidth=1, label="Threshold")
    axes.axvline(result.eer_threshold, color="grey", linestyle=":", linewidth=1, label="EER")
    axes.set_yscale("log")
    axes.set_xlabel("Bona fide probability")
    axes.set_ylabel("Density")
    axes.legend(loc="upper center")
    _save(figure, path)


def plot_attacks(result: Evaluation, path: Path) -> None:
    """Plot the EER and the APCER against each attack.

    Args:
        result: The evaluation.
        path: The PDF file to write.
    """
    import matplotlib.pyplot as plt

    names = [item.attack for item in result.attacks]
    positions = np.arange(len(names))
    width = 0.4
    figure, axes = plt.subplots(figsize=FIGURE_SIZE_IN)
    axes.bar(
        positions - width / 2,
        [item.eer * PERCENT for item in result.attacks],
        width,
        color="tab:blue",
        label="EER",
    )
    axes.bar(
        positions + width / 2,
        [item.apcer * PERCENT for item in result.attacks],
        width,
        color="tab:red",
        label="APCER",
    )
    axes.set_xticks(positions, names, rotation=45)
    axes.set_ylabel("Error rate (%)")
    axes.legend(loc="upper left")
    _save(figure, path)


def write_figures(
    bonafide: FloatArray, attacks: Mapping[str, FloatArray], result: Evaluation, folder: Path
) -> list[Path]:
    """Write every figure of the evaluation as PDF.

    Args:
        bonafide: Bona fide probabilities of the genuine clips.
        attacks: Bona fide probabilities of the spoofed clips, by attack.
        result: The evaluation.
        folder: The figures folder, created if missing.

    Returns:
        The files written.
    """
    import matplotlib

    # A file backend: the script also runs on machines without a display.
    matplotlib.use("pdf")
    folder.mkdir(parents=True, exist_ok=True)
    spoof = np.concatenate(list(attacks.values()))
    paths = [folder / "det.pdf", folder / "scores.pdf", folder / "attacks.pdf"]
    plot_det(bonafide, spoof, result, paths[0])
    plot_scores(bonafide, spoof, result, paths[1])
    plot_attacks(result, paths[2])
    return paths


def print_summary(result: Evaluation) -> None:
    """Print the evaluation as a short report.

    Args:
        result: The evaluation.
    """
    print(f"Bona fide clips: {result.bonafide_trials}, spoofed clips: {result.spoof_trials}")
    if result.skipped:
        print(f"Skipped {result.skipped} clips too short to be checked.")
    print(
        f"EER: {percent(result.eer)}% at threshold "
        f"{format(result.eer_threshold, THRESHOLD_FORMAT)} "
        f"(published: {PUBLISHED_EER_PERCENT:{PERCENT_FORMAT}}%, {PUBLISHED_SOURCE})"
    )
    print(
        f"At the configured threshold {format(result.threshold, THRESHOLD_FORMAT)}: "
        f"APCER {percent(result.apcer)}%, BPCER {percent(result.bpcer)}%"
    )
    print("Attack  EER (%)  APCER (%)")
    for item in result.attacks:
        print(f"{item.attack:<6}  {percent(item.eer):>7}  {percent(item.apcer):>9}")


def non_negative_int(text: str) -> int:
    """Parse a non-negative integer option.

    Args:
        text: The value typed on the command line.

    Returns:
        The integer.

    Raises:
        argparse.ArgumentTypeError: If the value is not an integer at least zero.
    """
    try:
        value = int(text)
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not an integer") from error
    if value < 0:
        raise argparse.ArgumentTypeError(f"{value} is negative")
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
        "--limit",
        type=non_negative_int,
        default=0,
        help="score only the first N trials of the protocol, for a quick check; nothing is "
        "written to assets/generated/ (0 scores them all)",
    )
    parser.add_argument(
        "--rescore",
        action="store_true",
        help="ignore the cached scores and score every clip again",
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    """Score the evaluation partition, print the results and export them.

    Args:
        argv: Arguments without the program name; None reads `sys.argv`.

    Returns:
        The exit status: 0 on success, 1 on failure.
    """
    args = parse_args(argv)
    limit = cast(int, args.limit)
    try:
        settings = load_settings()
        dataset = settings.paths.data_dir / DATASET_FOLDER
        trials = read_protocol(dataset)
        if limit:
            trials = trials[:limit]
        # A partial run has its own cache, so it never mixes with the full one.
        cache = RUNS_DIR / (f"limit{limit}_{SCORES_FILE}" if limit else SCORES_FILE)
        if args.rescore:
            cache.unlink(missing_ok=True)
        detector = AasistSpoofDetector(settings.paths, settings.audio)
        print(f"Scoring {len(trials)} clips of ASVspoof 2019 LA eval with {detector.name}.")
        scores, skipped = score_trials(
            trials,
            dataset / AUDIO_FOLDER,
            lambda clip: detector.score(clip).bonafide_prob,
            cache,
        )
        bonafide, attacks = split_scores(trials, scores)
        result = evaluate(bonafide, attacks, settings.antispoof.threshold, len(skipped))
        print_summary(result)
        if limit:
            print("Partial run: nothing written to assets/generated/.")
            return 0
        figures = write_figures(bonafide, attacks, result, FIGURES_DIR)
        results = write_latex(result, RESULTS_FILE)
    except (
        ConfigError,
        SpoofDetectorError,
        ExperimentError,
        MetricsError,
        LatexExportError,
    ) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    for path in (*figures, results):
        print(f"Wrote {path.relative_to(REPOSITORY_DIR).as_posix()}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
