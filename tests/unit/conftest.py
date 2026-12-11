"""Builds a tiny model on synthetic rows so the API can be tested without the real dataset."""

import json

import lightgbm as lgb
import numpy as np
import pandas as pd
import pytest

from pipeline.features import CATEGORIES, FEATURES, NUMERIC, to_frame


def sample_row(i: int = 0) -> dict:
    row = {c: float((i * 7 + j) % 13) for j, c in enumerate(NUMERIC)}
    for j, (c, cats) in enumerate(CATEGORIES.items()):
        row[c] = cats[(i + j) % len(cats)]
    return row


@pytest.fixture(scope="session")
def model_dir(tmp_path_factory):
    rng = np.random.default_rng(0)
    rows = [sample_row(i) for i in range(400)]
    df = pd.DataFrame(rows)
    y = (df["income"] > 9).astype(int) ^ (rng.random(400) < 0.05)
    booster = lgb.train(
        {"objective": "binary", "verbose": -1, "min_child_samples": 5},
        lgb.Dataset(to_frame(df), y),
        num_boost_round=10,
    )
    d = tmp_path_factory.mktemp("model")
    booster.save_model(d / "model.txt")
    meta = {
        "threshold": 0.5,
        "version": "test-1",
        "features": FEATURES,
        "reason": "test",
        "metrics": {"valid_tpr_at_5fpr": 0.5},
        "trained_at": "now",
    }
    (d / "meta.json").write_text(json.dumps(meta))
    return d
