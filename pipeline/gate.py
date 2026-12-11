"""Quality gate: decide whether the challenger may replace the champion.

Rules
  1. First model (no champion): it must catch at least MIN_BASELINE_TPR of fraud at a 5% alert rate
     on the validation month.
  2. Otherwise the challenger must be better than the champion on the most recent labelled
     production data that neither model trained on. "Better" means the lower end of a 95% paired
     bootstrap interval of the TPR difference is above zero, so a lucky sample is not enough.
  3. And it must not lose more than MAX_OLD_DROP on the old validation month (regression guard).

Exit code 0 = passed, 3 = rejected (Jenkins stops the release but marks the build as not built).
"""

from __future__ import annotations

import argparse
import sys
import tempfile

import lightgbm as lgb
import pandas as pd

from pipeline import config, data, decisions, registry
from pipeline.features import LABEL, to_frame
from pipeline.metrics import bootstrap_diff, tpr_at_fpr

MIN_RECENT_FRAUD = 20


def scores(model_dir, df: pd.DataFrame):
    booster = lgb.Booster(model_file=str(model_dir / "model.txt"))
    return booster.predict(to_frame(df))


def evaluate(challenger_dir, champion_dir, old: pd.DataFrame, recent: pd.DataFrame | None) -> dict:
    y_old = old[LABEL].to_numpy()
    ch_old = tpr_at_fpr(y_old, scores(challenger_dir, old))
    result: dict = {"challenger_old_tpr": ch_old}

    if champion_dir is None:
        passed = ch_old >= config.MIN_BASELINE_TPR
        result |= {
            "passed": passed,
            "reason": (
                f"First model: catches {ch_old:.1%} of fraud at a 5% alert rate on the validation month "
                f"({'meets' if passed else 'below'} the {config.MIN_BASELINE_TPR:.0%} minimum)."
            ),
        }
        return result

    cp_old = tpr_at_fpr(y_old, scores(champion_dir, old))
    result["champion_old_tpr"] = cp_old
    old_drop = cp_old - ch_old

    if recent is None or recent[LABEL].sum() < MIN_RECENT_FRAUD:
        n = 0 if recent is None else int(recent[LABEL].sum())
        result |= {
            "passed": False,
            "reason": (
                f"Not enough recent labelled fraud to prove the new model is better ({n} cases, "
                f"need {MIN_RECENT_FRAUD}). Keeping the current model."
            ),
        }
        return result

    y_new = recent[LABEL].to_numpy()
    ch_new_s, cp_new_s = scores(challenger_dir, recent), scores(champion_dir, recent)
    ch_new, cp_new = tpr_at_fpr(y_new, ch_new_s), tpr_at_fpr(y_new, cp_new_s)
    mean, lo, hi = bootstrap_diff(y_new, ch_new_s, cp_new_s)
    result |= {
        "challenger_recent_tpr": ch_new,
        "champion_recent_tpr": cp_new,
        "recent_rows": len(recent),
        "recent_fraud": int(y_new.sum()),
        "diff_mean": mean,
        "diff_ci_low": lo,
        "diff_ci_high": hi,
        "old_drop": old_drop,
    }
    better = lo > 0
    safe = old_drop <= config.MAX_OLD_DROP
    passed = better and safe
    if passed:
        reason = (
            f"New model catches {ch_new:.1%} of recent fraud vs {cp_new:.1%} for the current model "
            f"(+{mean:.1%}, 95% interval {lo:+.1%} to {hi:+.1%}) and stays within "
            f"{config.MAX_OLD_DROP:.0%} on older data ({ch_old:.1%} vs {cp_old:.1%}). Releasing it."
        )
    elif not better:
        reason = (
            f"New model is not clearly better on recent fraud: {ch_new:.1%} vs {cp_new:.1%} "
            f"(95% interval {lo:+.1%} to {hi:+.1%} includes zero or below). Keeping the current model."
        )
    else:
        reason = (
            f"New model is better on recent fraud ({ch_new:.1%} vs {cp_new:.1%}) but loses "
            f"{old_drop:.1%} on older data (limit {config.MAX_OLD_DROP:.0%}). Keeping the current model."
        )
    result |= {"passed": passed, "reason": reason}
    return result


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--challenger", required=True, help="registered version of the challenger")
    ap.add_argument("--recent", default="recent_holdout.parquet")
    args = ap.parse_args()

    old = data.months(data.load_base(), config.VALID_MONTHS)
    recent = data.load_live(args.recent)
    champion = registry.alias_version("champion")

    with tempfile.TemporaryDirectory() as tmp:
        ch_dir = registry.download(args.challenger, f"{tmp}/challenger")
        cp_dir = registry.download(champion, f"{tmp}/champion") if champion else None
        result = evaluate(ch_dir, cp_dir, old, recent)

    result |= {"challenger": args.challenger, "champion": champion}
    decisions.write_json("decision.json", result)
    decisions.record(
        "gate",
        "passed" if result["passed"] else "rejected",
        result["reason"],
        challenger=args.challenger,
        champion=champion,
        metrics={k: v for k, v in result.items() if isinstance(v, int | float) and not isinstance(v, bool)},
    )
    c = registry.client()
    verdict = "passed" if result["passed"] else "rejected"
    c.set_model_version_tag(config.MODEL_NAME, args.challenger, "gate", verdict)
    c.set_model_version_tag(config.MODEL_NAME, args.challenger, "gate_reason", result["reason"][:4000])
    return 0 if result["passed"] else 3


if __name__ == "__main__":
    sys.exit(main())
