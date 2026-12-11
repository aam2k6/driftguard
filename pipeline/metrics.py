"""Metrics used by the gate and the monitor.

The main metric is recall (true positive rate) at a fixed 5% false positive rate. This is the metric
the BAF dataset paper uses, and it matches how a fraud team works: there is a fixed budget of alerts
that analysts can review, and the question is how much fraud falls inside that budget.
"""

from __future__ import annotations

import numpy as np

FPR_BUDGET = 0.05


def threshold_for_fpr(y_true: np.ndarray, scores: np.ndarray, fpr: float = FPR_BUDGET) -> float:
    """Score threshold that flags `fpr` of the legitimate rows."""
    y_true = np.asarray(y_true)
    legit = np.asarray(scores)[y_true == 0]
    if legit.size == 0:
        raise ValueError("need at least one legitimate row to set a threshold")
    return float(np.quantile(legit, 1.0 - fpr))


def tpr_at_fpr(y_true: np.ndarray, scores: np.ndarray, fpr: float = FPR_BUDGET) -> float:
    """Share of fraud caught when the threshold flags `fpr` of legitimate rows in the same data."""
    y_true = np.asarray(y_true)
    scores = np.asarray(scores)
    if (y_true == 1).sum() == 0:
        return float("nan")
    thr = threshold_for_fpr(y_true, scores, fpr)
    return float((scores[y_true == 1] > thr).mean())


def recall_at_threshold(y_true: np.ndarray, scores: np.ndarray, threshold: float) -> float:
    """Share of fraud caught at a fixed, already deployed threshold."""
    y_true = np.asarray(y_true)
    fraud = np.asarray(scores)[y_true == 1]
    return float((fraud > threshold).mean()) if fraud.size else float("nan")


def bootstrap_diff(
    y_true: np.ndarray,
    scores_a: np.ndarray,
    scores_b: np.ndarray,
    n: int = 300,
    seed: int = 7,
    fpr: float = FPR_BUDGET,
) -> tuple[float, float, float]:
    """Paired bootstrap of TPR@FPR(a) - TPR@FPR(b). Returns (mean, 2.5th pct, 97.5th pct)."""
    rng = np.random.default_rng(seed)
    y_true = np.asarray(y_true)
    scores_a = np.asarray(scores_a)
    scores_b = np.asarray(scores_b)
    # Resample fraud and legitimate rows separately so every sample has both classes.
    fraud_idx = np.flatnonzero(y_true == 1)
    legit_idx = np.flatnonzero(y_true == 0)
    diffs = np.empty(n)
    for i in range(n):
        idx = np.concatenate([rng.choice(fraud_idx, fraud_idx.size), rng.choice(legit_idx, legit_idx.size)])
        diffs[i] = tpr_at_fpr(y_true[idx], scores_a[idx], fpr) - tpr_at_fpr(y_true[idx], scores_b[idx], fpr)
    return float(diffs.mean()), float(np.quantile(diffs, 0.025)), float(np.quantile(diffs, 0.975))


def psi(expected: np.ndarray, actual: np.ndarray, bins: int = 10) -> float:
    """Population stability index of `actual` against `expected` (numeric values).

    Bin edges are quantiles of `expected`. Common reading: < 0.1 stable, 0.1-0.25 moderate, > 0.25 large.
    """
    expected = np.asarray(expected, dtype=float)
    actual = np.asarray(actual, dtype=float)
    expected = expected[~np.isnan(expected)]
    actual = actual[~np.isnan(actual)]
    if expected.size == 0 or actual.size == 0:
        return float("nan")
    edges = np.unique(np.quantile(expected, np.linspace(0, 1, bins + 1)))
    if edges.size < 2:
        # Constant reference: compare the share of rows equal to that constant.
        same_e = 1.0
        same_a = float((actual == expected[0]).mean())
        return _psi_from_shares(np.array([same_e, 1 - same_e]), np.array([same_a, 1 - same_a]))
    edges[0], edges[-1] = -np.inf, np.inf
    e_share = np.histogram(expected, edges)[0] / expected.size
    a_share = np.histogram(actual, edges)[0] / actual.size
    return _psi_from_shares(e_share, a_share)


def psi_categorical(expected: list, actual: list) -> float:
    """PSI for categorical values."""
    cats = sorted({str(v) for v in expected} | {str(v) for v in actual})
    e = np.array([sum(str(v) == c for v in expected) for c in cats], dtype=float)
    a = np.array([sum(str(v) == c for v in actual) for c in cats], dtype=float)
    if e.sum() == 0 or a.sum() == 0:
        return float("nan")
    return _psi_from_shares(e / e.sum(), a / a.sum())


def _psi_from_shares(e: np.ndarray, a: np.ndarray, eps: float = 1e-4) -> float:
    e = np.clip(e, eps, None)
    a = np.clip(a, eps, None)
    return float(np.sum((a - e) * np.log(a / e)))
