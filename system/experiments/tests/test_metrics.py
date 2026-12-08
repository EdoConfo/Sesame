"""Tests for biometric and anti-spoofing metrics on hand-computed examples."""

from __future__ import annotations

import math

import numpy as np
import pytest
from metrics import (
    MetricsError,
    apcer,
    auc,
    bpcer,
    cmc,
    det_points,
    dir_at_far,
    eer,
    far,
    frr,
    rank_k,
    roc_points,
    sfar,
    sfar_from_scores,
)


def test_far_and_frr_hand_computed() -> None:
    """Verify FAR and FRR with inclusive score >= threshold acceptance."""
    impostors = [0.1, 0.4, 0.5, 0.8]
    genuine = [0.3, 0.5, 0.7, 0.9]

    assert far(impostors, 0.5) == pytest.approx(0.5)
    assert frr(genuine, 0.5) == pytest.approx(0.25)
    assert far(impostors, 0.9) == pytest.approx(0.0)
    assert frr(genuine, 0.9) == pytest.approx(0.75)


def test_roc_and_auc_hand_computed() -> None:
    """Verify ROC points and trapezoidal AUC on separable, inverted, and tied cases."""
    roc_sep = roc_points([0.8, 0.9], [0.1, 0.2])
    assert roc_sep.auc == pytest.approx(1.0)
    assert roc_sep.far[0] == pytest.approx(0.0)
    assert roc_sep.tar[0] == pytest.approx(0.0)
    assert roc_sep.far[-1] == pytest.approx(1.0)
    assert roc_sep.tar[-1] == pytest.approx(1.0)

    assert auc([0.1, 0.2], [0.8, 0.9]) == pytest.approx(0.0)

    # Hand-computed Mann-Whitney AUC: (1 + 0.5 + 1 + 1) / 4 = 0.875.
    roc_tied = roc_points([0.5, 0.8], [0.2, 0.5])
    assert roc_tied.auc == pytest.approx(0.875)


def test_auc_matches_mann_whitney_with_ties() -> None:
    """Verify the trapezoidal AUC equals the Mann-Whitney statistic on tied random scores."""
    rng = np.random.default_rng(119)
    # Rounding to one decimal forces many ties between and within the two classes.
    genuine = np.round(rng.normal(0.6, 0.2, size=40), 1)
    impostor = np.round(rng.normal(0.4, 0.2, size=60), 1)

    diff = genuine[:, np.newaxis] - impostor[np.newaxis, :]
    mann_whitney = float(np.mean((diff > 0) + 0.5 * (diff == 0)))

    assert auc(genuine.tolist(), impostor.tolist()) == pytest.approx(mann_whitney)


def test_eer_hand_computed_cases() -> None:
    """Verify EER and threshold on separable, exact-crossing, and interpolated cases."""
    sep = eer([0.8, 0.9], [0.1, 0.2])
    assert sep.eer == pytest.approx(0.0)
    assert sep.threshold == pytest.approx(0.5)
    assert far([0.1, 0.2], sep.threshold) == 0.0
    assert frr([0.8, 0.9], sep.threshold) == 0.0

    # At t = 0.6: FAR = 1/2 = 0.5, FRR = 1/2 = 0.5.
    exact = eer([0.4, 0.8], [0.2, 0.6])
    assert exact.eer == pytest.approx(0.5)
    assert exact.threshold == pytest.approx(0.6)

    # Crossing between t = 0.8 (FAR=1/3, FRR=2/3) and t = 0.5 (FAR=2/3, FRR=1/3).
    interp = eer([0.3, 0.5, 0.9], [0.2, 0.5, 0.8])
    assert interp.eer == pytest.approx(0.5)
    assert interp.threshold == pytest.approx(0.65)


def test_det_points_normal_deviates() -> None:
    """Verify DET curve rates and symmetry of probit coordinates."""
    det = det_points(np.array([0.4, 0.8]), np.array([0.2, 0.6]), clip_eps=1e-4)
    assert len(det.thresholds) == len(det.far) == len(det.frr)
    assert all(math.isfinite(v) for v in det.far_normal_deviate)
    assert all(math.isfinite(v) for v in det.frr_normal_deviate)

    # At t = 0.6, FAR = 0.5 and FRR = 0.5, whose normal deviate is 0.0.
    idx_06 = det.thresholds.index(0.6)
    assert det.far[idx_06] == pytest.approx(0.5)
    assert det.frr[idx_06] == pytest.approx(0.5)
    assert det.far_normal_deviate[idx_06] == pytest.approx(0.0)
    assert det.frr_normal_deviate[idx_06] == pytest.approx(0.0)


