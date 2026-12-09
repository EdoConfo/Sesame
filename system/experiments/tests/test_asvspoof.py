"""Tests for the ASVspoof 2019 LA evaluation, on a tiny synthetic protocol and fake scores."""

from __future__ import annotations

from pathlib import Path

import asvspoof
import numpy as np
import pytest
import soundfile as sf
from asvspoof import (
    AUDIO_FOLDER,
    AUDIO_SUFFIX,
    BONA_FIDE_ATTACK,
    BONA_FIDE_KEY,
    DATASET_FOLDER,
    PROTOCOL,
    SCORES_FILE,
    SPOOF_KEY,
    Evaluation,
    ExperimentError,
    Trial,
    evaluate,
    load_scores,
    main,
    parse_args,
    read_protocol,
    score_trials,
    split_scores,
    write_latex,
)

from sesame.config import (
    CONFIG_ENV_VAR,
    DATA_DIR_ENV_VAR,
    MODELS_DIR_ENV_VAR,
    AudioSettings,
    PathSettings,
)
from sesame.domain.models import AudioClip, SpoofScore
from sesame.ports.antispoof import SpoofDetectorError
from tests.audio_fixtures import DEFAULT_SAMPLE_RATE_HZ, tone

# A quarter of the sample rate puts every sample on a peak or a zero of the sine, so the peak
# of a clip equals the amplitude it was written with, up to the 16-bit rounding of FLAC.
TONE_HZ = DEFAULT_SAMPLE_RATE_HZ / 4
CLIP_S = 0.2
# Shorter than the minimum of the fake detector, which refuses it like AASIST would.
SHORT_CLIP_S = 0.01
MIN_CLIP_S = 0.1
SCORE_DECIMALS = 2
THRESHOLD = 0.5

# Hand-made trials as (utterance, attack, bona fide probability). Bona fide and spoofed clips
# alternate, so the first four trials already hold both classes for a partial run.
TRIALS: tuple[tuple[str, str, float], ...] = (
    ("LA_E_0001", BONA_FIDE_ATTACK, 0.9),
    ("LA_E_0002", "A07", 0.1),
    ("LA_E_0003", BONA_FIDE_ATTACK, 0.8),
    ("LA_E_0004", "A08", 0.6),
    ("LA_E_0005", BONA_FIDE_ATTACK, 0.7),
    ("LA_E_0006", "A07", 0.2),
    ("LA_E_0007", BONA_FIDE_ATTACK, 0.4),
    ("LA_E_0008", "A08", 0.3),
)


def _peak(clip: AudioClip) -> float:
    """Return the peak amplitude of a clip, the score the fake detector gives it."""
    return round(max(abs(value) for value in clip.to_floats()), SCORE_DECIMALS)


class FakeScorer:
    """Scores a clip by its peak amplitude, refuses short clips and counts the clips scored."""

    def __init__(self) -> None:
        """Start with no clip scored."""
        self.calls = 0

    def __call__(self, clip: AudioClip) -> float:
        """Return the peak amplitude of the clip as its bona fide probability.

        Raises:
            SpoofDetectorError: If the clip is too short to be checked.
        """
        self.calls += 1
        if len(clip.to_floats()) < MIN_CLIP_S * clip.sample_rate_hz:
            raise SpoofDetectorError("Clip too short.")
        return _peak(clip)


class FakeDetector:
    """Stands in for the AASIST adapter in `main`, with no weights to load."""

    def __init__(self, paths: PathSettings, audio: AudioSettings) -> None:
        """Ignore the settings: nothing is loaded."""
        del paths, audio
        self.name: str = "fake"

    def score(self, clip: AudioClip) -> SpoofScore:
        """Return the peak amplitude of the clip as its bona fide probability."""
        return SpoofScore(bonafide_prob=_peak(clip))


def _write_clip(audio: Path, utterance: str, amplitude: float, seconds: float = CLIP_S) -> None:
    """Write a synthetic FLAC clip whose peak is the given amplitude."""
    audio.mkdir(parents=True, exist_ok=True)
    samples = tone(TONE_HZ, seconds, amplitude=amplitude)
    path = audio / f"{utterance}{AUDIO_SUFFIX}"
    sf.write(str(path), samples, DEFAULT_SAMPLE_RATE_HZ)  # pyright: ignore[reportUnknownMemberType]


