"""Drift monitor. Jenkins runs it every few minutes (jenkins/Jenkinsfile.monitor).

It looks at the most recent labelled predictions made by the model that is serving now, and asks two
separate questions:
  1. Has the input changed?   PSI of the model score and of the most important features against
                              the validation month the model was tuned on.
  2. Is fraud being missed?   Recall at the deployed threshold on late labels, compared with the
                              recall the model had on validation (Wilson 95% upper bound).

Decision table
  input drift | recall drop | action
  ------------+-------------+-----------------------------------------------
  no          | no          | healthy
  yes         | no          | harmless drift: record it, do not retrain
  yes         | yes         | retrain
  no          | yes         | concept drift (fraud changed, inputs did not): retrain

A retrain is requested only after two retrain verdicts in a row (debounce) and never within the
cooldown after the last request or promotion.
"""

from __future__ import annotations

import argparse
import json
import math
import tempfile
import time

import httpx
import lightgbm as lgb
import numpy as np
import pandas as pd

from pipeline import config, data, decisions, registry
from pipeline.features import CATEGORIES, LABEL, NUMERIC, to_frame
from pipeline.fetch_live import fetch
from pipeline.metrics import psi, psi_categorical, recall_at_threshold

PSI_LIMIT = 0.25  # "large shift" by the usual PSI reading
RECALL_MARGIN = 0.10  # alarm when even the optimistic recall is 10 points below validation
MIN_FRAUD = 30  # labelled fraud cases needed before judging recall
WINDOW = 10000  # most recent labelled predictions
TOP_FEATURES = 10
COOLDOWN_MIN = 30


def wilson_upper(successes: int, n: int, z: float = 1.96) -> float:
    if n == 0:
        return float("nan")
    p = successes / n
    denom = 1 + z * z / n
    centre = p + z * z / (2 * n)
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))
    return (centre + margin) / denom


def serving_version(app_url: str) -> str | None:
    try:
        return str(httpx.get(f"{app_url}/health", timeout=5).json()["model_version"])
    except (httpx.HTTPError, KeyError, ValueError):
        return None


def recent_decisions(kind: str, minutes: int) -> list[dict]:
    q = {
        "size": 20,
        "sort": [{"@timestamp": "desc"}],
        "query": {
            "bool": {
                "filter": [
                    {"term": {"kind": kind}},
                    {"range": {"@timestamp": {"gte": f"now-{minutes}m"}}},
                ]
            }
        },
    }
    try:
        r = httpx.post(f"{config.ES_URL}/driftguard-decisions/_search", json=q, timeout=10)
        r.raise_for_status()
        return [h["_source"] for h in r.json()["hits"]["hits"]]
    except httpx.HTTPError:
        return []


