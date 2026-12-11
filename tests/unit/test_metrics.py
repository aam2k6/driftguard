import numpy as np

from pipeline.metrics import bootstrap_diff, psi, psi_categorical, threshold_for_fpr, tpr_at_fpr


def test_threshold_flags_requested_share_of_legit_rows():
    rng = np.random.default_rng(0)
    y = np.zeros(10_000, dtype=int)
    s = rng.random(10_000)
    thr = threshold_for_fpr(y, s, 0.05)
    assert abs((s > thr).mean() - 0.05) < 0.005


def test_perfect_model_catches_all_fraud():
    y = np.array([0] * 100 + [1] * 10)
    s = np.concatenate([np.linspace(0, 0.5, 100), np.full(10, 0.9)])
    assert tpr_at_fpr(y, s) == 1.0


def test_random_model_catches_about_the_alert_rate():
    rng = np.random.default_rng(1)
    y = (rng.random(50_000) < 0.05).astype(int)
    s = rng.random(50_000)
    assert abs(tpr_at_fpr(y, s) - 0.05) < 0.02


def test_psi_is_small_for_same_distribution_and_large_for_shift():
    rng = np.random.default_rng(2)
    a = rng.normal(0, 1, 20_000)
    assert psi(a, rng.normal(0, 1, 20_000)) < 0.02
    assert psi(a, rng.normal(1.5, 1, 20_000)) > 0.25


def test_psi_categorical():
    assert psi_categorical(["a"] * 50 + ["b"] * 50, ["a"] * 50 + ["b"] * 50) < 1e-6
    assert psi_categorical(["a"] * 90 + ["b"] * 10, ["a"] * 10 + ["b"] * 90) > 0.25


def test_bootstrap_detects_a_clearly_better_model():
    rng = np.random.default_rng(3)
    y = (rng.random(20_000) < 0.05).astype(int)
    good = y * 0.6 + rng.random(20_000) * 0.5
    bad = rng.random(20_000)
    mean, lo, hi = bootstrap_diff(y, good, bad, n=50)
    assert lo > 0 and mean > 0.5
