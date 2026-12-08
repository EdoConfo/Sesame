"""Biometric and anti-spoofing evaluation metrics for Sesame experiments.

All verification and presentation-attack scores follow the convention that
higher scores indicate higher confidence in a genuine (bona fide) sample, and
acceptance at threshold ``tau`` means ``score >= tau``.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from statistics import NormalDist

import numpy as np
from numpy.typing import NDArray


class MetricsError(ValueError):
    """Raised when metric inputs are empty, non-finite, or inconsistent."""


@dataclass(frozen=True, slots=True)
class EerResult:
    """Equal Error Rate operating point.

    Attributes:
        eer: Equal Error Rate in ``[0, 1]``.
        threshold: Decision threshold corresponding to the EER operating point.
    """

    eer: float
    threshold: float


@dataclass(frozen=True, slots=True)
class RocResult:
    """Receiver Operating Characteristic curve points and area under curve.

    Attributes:
        thresholds: Decision thresholds swept from highest to lowest.
        far: False Acceptance Rate at each threshold in ``[0, 1]``.
        tar: True Acceptance Rate (``1 - FRR``) at each threshold in ``[0, 1]``.
        auc: Area under the ROC curve in ``[0, 1]`` via the trapezoidal rule.
    """

    thresholds: tuple[float, ...]
    far: tuple[float, ...]
    tar: tuple[float, ...]
    auc: float


@dataclass(frozen=True, slots=True)
class DetResult:
    """Detection Error Tradeoff curve points on linear and normal-deviate scales.

    Attributes:
        thresholds: Decision thresholds swept from highest to lowest.
        far: False Acceptance Rate at each threshold in ``[0, 1]``.
        frr: False Rejection Rate at each threshold in ``[0, 1]``.
        far_normal_deviate: Probit-transformed FAR values for DET plotting.
        frr_normal_deviate: Probit-transformed FRR values for DET plotting.
    """

    thresholds: tuple[float, ...]
    far: tuple[float, ...]
    frr: tuple[float, ...]
    far_normal_deviate: tuple[float, ...]
    frr_normal_deviate: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class CmcResult:
    """Cumulative Match Characteristic curve for closed-set identification.

    Attributes:
        ranks: Rank indices starting at 1 up to ``max_rank``.
        accuracy: Identification accuracy at each rank in ``[0, 1]``.
    """

    ranks: tuple[int, ...]
    accuracy: tuple[float, ...]


@dataclass(frozen=True, slots=True)
class DirAtFarResult:
    """Open-set Detection and Identification Rate at a target FAR.

    Attributes:
        target_far: Requested upper bound on non-mate False Alarm Rate in ``[0, 1]``.
        actual_far: Achieved non-mate False Alarm Rate at ``threshold`` in ``[0, 1]``.
        dir: Detection and Identification Rate on mate probes in ``[0, 1]``.
        threshold: Selected decision threshold achieving ``actual_far <= target_far``.
        rank: Candidate rank limit used for identification (typically 1).
    """

    target_far: float
    actual_far: float
    dir: float
    threshold: float
    rank: int


ScoreSequence = Iterable[float] | NDArray[np.float64] | NDArray[np.float32]


def _to_finite_array(scores: ScoreSequence, name: str) -> NDArray[np.float64]:
    """Validate and convert an input score iterable into a finite 1-D float64 array."""
    arr = np.asarray(
        list(scores) if not isinstance(scores, np.ndarray) else scores, dtype=np.float64
    )
    if arr.ndim != 1:
        raise MetricsError(f"{name} must be 1-dimensional, got {arr.ndim}-dimensional input.")
    if arr.size == 0:
        raise MetricsError(f"{name} must not be empty.")
    if not np.all(np.isfinite(arr)):
        raise MetricsError(f"{name} must contain only finite numbers.")
    return arr


def _validate_threshold(threshold: float) -> float:
    """Ensure a decision threshold is a finite scalar."""
    if not math.isfinite(threshold):
        raise MetricsError(f"threshold must be finite, got {threshold!r}.")
    return float(threshold)


def _sweep_rates(
    genuine: NDArray[np.float64],
    impostor: NDArray[np.float64],
) -> tuple[tuple[float, ...], tuple[float, ...], tuple[float, ...]]:
    """Compute (thresholds, far, frr) across all distinct score operating points."""
    unique_desc = np.sort(np.unique(np.concatenate([genuine, impostor])))[::-1]
    thresholds_list: list[float] = [math.inf, *(float(x) for x in unique_desc)]

    # Vectorized counts keep the curve exact even with tied scores across classes.
    finite_thresholds = unique_desc[:, np.newaxis]
    far_finite = np.mean(impostor[np.newaxis, :] >= finite_thresholds, axis=1)
    frr_finite = np.mean(genuine[np.newaxis, :] < finite_thresholds, axis=1)

    far_vals = (0.0, *(float(v) for v in far_finite))
    frr_vals = (1.0, *(float(v) for v in frr_finite))
    return tuple(thresholds_list), far_vals, frr_vals


def far(impostor_scores: ScoreSequence, threshold: float) -> float:
    """Compute False Acceptance Rate at a given threshold.

    Args:
        impostor_scores: Similarity or verification scores for impostor trials.
        threshold: Acceptance threshold (accepted when ``score >= threshold``).

    Returns:
        False Acceptance Rate in ``[0, 1]``.

    Raises:
        MetricsError: If ``impostor_scores`` is empty or non-finite, or ``threshold`` is non-finite.
    """
    tau = _validate_threshold(threshold)
    imp = _to_finite_array(impostor_scores, "impostor_scores")
    return float(np.mean(imp >= tau))


def frr(genuine_scores: ScoreSequence, threshold: float) -> float:
    """Compute False Rejection Rate at a given threshold.

    Args:
        genuine_scores: Similarity or verification scores for genuine trials.
        threshold: Acceptance threshold (rejected when ``score < threshold``).

    Returns:
        False Rejection Rate in ``[0, 1]``.

    Raises:
        MetricsError: If ``genuine_scores`` is empty or non-finite, or ``threshold`` is non-finite.
    """
    tau = _validate_threshold(threshold)
    gen = _to_finite_array(genuine_scores, "genuine_scores")
    return float(np.mean(gen < tau))


def roc_points(genuine_scores: ScoreSequence, impostor_scores: ScoreSequence) -> RocResult:
    """Compute ROC curve points and trapezoidal AUC.

    Args:
        genuine_scores: Scores for genuine trials (higher indicates more genuine).
        impostor_scores: Scores for impostor trials.

    Returns:
        ``RocResult`` with thresholds, FAR, TAR (``1 - FRR``), and AUC in ``[0, 1]``.

    Raises:
        MetricsError: If either score sequence is empty or contains non-finite values.
    """
    gen = _to_finite_array(genuine_scores, "genuine_scores")
    imp = _to_finite_array(impostor_scores, "impostor_scores")
    thresholds, far_vals, frr_vals = _sweep_rates(gen, imp)
    tar_vals = tuple(1.0 - v for v in frr_vals)
    # Sorting by (far, tar) ensures monotonic integration order along the ROC frontier.
    order = np.lexsort((np.asarray(tar_vals), np.asarray(far_vals)))
    far_sorted = np.asarray(far_vals)[order]
    tar_sorted = np.asarray(tar_vals)[order]
    # Trapezoidal rule written out: np.trapezoid exists only from NumPy 2.0 and
    # np.trapz is deprecated there, while Intel Macs are pinned to NumPy 1.x.
    widths = np.diff(far_sorted)
    mean_heights = (tar_sorted[1:] + tar_sorted[:-1]) / 2.0
    auc_value = float(np.sum(widths * mean_heights))
    return RocResult(thresholds=thresholds, far=far_vals, tar=tar_vals, auc=auc_value)


def auc(genuine_scores: ScoreSequence, impostor_scores: ScoreSequence) -> float:
    """Compute Area Under the ROC Curve.

    Args:
        genuine_scores: Scores for genuine trials.
        impostor_scores: Scores for impostor trials.

    Returns:
        Area under the ROC curve in ``[0, 1]``.
    """
    return roc_points(genuine_scores, impostor_scores).auc


def det_points(
    genuine_scores: ScoreSequence,
    impostor_scores: ScoreSequence,
    *,
    clip_eps: float = 1e-6,
) -> DetResult:
    """Compute DET curve points in linear and normal-deviate coordinates.

    Args:
        genuine_scores: Scores for genuine trials.
        impostor_scores: Scores for impostor trials.
        clip_eps: Probability clipping margin in ``(0, 0.5)`` before applying the inverse
            standard normal CDF so extreme rates remain finite for plotting.

    Returns:
        ``DetResult`` containing thresholds, FAR, FRR, and normal-deviate coordinates.

    Raises:
        MetricsError: If inputs are invalid or ``clip_eps`` is outside ``(0, 0.5)``.
    """
    if not (0.0 < clip_eps < 0.5) or not math.isfinite(clip_eps):
        raise MetricsError(f"clip_eps must be in (0, 0.5), got {clip_eps!r}.")
    gen = _to_finite_array(genuine_scores, "genuine_scores")
    imp = _to_finite_array(impostor_scores, "impostor_scores")
    thresholds, far_vals, frr_vals = _sweep_rates(gen, imp)

    normal = NormalDist()
    far_dev = tuple(normal.inv_cdf(min(1.0 - clip_eps, max(clip_eps, p))) for p in far_vals)
    frr_dev = tuple(normal.inv_cdf(min(1.0 - clip_eps, max(clip_eps, p))) for p in frr_vals)
    return DetResult(
        thresholds=thresholds,
        far=far_vals,
        frr=frr_vals,
        far_normal_deviate=far_dev,
        frr_normal_deviate=frr_dev,
    )


def eer(genuine_scores: ScoreSequence, impostor_scores: ScoreSequence) -> EerResult:
    """Compute Equal Error Rate and its corresponding threshold.

    Uses linear interpolation along the ``(FAR, FRR)`` operating-point curve
    between the two adjacent thresholds bracketing ``FAR - FRR = 0``. When the
    two score distributions are strictly separable, returns ``EER = 0.0`` and
    the midpoint threshold between the highest impostor and lowest genuine score.

    Args:
        genuine_scores: Scores for genuine trials.
        impostor_scores: Scores for impostor trials.

    Returns:
        ``EerResult`` with ``eer`` in ``[0, 1]`` and ``threshold``.

    Raises:
        MetricsError: If either score sequence is empty or non-finite.
    """
    gen = _to_finite_array(genuine_scores, "genuine_scores")
    imp = _to_finite_array(impostor_scores, "impostor_scores")

    min_gen = float(np.min(gen))
    max_imp = float(np.max(imp))
    if min_gen > max_imp:
        return EerResult(eer=0.0, threshold=0.5 * (max_imp + min_gen))

    thresholds, far_vals, frr_vals = _sweep_rates(gen, imp)
    for idx in range(len(thresholds)):
        diff_cur = far_vals[idx] - frr_vals[idx]
        if diff_cur == 0.0:
            tau = thresholds[idx]
            if math.isinf(tau):
                tau = float(np.max(np.concatenate([gen, imp])))
            return EerResult(eer=far_vals[idx], threshold=tau)
        if idx == 0:
            continue
        diff_prev = far_vals[idx - 1] - frr_vals[idx - 1]
        if diff_prev < 0.0 < diff_cur:
            denom = (far_vals[idx] - far_vals[idx - 1]) + (frr_vals[idx - 1] - frr_vals[idx])
            alpha = (frr_vals[idx - 1] - far_vals[idx - 1]) / denom if denom > 0.0 else 0.5
            eer_val = far_vals[idx - 1] + alpha * (far_vals[idx] - far_vals[idx - 1])
            t_prev = thresholds[idx - 1]
            t_cur = thresholds[idx]
            tau = t_cur if math.isinf(t_prev) else t_prev + alpha * (t_cur - t_prev)
            return EerResult(eer=float(eer_val), threshold=float(tau))

    # Fall back to the final point only when all impostor scores strictly exceed genuine ones.
    return EerResult(eer=far_vals[-1], threshold=thresholds[-1])


def _probe_rank(scores: Mapping[str, float], true_identity: str, probe_index: int) -> int:
    """Compute 1-based pessimistic rank of ``true_identity`` within gallery scores."""
    if not scores:
        raise MetricsError(f"Probe {probe_index} has an empty score mapping.")
    if true_identity not in scores:
        raise MetricsError(
            f"True identity {true_identity!r} missing from probe {probe_index} scores."
        )
    for gallery_id, value in scores.items():
        if not math.isfinite(value):
            raise MetricsError(
                f"Non-finite score for gallery identity {gallery_id!r} in probe {probe_index}."
            )
    true_score = scores[true_identity]
    # Pessimistic tie-breaking avoids inflating rank-1 accuracy on identical scores.
    higher_or_tied_others = sum(
        1
        for gallery_id, value in scores.items()
        if gallery_id != true_identity and value >= true_score
    )
    return 1 + higher_or_tied_others


def cmc(
    probe_scores: Sequence[Mapping[str, float]],
    true_identities: Sequence[str],
    *,
    max_rank: int | None = None,
) -> CmcResult:
    """Compute the Cumulative Match Characteristic (CMC) curve.

    Args:
        probe_scores: Per-probe mapping of enrolled gallery ID to similarity score.
        true_identities: Ground-truth gallery ID for each probe.
        max_rank: Highest rank to include. Defaults to the smallest gallery size
            across probes (typically the full gallery size).

    Returns:
        ``CmcResult`` with ranks ``1..max_rank`` and cumulative accuracy in ``[0, 1]``.

    Raises:
        MetricsError: If inputs are empty, mismatched in length, missing ground-truth
            keys, or if ``max_rank < 1``.
    """
    if len(probe_scores) == 0:
        raise MetricsError("probe_scores must not be empty.")
    if len(probe_scores) != len(true_identities):
        raise MetricsError("probe_scores and true_identities must have the same length.")

    ranks_observed = [
        _probe_rank(scores, true_id, idx)
        for idx, (scores, true_id) in enumerate(zip(probe_scores, true_identities, strict=True))
    ]
    gallery_limit = min(len(scores) for scores in probe_scores)
    top_rank = gallery_limit if max_rank is None else max_rank
    if top_rank < 1:
        raise MetricsError(f"max_rank must be >= 1, got {top_rank}.")

    n_probes = len(ranks_observed)
    ranks = tuple(range(1, top_rank + 1))
    accuracy = tuple(sum(1 for r in ranks_observed if r <= k) / n_probes for k in ranks)
    return CmcResult(ranks=ranks, accuracy=accuracy)


def rank_k(
    probe_scores: Sequence[Mapping[str, float]],
    true_identities: Sequence[str],
    k: int,
) -> float:
    """Compute closed-set rank-k identification accuracy.

    Args:
        probe_scores: Per-probe mapping of enrolled gallery ID to similarity score.
        true_identities: Ground-truth gallery ID for each probe.
        k: Rank cutoff (1-based, e.g. ``1`` or ``5``).

    Returns:
        Fraction of probes whose true identity appears within rank ``k`` in ``[0, 1]``.

    Raises:
        MetricsError: If ``k < 1`` or inputs are invalid.
    """
    if k < 1:
        raise MetricsError(f"k must be >= 1, got {k}.")
    curve = cmc(probe_scores, true_identities, max_rank=k)
    return curve.accuracy[-1]


def dir_at_far(
    mate_scores: Sequence[Mapping[str, float]],
    mate_identities: Sequence[str],
    non_mate_scores: Sequence[Mapping[str, float]],
    target_far: float,
    *,
    rank: int = 1,
) -> DirAtFarResult:
    """Compute open-set Detection and Identification Rate (DIR) at a target FAR.

    Following ISO/IEC 19795-1 open-set evaluation, a non-mate probe causes a
    false alarm at threshold ``tau`` if its maximum gallery score is ``>= tau``.
    A mate probe is detected and identified at ``(tau, rank)`` if its true
    identity is within ``rank`` and has score ``>= tau``. The threshold is the
    lowest value on the non-mate max-score grid whose achieved FAR is at most
    ``target_far``.

    Args:
        mate_scores: Per-probe gallery scores for enrolled (mate) speakers.
        mate_identities: True gallery ID for each mate probe.
        non_mate_scores: Per-probe gallery scores for unenrolled (non-mate) speakers.
        target_far: Maximum allowed non-mate False Alarm Rate in ``[0, 1]``.
        rank: Rank cutoff for mate identification (default ``1``).

    Returns:
        ``DirAtFarResult`` with ``target_far``, ``actual_far``, ``dir``, ``threshold``,
        and ``rank``.

    Raises:
        MetricsError: If inputs are invalid, empty, or ``target_far`` is outside ``[0, 1]``.
    """
    if not (0.0 <= target_far <= 1.0) or not math.isfinite(target_far):
        raise MetricsError(f"target_far must be in [0, 1], got {target_far!r}.")
    if rank < 1:
        raise MetricsError(f"rank must be >= 1, got {rank}.")
    if len(mate_scores) == 0 or len(non_mate_scores) == 0:
        raise MetricsError("mate_scores and non_mate_scores must not be empty.")
    if len(mate_scores) != len(mate_identities):
        raise MetricsError("mate_scores and mate_identities must have the same length.")

    non_mate_max_list: list[float] = []
    for idx, scores in enumerate(non_mate_scores):
        if not scores:
            raise MetricsError(f"Non-mate probe {idx} has an empty score mapping.")
        for gallery_id, value in scores.items():
            if not math.isfinite(value):
                raise MetricsError(
                    f"Non-finite score for gallery identity {gallery_id!r} in non-mate probe {idx}."
                )
        non_mate_max_list.append(max(scores.values()))

    non_mate_max = np.sort(np.asarray(non_mate_max_list, dtype=np.float64))[::-1]

    # Start strictly above the highest non-mate score (FAR = 0.0), then relax downward.
    max_non_mate = float(non_mate_max[0])
    above_max = math.nextafter(max_non_mate, math.inf)
    candidate_thresholds: list[float] = [
        above_max,
        *(float(v) for v in np.unique(non_mate_max)[::-1]),
    ]

    chosen_threshold = above_max
    chosen_far = 0.0
    for tau in candidate_thresholds:
        cur_far = float(np.mean(non_mate_max >= tau))
        if cur_far <= target_far:
            chosen_threshold = tau
            chosen_far = cur_far
        else:
            break

    mate_hits = 0
    for idx, (scores, true_id) in enumerate(zip(mate_scores, mate_identities, strict=True)):
        observed_rank = _probe_rank(scores, true_id, idx)
        if observed_rank <= rank and scores[true_id] >= chosen_threshold:
            mate_hits += 1

    dir_value = mate_hits / len(mate_scores)
    return DirAtFarResult(
        target_far=float(target_far),
        actual_far=chosen_far,
        dir=dir_value,
        threshold=chosen_threshold,
        rank=rank,
    )


def apcer(attack_scores: ScoreSequence, threshold: float) -> float:
    """Compute Attack Presentation Classification Error Rate (APCER).

    Args:
        attack_scores: Anti-spoofing bona fide scores for attack presentations.
        threshold: Bona fide acceptance threshold (classified genuine when ``score >= threshold``).

    Returns:
        Proportion of attack presentations wrongly accepted as bona fide in ``[0, 1]``.

    Raises:
        MetricsError: If ``attack_scores`` is empty or non-finite, or ``threshold`` is non-finite.
    """
    tau = _validate_threshold(threshold)
    attacks = _to_finite_array(attack_scores, "attack_scores")
    return float(np.mean(attacks >= tau))


def bpcer(bonafide_scores: ScoreSequence, threshold: float) -> float:
    """Compute Bona Fide Presentation Classification Error Rate (BPCER).

    Args:
        bonafide_scores: Anti-spoofing bona fide scores for live human presentations.
        threshold: Bona fide acceptance threshold (rejected as attack when ``score < threshold``).

    Returns:
        Proportion of bona fide presentations wrongly rejected as attacks in ``[0, 1]``.

    Raises:
        MetricsError: If ``bonafide_scores`` is empty or non-finite, or ``threshold`` is non-finite.
    """
    tau = _validate_threshold(threshold)
    bona = _to_finite_array(bonafide_scores, "bonafide_scores")
    return float(np.mean(bona < tau))


def sfar(accepted: Sequence[bool]) -> float:
    """Compute Spoof False Acceptance Rate (SFAR) from full-system decisions.

    Args:
        accepted: Boolean acceptance outcomes for spoofing attack attempts against
            the full verification pipeline (``True`` if the attack was accepted).

    Returns:
        Share of spoofing attacks accepted by the whole system in ``[0, 1]``.

    Raises:
        MetricsError: If ``accepted`` is empty.
    """
    if len(accepted) == 0:
        raise MetricsError("accepted must not be empty.")
    return sum(1 for item in accepted if item) / len(accepted)


def sfar_from_scores(
    speaker_scores: ScoreSequence,
    antispoof_scores: ScoreSequence,
    speaker_threshold: float,
    antispoof_threshold: float,
) -> float:
    """Compute Spoof False Acceptance Rate (SFAR) from paired speaker and spoof scores.

    An attack attempt is falsely accepted by the combined system only when both
    the speaker score meets ``speaker_threshold`` and the anti-spoofing score
    meets ``antispoof_threshold``.

    Args:
        speaker_scores: Speaker verification scores for spoofing attack attempts.
        antispoof_scores: Anti-spoofing bona fide scores for the same attack attempts.
        speaker_threshold: Speaker acceptance threshold.
        antispoof_threshold: Anti-spoofing bona fide threshold.

    Returns:
        Share of spoofing attacks accepted by both checks in ``[0, 1]``.

    Raises:
        MetricsError: If arrays are empty, unequal in length, or contain non-finite values.
    """
    spk_tau = _validate_threshold(speaker_threshold)
    spf_tau = _validate_threshold(antispoof_threshold)
    spk = _to_finite_array(speaker_scores, "speaker_scores")
    spf = _to_finite_array(antispoof_scores, "antispoof_scores")
    if spk.size != spf.size:
        raise MetricsError("speaker_scores and antispoof_scores must have the same length.")
    return float(np.mean((spk >= spk_tau) & (spf >= spf_tau)))