def _write_protocol(dataset: Path, lines: list[str]) -> Path:
    """Write the countermeasure protocol of the evaluation partition."""
    protocol = dataset / PROTOCOL
    protocol.parent.mkdir(parents=True, exist_ok=True)
    protocol.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return protocol


def _protocol_line(utterance: str, attack: str) -> str:
    """Return one protocol line in the `speaker utterance - attack key` layout."""
    key = BONA_FIDE_KEY if attack == BONA_FIDE_ATTACK else SPOOF_KEY
    return f"LA_0001 {utterance} - {attack} {key}"


@pytest.fixture
def dataset(tmp_path: Path) -> Path:
    """Return the `LA` folder of a data folder holding the hand-made trials."""
    folder = tmp_path / "data" / DATASET_FOLDER
    _write_protocol(folder, [_protocol_line(name, attack) for name, attack, _ in TRIALS])
    for name, _, score in TRIALS:
        _write_clip(folder / AUDIO_FOLDER, name, score)
    return folder


@pytest.fixture
def trials(dataset: Path) -> list[Trial]:
    """Return the trials of the hand-made protocol."""
    return read_protocol(dataset)


@pytest.fixture
def scores() -> dict[str, float]:
    """Return the bona fide probabilities of the hand-made trials."""
    return {name: score for name, _, score in TRIALS}


@pytest.fixture
def result(trials: list[Trial], scores: dict[str, float]) -> Evaluation:
    """Return the evaluation of the hand-made scores at the test threshold."""
    bonafide, attacks = split_scores(trials, scores)
    return evaluate(bonafide, attacks, THRESHOLD, skipped=1)