def check(window: pd.DataFrame, model_dir, reference: pd.DataFrame) -> dict:
    meta = json.loads((model_dir / "meta.json").read_text())
    booster = lgb.Booster(model_file=str(model_dir / "model.txt"))
    threshold = float(meta["threshold"])
    ref_scores = booster.predict(to_frame(reference))
    expected_recall = recall_at_threshold(reference[LABEL].to_numpy(), ref_scores, threshold)

    # 1. Input drift
    top = [f for f in meta.get("importance", {}) if f in NUMERIC or f in CATEGORIES][:TOP_FEATURES]
    shifts = {"score": psi(ref_scores, window["score"].to_numpy())}
    for f in top:
        if f in CATEGORIES:
            shifts[f] = psi_categorical(reference[f].tolist(), window[f].tolist())
        else:
            shifts[f] = psi(reference[f].to_numpy(), pd.to_numeric(window[f], errors="coerce").to_numpy())
    # Also watch every other feature, so a shift outside the top list is still reported.
    for f in NUMERIC:
        if f not in shifts:
            shifts[f] = psi(reference[f].to_numpy(), pd.to_numeric(window[f], errors="coerce").to_numpy())
    worst_feature, worst_psi = max(shifts.items(), key=lambda kv: kv[1] if not np.isnan(kv[1]) else -1)
    drift = worst_psi > PSI_LIMIT

    # 2. Performance on late labels
    y = window[LABEL].to_numpy().astype(int)
    caught = int(((window["score"].to_numpy() > threshold) & (y == 1)).sum())
    n_fraud = int(y.sum())
    live_recall = caught / n_fraud if n_fraud else float("nan")
    upper = wilson_upper(caught, n_fraud)
    enough = n_fraud >= MIN_FRAUD
    drop = enough and upper < expected_recall - RECALL_MARGIN

    if not enough:
        verdict, reason = (
            "waiting",
            (
                f"Only {n_fraud} labelled fraud cases so far (need {MIN_FRAUD}); input drift "
                f"{'detected in ' + worst_feature if drift else 'not detected'} (max PSI {worst_psi:.2f})."
            ),
        )
    elif drift and not drop:
        verdict, reason = (
            "harmless-drift",
            (
                f"Inputs shifted ({worst_feature} PSI {worst_psi:.2f}) but the model still catches "
                f"{live_recall:.0%} of fraud (validation {expected_recall:.0%}). No retrain."
            ),
        )
    elif drop and drift:
        verdict, reason = (
            "retrain",
            (
                f"Inputs shifted ({worst_feature} PSI {worst_psi:.2f}) and fraud caught fell to "
                f"{live_recall:.0%} from {expected_recall:.0%}. Retrain needed."
            ),
        )
    elif drop:
        verdict, reason = (
            "retrain",
            (
                f"Concept drift: inputs look normal (max PSI {worst_psi:.2f}) but fraud caught fell to "
                f"{live_recall:.0%} from {expected_recall:.0%}. Fraud has changed; retrain needed."
            ),
        )
    else:
        verdict, reason = (
            "healthy",
            (
                f"Healthy: catches {live_recall:.0%} of fraud (validation {expected_recall:.0%}), "
                f"max PSI {worst_psi:.2f} ({worst_feature})."
            ),
        )
    return {
        "verdict": verdict,
        "reason": reason,
        "rows": len(window),
        "fraud": n_fraud,
        "live_recall": live_recall,
        "recall_upper": upper,
        "expected_recall": expected_recall,
        "max_psi": worst_psi,
        "max_psi_feature": worst_feature,
        "psi": {k: round(v, 4) for k, v in shifts.items()},
        "threshold": threshold,
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-url", default="http://localhost:8081")
    ap.add_argument("--since", default="now-3h")
    ap.add_argument("--out", default="monitor.json")
    args = ap.parse_args()

    version = serving_version(args.app_url)
    result: dict = {"retrain": False, "model_version": version}
    if not version:
        result |= {"verdict": "unknown", "reason": "The API did not answer /health."}
        decisions.write_json(args.out, result)
        print(result["reason"])
        return 0

    window = fetch(args.since, model_version=version).tail(WINDOW)
    if window.empty:
        result |= {
            "verdict": "waiting",
            "reason": f"No labelled predictions yet for model version {version}.",
        }
        decisions.write_json(args.out, result)
        print(result["reason"])
        return 0

    reference = data.months(data.load_base(), config.VALID_MONTHS).sample(30000, random_state=3)
    with tempfile.TemporaryDirectory() as tmp:
        model_dir = registry.download(version, f"{tmp}/serving")
        result |= check(window, model_dir, reference)

    if result["verdict"] == "retrain":
        previous = recent_decisions("drift", COOLDOWN_MIN)
        recent_retrain = [d for d in previous if d.get("decision") == "retrain-requested"]
        recent_promo = recent_decisions("promotion", COOLDOWN_MIN)
        last = previous[0] if previous else {}
        if recent_retrain or recent_promo:
            result["reason"] += f" Cooldown: a retrain or promotion happened in the last {COOLDOWN_MIN} min."
            decision = "retrain-cooldown"
        elif last.get("verdict") != "retrain":
            result["reason"] += " Waiting for one more check to confirm (debounce)."
            decision = "retrain-pending"
        else:
            result["retrain"] = True
            decision = "retrain-requested"
    else:
        decision = result["verdict"]

    decisions.record(
        "drift",
        decision,
        result["reason"],
        verdict=result["verdict"],
        model_version=version,
        metrics={k: result[k] for k in ("rows", "fraud", "live_recall", "expected_recall", "max_psi")},
        psi=result.get("psi", {}),
        checked_at=time.time(),
    )
    decisions.write_json(args.out, result)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
