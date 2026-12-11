"""Train a challenger model and register it in MLflow.

Usage:
    python -m pipeline.train --reason initial
    python -m pipeline.train --reason retrain --live live.parquet

Writes model/ (model.txt + meta.json) and challenger.json with the registered version.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import time
from pathlib import Path

import lightgbm as lgb
import numpy as np
import pandas as pd

from pipeline import config, data
from pipeline.features import FEATURES, LABEL, to_frame
from pipeline.metrics import threshold_for_fpr, tpr_at_fpr

PARAMS = {
    "objective": "binary",
    "learning_rate": 0.05,
    "num_leaves": 31,
    "min_child_samples": 200,
    "feature_fraction": 0.8,
    "bagging_fraction": 0.8,
    "bagging_freq": 1,
    "lambda_l2": 1.0,
    "verbose": -1,
    "seed": 7,
    "num_threads": 8,
}
ROUNDS = 600
LIVE_WEIGHT = 5.0  # recent production rows count more than old history


def file_md5(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_training_set(
    base: pd.DataFrame, live_train: pd.DataFrame | None
) -> tuple[pd.DataFrame, np.ndarray]:
    train = data.months(base, config.TRAIN_MONTHS)
    weights = np.ones(len(train))
    if live_train is not None and len(live_train):
        train = pd.concat([train, live_train[FEATURES + [LABEL]]], ignore_index=True)
        weights = np.concatenate([weights, np.full(len(live_train), LIVE_WEIGHT)])
    return train, weights


def train_model(train: pd.DataFrame, weights: np.ndarray, valid: pd.DataFrame) -> lgb.Booster:
    dtrain = lgb.Dataset(to_frame(train), train[LABEL].to_numpy(), weight=weights)
    dvalid = lgb.Dataset(to_frame(valid), valid[LABEL].to_numpy(), reference=dtrain)
    return lgb.train(
        PARAMS,
        dtrain,
        num_boost_round=ROUNDS,
        valid_sets=[dvalid],
        callbacks=[lgb.early_stopping(50, verbose=False)],
    )


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--reason", default="initial", choices=["initial", "retrain", "code"])
    ap.add_argument("--live", default=None, help="parquet of labelled live rows (from pipeline.fetch_live)")
    ap.add_argument("--out", default="model")
    ap.add_argument("--no-mlflow", action="store_true", help="train locally without registering")
    args = ap.parse_args()

    started = time.time()
    data_file = config.data_path()
    base = data.load_base(data_file)
    valid = data.months(base, config.VALID_MONTHS)

    live = data.load_live(args.live)
    live_train, live_holdout = (None, None)
    if live is not None:
        live_train, live_holdout = data.split_live(live)

    train, weights = build_training_set(base, live_train)
    booster = train_model(train, weights, valid)

    valid_scores = booster.predict(to_frame(valid))
    threshold = threshold_for_fpr(valid[LABEL].to_numpy(), valid_scores)
    metrics = {
        "valid_tpr_at_5fpr": tpr_at_fpr(valid[LABEL].to_numpy(), valid_scores),
        "train_rows": float(len(train)),
        "live_train_rows": float(0 if live_train is None else len(live_train)),
        "best_iteration": float(booster.best_iteration),
    }
    if live_holdout is not None and live_holdout[LABEL].sum() > 0:
        s = booster.predict(to_frame(live_holdout))
        metrics["recent_tpr_at_5fpr"] = tpr_at_fpr(live_holdout[LABEL].to_numpy(), s)

    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    booster.save_model(out / "model.txt", num_iteration=booster.best_iteration)
    importance = dict(
        zip(booster.feature_name(), booster.feature_importance("gain").round(1).tolist(), strict=True)
    )
    meta = {
        "threshold": threshold,
        "features": FEATURES,
        "reason": args.reason,
        "trained_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "train_months": config.TRAIN_MONTHS,
        "live_train_rows": int(metrics["live_train_rows"]),
        "data_md5": file_md5(data_file),
        "metrics": metrics,
        "importance": dict(sorted(importance.items(), key=lambda kv: -kv[1])),
        "version": "local",
    }
    if live_holdout is not None:
        live_holdout.to_parquet(out.parent / "recent_holdout.parquet")

    if not args.no_mlflow:
        meta["version"] = register(out, meta, metrics, args)
    (out / "meta.json").write_text(json.dumps(meta, indent=2))
    Path("challenger.json").write_text(json.dumps({"version": meta["version"]}))
    print(
        f"trained in {time.time() - started:.0f}s, version={meta['version']}, "
        f"valid TPR@5%FPR={metrics['valid_tpr_at_5fpr']:.3f}, threshold={threshold:.4f}"
    )


def register(out: Path, meta: dict, metrics: dict, args: argparse.Namespace) -> str:
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(config.MLFLOW_URI)
    mlflow.set_experiment(config.EXPERIMENT)
    with mlflow.start_run(run_name=f"train-{args.reason}") as run:
        mlflow.log_params({k: v for k, v in PARAMS.items() if k != "verbose"})
        mlflow.log_params({"reason": args.reason, "data_md5": meta["data_md5"], "rounds": ROUNDS})
        mlflow.log_metrics(metrics)
        (out / "meta.json").write_text(json.dumps(meta, indent=2))
        mlflow.log_artifacts(str(out), artifact_path="model")
        client = MlflowClient()
        try:
            client.get_registered_model(config.MODEL_NAME)
        except Exception:
            client.create_registered_model(
                config.MODEL_NAME, description="LightGBM fraud model for BAF account applications"
            )
        mv = client.create_model_version(
            config.MODEL_NAME, source=f"{run.info.artifact_uri}/model", run_id=run.info.run_id
        )
        client.set_registered_model_alias(config.MODEL_NAME, "challenger", mv.version)
        return str(mv.version)


if __name__ == "__main__":
    main()