@pytest.fixture
def outputs(dataset: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> dict[str, Path]:
    """Point the settings at the test data and every output of the script at `tmp_path`."""
    monkeypatch.delenv(CONFIG_ENV_VAR, raising=False)
    monkeypatch.setenv(DATA_DIR_ENV_VAR, str(tmp_path / "data"))
    monkeypatch.setenv(MODELS_DIR_ENV_VAR, str(tmp_path / "models"))
    monkeypatch.setattr(asvspoof, "AasistSpoofDetector", FakeDetector)
    folders = {
        "repository": tmp_path / "repository",
        "runs": tmp_path / "runs",
        "figures": tmp_path / "repository" / "figures",
        "results": tmp_path / "repository" / "results" / "asvspoof.tex",
    }
    monkeypatch.setattr(asvspoof, "REPOSITORY_DIR", folders["repository"])
    monkeypatch.setattr(asvspoof, "RUNS_DIR", folders["runs"])
    monkeypatch.setattr(asvspoof, "FIGURES_DIR", folders["figures"])
    monkeypatch.setattr(asvspoof, "RESULTS_FILE", folders["results"])
    return folders


def test_read_protocol_returns_the_trials_in_order(trials: list[Trial]) -> None:
    """Every line becomes a trial, with the attack and the class of the protocol."""
    assert [trial.utterance for trial in trials] == [name for name, _, _ in TRIALS]
    assert trials[0] == Trial(utterance="LA_E_0001", attack=BONA_FIDE_ATTACK, bonafide=True)
    assert trials[1] == Trial(utterance="LA_E_0002", attack="A07", bonafide=False)


def test_read_protocol_skips_blank_lines(tmp_path: Path) -> None:
    """Empty lines, such as a trailing one, are not trials."""
    _write_protocol(tmp_path, ["", _protocol_line("LA_E_0001", "A07"), "  "])
    assert len(read_protocol(tmp_path)) == 1


def test_read_protocol_rejects_a_missing_protocol(tmp_path: Path) -> None:
    """A dataset that was not downloaded says how to download it."""
    with pytest.raises(ExperimentError, match="download_datasets"):
        read_protocol(tmp_path)


@pytest.mark.parametrize(
    "line",
    [
        "LA_0001 LA_E_0001 - bonafide",
        "LA_0001 LA_E_0001 - A07 unknown",
        "LA_0001 LA_E_0001 - A07 spoof extra",
    ],
)
def test_read_protocol_rejects_a_malformed_line(tmp_path: Path, line: str) -> None:
    """A line without the five fields or with an unknown key stops the run."""
    _write_protocol(tmp_path, [_protocol_line("LA_E_0001", "A07"), line])
    with pytest.raises(ExperimentError, match="line 2: malformed"):
        read_protocol(tmp_path)


@pytest.mark.parametrize(
    "line", ["LA_0001 LA_E_0001 - A07 bonafide", "LA_0001 LA_E_0001 - - spoof"]
)
def test_read_protocol_rejects_an_attack_that_contradicts_the_key(
    tmp_path: Path, line: str
) -> None:
    """A bona fide key needs the `-` attack and a spoof key needs a real one."""
    _write_protocol(tmp_path, [line])
    with pytest.raises(ExperimentError, match="disagree"):
        read_protocol(tmp_path)


def test_read_protocol_rejects_a_protocol_without_trials(tmp_path: Path) -> None:
    """An empty protocol is an incomplete download, not an empty evaluation."""
    _write_protocol(tmp_path, [""])
    with pytest.raises(ExperimentError, match="No trial"):
        read_protocol(tmp_path)


def test_load_scores_of_a_missing_cache_is_empty(tmp_path: Path) -> None:
    """The first run starts with no cached score."""
    assert load_scores(tmp_path / SCORES_FILE) == ({}, set())


def test_load_scores_reads_scores_and_skipped_clips(tmp_path: Path) -> None:
    """A partial last line, left by an interrupted run, is ignored so the clip is scored again."""
    cache = tmp_path / SCORES_FILE
    cache.write_text("LA_E_0001\t0.25\nLA_E_0002\tskipped\nLA_E_0003", encoding="utf-8")
    assert load_scores(cache) == ({"LA_E_0001": 0.25}, {"LA_E_0002"})


@pytest.mark.parametrize(
    ("value", "message"), [("high", "not a score"), ("1.5", "outside"), ("-0.1", "outside")]
)
def test_load_scores_rejects_an_invalid_score(tmp_path: Path, value: str, message: str) -> None:
    """A cached value that is not a probability stops the run."""
    cache = tmp_path / SCORES_FILE
    cache.write_text(f"LA_E_0001\t0.5\nLA_E_0002\t{value}\n", encoding="utf-8")
    with pytest.raises(ExperimentError, match=f"line 2: .*{message}"):
        load_scores(cache)


def test_score_trials_scores_every_clip_and_fills_the_cache(
    dataset: Path, trials: list[Trial], scores: dict[str, float], tmp_path: Path
) -> None:
    """Each trial gets the score of its clip, and the cache holds the same scores."""
    cache = tmp_path / "runs" / SCORES_FILE
    scorer = FakeScorer()
    found, skipped = score_trials(trials, dataset / AUDIO_FOLDER, scorer, cache)
    assert found == pytest.approx(scores)
    assert skipped == set()
    assert scorer.calls == len(TRIALS)
    assert load_scores(cache) == (found, set())


def test_score_trials_resumes_from_the_cache(
    dataset: Path, trials: list[Trial], scores: dict[str, float], tmp_path: Path
) -> None:
    """A second run scores only the clips the first one did not reach."""
    cache = tmp_path / SCORES_FILE
    first = FakeScorer()
    score_trials(trials[:3], dataset / AUDIO_FOLDER, first, cache)
    second = FakeScorer()
    found, _ = score_trials(trials, dataset / AUDIO_FOLDER, second, cache)
    assert first.calls == 3
    assert second.calls == len(TRIALS) - 3
    assert found == pytest.approx(scores)
    third = FakeScorer()
    score_trials(trials, dataset / AUDIO_FOLDER, third, cache)
    assert third.calls == 0


def test_score_trials_records_skipped_clips(
    dataset: Path, trials: list[Trial], tmp_path: Path
) -> None:
    """A clip the detector refuses is cached as skipped and never scored again."""
    _write_clip(dataset / AUDIO_FOLDER, "LA_E_0002", 0.1, SHORT_CLIP_S)
    cache = tmp_path / SCORES_FILE
    found, skipped = score_trials(trials, dataset / AUDIO_FOLDER, FakeScorer(), cache)
    assert skipped == {"LA_E_0002"}
    assert "LA_E_0002" not in found
    again = FakeScorer()
    _, skipped_again = score_trials(trials, dataset / AUDIO_FOLDER, again, cache)
    assert again.calls == 0
    assert skipped_again == {"LA_E_0002"}


def test_score_trials_rejects_a_missing_clip(
    dataset: Path, trials: list[Trial], tmp_path: Path
) -> None:
    """A clip listed in the protocol but absent is an incomplete download."""
    (dataset / AUDIO_FOLDER / f"LA_E_0004{AUDIO_SUFFIX}").unlink()
    with pytest.raises(ExperimentError, match="missing"):
        score_trials(trials, dataset / AUDIO_FOLDER, FakeScorer(), tmp_path / SCORES_FILE)


def test_score_trials_rejects_a_file_that_is_not_audio(
    dataset: Path, trials: list[Trial], tmp_path: Path
) -> None:
    """An unreadable clip raises the error of the script, not one of the library."""
    (dataset / AUDIO_FOLDER / f"LA_E_0001{AUDIO_SUFFIX}").write_bytes(b"not audio")
    with pytest.raises(ExperimentError, match="Cannot read"):
        score_trials(trials, dataset / AUDIO_FOLDER, FakeScorer(), tmp_path / SCORES_FILE)


def test_split_scores_separates_bona_fide_and_attacks(
    trials: list[Trial], scores: dict[str, float]
) -> None:
    """Bona fide scores keep protocol order and attacks come sorted by identifier."""
    del scores["LA_E_0007"]
    bonafide, attacks = split_scores(trials, scores)
    np.testing.assert_array_equal(bonafide, [0.9, 0.8, 0.7])
    assert list(attacks) == ["A07", "A08"]
    np.testing.assert_array_equal(attacks["A07"], [0.1, 0.2])
    np.testing.assert_array_equal(attacks["A08"], [0.6, 0.3])


@pytest.mark.parametrize("keep_bonafide", [True, False])
def test_split_scores_needs_both_classes(
    trials: list[Trial], scores: dict[str, float], keep_bonafide: bool
) -> None:
    """An evaluation without bona fide or without spoofed scores is refused."""
    kept = {t.utterance: scores[t.utterance] for t in trials if t.bonafide == keep_bonafide}
    with pytest.raises(ExperimentError, match="Both"):
        split_scores(trials, kept)


def test_evaluate_gives_the_expected_rates(result: Evaluation) -> None:
    """Pooled and per-attack rates match the ones worked out by hand.

    Bona fide scores are 0.9, 0.8, 0.7 and 0.4; A07 scores 0.1 and 0.2; A08 scores 0.6 and
    0.3. At 0.6 one spoofed clip in four is accepted and one bona fide clip in four is
    rejected, which is the pooled EER. A07 is fully separated, while against A08 the rates
    cross halfway between the thresholds 0.7 and 0.6.
    """
    assert result.bonafide_trials == 4
    assert result.spoof_trials == 4
    assert result.skipped == 1
    assert result.eer == pytest.approx(0.25)
    assert result.eer_threshold == pytest.approx(0.6)
    assert result.threshold == THRESHOLD
    assert result.apcer == pytest.approx(0.25)
    assert result.bpcer == pytest.approx(0.25)
    assert result.apcer_at_eer == pytest.approx(0.25)
    assert result.bpcer_at_eer == pytest.approx(0.25)
    a07, a08 = result.attacks
    assert (a07.attack, a07.trials, a07.eer, a07.apcer) == ("A07", 2, 0.0, 0.0)
    assert (a08.attack, a08.trials) == ("A08", 2)
    assert a08.eer == pytest.approx(0.25)
    assert a08.apcer == pytest.approx(0.5)
    assert result.worst_attack == a08


def test_write_latex_exports_every_number(result: Evaluation, tmp_path: Path) -> None:
    """Rates are written in percent and thresholds as probabilities, with both tables."""
    path = write_latex(result, tmp_path / "results" / "asvspoof.tex")
    content = path.read_text(encoding="utf-8")
    expected = [
        r"\newcommand{\asvspoofEer}{25.00}",
        r"\newcommand{\asvspoofPublishedEer}{0.83}",
        r"\newcommand{\asvspoofEerDifference}{24.17}",
        r"\newcommand{\asvspoofEerThreshold}{0.6000}",
        r"\newcommand{\asvspoofThreshold}{0.5000}",
        r"\newcommand{\asvspoofApcer}{25.00}",
        r"\newcommand{\asvspoofBpcer}{25.00}",
        r"\newcommand{\asvspoofApcerAtEer}{25.00}",
        r"\newcommand{\asvspoofBpcerAtEer}{25.00}",
        r"\newcommand{\asvspoofWorstAttack}{A08}",
        r"\newcommand{\asvspoofWorstApcer}{50.00}",
        r"\newcommand{\asvspoofBonafideTrials}{4}",
        r"\newcommand{\asvspoofSpoofTrials}{4}",
        r"\newcommand{\asvspoofSkippedTrials}{1}",
        r"  A07 & 2 & 0.00 & 0.00 \\",
        r"  A08 & 2 & 25.00 & 50.00 \\",
        r"  AASIST (Jung et al., ICASSP 2022) & 0.83 \\",
        r"  AASIST in Sesame & 25.00 \\",
    ]
    lines = content.splitlines()
    for line in expected:
        assert line in lines


def test_write_latex_is_deterministic(result: Evaluation, tmp_path: Path) -> None:
    """Rewriting the same evaluation gives the same file, so reruns leave no diff."""
    first = write_latex(result, tmp_path / "first.tex").read_bytes()
    second = write_latex(result, tmp_path / "second.tex").read_bytes()
    assert first == second


def test_main_with_limit_writes_nothing_to_the_generated_assets(
    outputs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A partial run prints its results and caches its scores apart from the full run."""
    assert main(["--limit", "4"]) == 0
    assert not outputs["figures"].exists()
    assert not outputs["results"].exists()
    assert not (outputs["runs"] / SCORES_FILE).exists()
    cache = outputs["runs"] / f"limit4_{SCORES_FILE}"
    assert len(load_scores(cache)[0]) == 4
    output = capsys.readouterr().out
    assert "Scoring 4 clips" in output
    assert "Partial run" in output


def test_main_rescore_scores_every_clip_again(
    outputs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """With `--rescore` the cache of an earlier run is not reused."""
    assert main(["--limit", "4"]) == 0
    assert main(["--limit", "4"]) == 0
    assert "Reusing 4 cached scores" in capsys.readouterr().out
    assert main(["--limit", "4", "--rescore"]) == 0
    assert "Reusing" not in capsys.readouterr().out


def test_main_writes_figures_and_results(
    outputs: dict[str, Path], capsys: pytest.CaptureFixture[str]
) -> None:
    """A full run writes the three figures and the LaTeX results it reports."""
    assert main([]) == 0
    figures = [outputs["figures"] / name for name in ("det.pdf", "scores.pdf", "attacks.pdf")]
    assert all(path.is_file() for path in figures)
    content = outputs["results"].read_text(encoding="utf-8").splitlines()
    assert r"\newcommand{\asvspoofEer}{25.00}" in content
    assert "Wrote results/asvspoof.tex" in capsys.readouterr().out


def test_main_reports_a_missing_dataset(
    outputs: dict[str, Path], dataset: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Without the downloaded protocol the script fails with a hint, not a traceback."""
    (dataset / PROTOCOL).unlink()
    assert main(["--limit", "4"]) == 1
    assert "download_datasets" in capsys.readouterr().err
    assert not outputs["runs"].exists()


def test_parse_args_documents_the_defaults() -> None:
    """With no option every clip is scored and the cache is reused."""
    args = parse_args([])
    assert args.limit == 0
    assert not args.rescore


@pytest.mark.parametrize("value", ["-1", "two"])
def test_parse_args_rejects_an_invalid_limit(value: str) -> None:
    """The limit must be an integer at least zero."""
    with pytest.raises(SystemExit):
        parse_args(["--limit", value])