def test_cmc_and_rank_k_hand_computed() -> None:
    """Verify CMC curve and pessimistic tie handling on 3-speaker gallery."""
    probes = [
        {"A": 0.9, "B": 0.5, "C": 0.2},  # true A -> rank 1
        {"A": 0.8, "B": 0.6, "C": 0.3},  # true B -> rank 2
        {"A": 0.7, "B": 0.6, "C": 0.1},  # true C -> rank 3
    ]
    labels = ["A", "B", "C"]

    curve = cmc(probes, labels)
    assert curve.ranks == (1, 2, 3)
    assert curve.accuracy == pytest.approx((1 / 3, 2 / 3, 1.0))
    assert rank_k(probes, labels, 1) == pytest.approx(1 / 3)
    assert rank_k(probes, labels, 2) == pytest.approx(2 / 3)

    # Ties must not inflate rank-1 accuracy.
    tied = [{"A": 0.5, "B": 0.5}]
    assert rank_k(tied, ["A"], 1) == pytest.approx(0.0)
    assert rank_k(tied, ["A"], 2) == pytest.approx(1.0)


def test_dir_at_far_hand_computed() -> None:
    """Verify open-set DIR at target FAR on a tiny hand-computed gallery."""
    non_mates = [
        {"A": 0.1, "B": 0.2},  # max 0.2
        {"A": 0.4, "B": 0.3},  # max 0.4
        {"A": 0.5, "B": 0.6},  # max 0.6
        {"A": 0.8, "B": 0.7},  # max 0.8
    ]
    mates = [
        {"A": 0.9, "B": 0.2},  # true A, rank 1, score 0.9 >= 0.8
        {"A": 0.5, "B": 0.7},  # true B, rank 1, score 0.7 < 0.8
        {"A": 0.85, "B": 0.82},  # true B, rank 2, fails rank-1 even though 0.82 >= 0.8
    ]
    mate_ids = ["A", "B", "B"]

    # At target_far = 0.25, threshold = 0.8 gives actual_far = 1/4 = 0.25 and DIR = 1/3.
    res = dir_at_far(mates, mate_ids, non_mates, target_far=0.25, rank=1)
    assert res.threshold == pytest.approx(0.8)
    assert res.actual_far == pytest.approx(0.25)
    assert res.dir == pytest.approx(1 / 3)

    # At target_far = 0.0, threshold must exceed 0.8 so non-mate FAR is 0.0.
    zero_far = dir_at_far(mates, mate_ids, non_mates, target_far=0.0, rank=1)
    assert zero_far.actual_far == pytest.approx(0.0)
    assert zero_far.threshold > 0.8
    assert zero_far.dir == pytest.approx(1 / 3)


def test_apcer_bpcer_and_sfar_hand_computed() -> None:
    """Verify APCER, BPCER, and full-system SFAR metrics."""
    attacks = [0.2, 0.5, 0.7, 0.9]
    bonafide = [0.4, 0.6, 0.8, 0.95]

    assert apcer(attacks, 0.5) == pytest.approx(0.75)
    assert bpcer(bonafide, 0.5) == pytest.approx(0.25)

    assert sfar([True, False, False, True]) == pytest.approx(0.5)
    assert sfar_from_scores(
        speaker_scores=[0.8, 0.8, 0.3, 0.9],
        antispoof_scores=[0.4, 0.7, 0.9, 0.8],
        speaker_threshold=0.5,
        antispoof_threshold=0.5,
    ) == pytest.approx(0.5)


def test_metrics_validation_errors() -> None:
    """Verify invalid or empty inputs raise MetricsError."""
    with pytest.raises(MetricsError):
        far([], 0.5)
    with pytest.raises(MetricsError):
        frr([0.5, float("nan")], 0.5)
    with pytest.raises(MetricsError):
        far([0.5], float("inf"))
    with pytest.raises(MetricsError):
        det_points([0.5], [0.5], clip_eps=0.5)
    with pytest.raises(MetricsError):
        cmc([{"A": 0.5}], ["A", "B"])
    with pytest.raises(MetricsError):
        dir_at_far([{"A": 0.5}], ["A"], [{"A": 0.5}], target_far=1.2)
    with pytest.raises(MetricsError):
        sfar([])
    with pytest.raises(MetricsError):
        sfar_from_scores([0.5, 0.6], [0.5], 0.5, 0.5)
