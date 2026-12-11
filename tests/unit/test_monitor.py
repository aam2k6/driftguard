import json

import lightgbm as lgb
import numpy as np
import pandas as pd
import pytest

from pipeline.features import LABEL, to_frame
from pipeline.monitor import check, wilson_upper
from tests.unit.conftest import sample_row


def test_wilson_upper_bounds():
    assert 0.5 < wilson_upper(50, 100) < 0.65
    assert wilson_upper(0, 50) > 0


@pytest.fixture(scope="module")
def setup(tmp_path_factory):
    """A model where income > 9 means fraud, and a reference set it handles well."""
    rng = np.random.default_rng(0)
    rows = pd.DataFrame([sample_row(i) for i in range(4000)])
    rows["income"] = rng.uniform(0, 12, len(rows))
    rows[LABEL] = (rows["income"] > 9).astype(int)
    booster = lgb.train(
        {"objective": "binary", "verbose": -1, "min_child_samples": 5},
        lgb.Dataset(to_frame(rows), rows[LABEL]),
        num_boost_round=30,
    )
    d = tmp_path_factory.mktemp("serving")
    booster.save_model(d / "model.txt")
    meta = {"threshold": 0.5, "importance": {"income": 10.0, "customer_age": 1.0}}
    (d / "meta.json").write_text(json.dumps(meta))
    return d, booster, rows


def window_from(df, booster):
    w = df.copy()
    w["score"] = booster.predict(to_frame(w))
    return w


def test_healthy(setup):
    d, booster, ref = setup
    assert check(window_from(ref, booster), d, ref)["verdict"] == "healthy"


def test_harmless_drift_does_not_retrain(setup):
    d, booster, ref = setup
    w = ref.copy()
    w["customer_age"] = w["customer_age"] + 50  # big shift in a feature the model ignores
    out = check(window_from(w, booster), d, ref)
    assert out["verdict"] == "harmless-drift" and out["max_psi"] > 0.25


def test_concept_drift_retrains(setup):
    d, booster, ref = setup
    w = ref.copy()
    w[LABEL] = (w["income"] < 3).astype(int)  # fraud now looks different; inputs unchanged
    out = check(window_from(w, booster), d, ref)
    assert out["verdict"] == "retrain" and "Concept drift" in out["reason"]


def test_waits_for_labels(setup):
    d, booster, ref = setup
    w = ref.head(50).copy()
    w[LABEL] = 0
    assert check(window_from(w, booster), d, ref)["verdict"] == "waiting"
