"""Export labelled production rows from Elasticsearch for retraining and for the gate.

A row is usable once its late label has arrived: the prediction event holds the features as the
API saw them, and a separate label event (same id) holds the outcome.
"""

from __future__ import annotations

import argparse

import httpx
import pandas as pd

from pipeline import config
from pipeline.features import FEATURES, LABEL

INDEX = "driftguard-logs-*"


def scroll(client: httpx.Client, query: dict, fields: list[str]) -> list[dict]:
    r = client.post(
        f"/{INDEX}/_search",
        params={"scroll": "2m"},
        json={"size": 5000, "query": query, "_source": fields, "sort": ["_doc"]},
    )
    r.raise_for_status()
    body = r.json()
    hits, sid = body["hits"]["hits"], body.get("_scroll_id")
    out = [h["_source"] for h in hits]
    while hits:
        r = client.post("/_search/scroll", json={"scroll": "2m", "scroll_id": sid})
        r.raise_for_status()
        body = r.json()
        hits, sid = body["hits"]["hits"], body.get("_scroll_id")
        out.extend(h["_source"] for h in hits)
    if sid:
        client.request("DELETE", "/_search/scroll", json={"scroll_id": sid})
    return out


def fetch(
    since: str = "now-7d", scenario: str | None = None, model_version: str | None = None
) -> pd.DataFrame:
    with httpx.Client(base_url=config.ES_URL, timeout=60) as c:
        time_filter = {"range": {"@timestamp": {"gte": since}}}
        labels = scroll(
            c,
            {"bool": {"filter": [{"term": {"dg.event": "label"}}, time_filter]}},
            ["dg.id", "dg.label"],
        )
        if not labels:
            return pd.DataFrame()
        must = [{"term": {"dg.event": "prediction"}}, time_filter]
        if scenario:
            must.append({"term": {"dg.tags.scenario": scenario}})
        if model_version:
            must.append({"term": {"dg.model_version": model_version}})
        preds = scroll(
            c,
            {"bool": {"filter": must}},
            ["dg.id", "dg.ts", "dg.score", "dg.model_version", "dg.features", "dg.tags"],
        )
    lab = pd.DataFrame([{"id": x["dg"]["id"], LABEL: x["dg"]["label"]} for x in labels]).drop_duplicates("id")
    rows = []
    for p in preds:
        d = p["dg"]
        rows.append(
            {
                "id": d["id"],
                "ts": d["ts"],
                "score": d["score"],
                "model_version": d.get("model_version"),
                "scenario": (d.get("tags") or {}).get("scenario", ""),
                **{f: d["features"].get(f) for f in FEATURES},
            }
        )
    pred = pd.DataFrame(rows).drop_duplicates("id")
    return pred.merge(lab, on="id", how="inner").sort_values("ts").reset_index(drop=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default="live.parquet")
    ap.add_argument("--since", default="now-7d")
    args = ap.parse_args()
    df = fetch(args.since)
    df.to_parquet(args.out)
    fraud = int(df[LABEL].sum()) if len(df) else 0
    print(f"exported {len(df)} labelled live rows ({fraud} fraud) -> {args.out}")


if __name__ == "__main__":
    main()
