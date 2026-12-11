"""Every automated decision (gate, promotion, drift check, rollback) is written to Elasticsearch
as one document with a plain-language reason, so Kibana shows why the system did what it did."""

from __future__ import annotations

import json
import os
import time

import httpx

from pipeline import config


def record(kind: str, decision: str, reason: str, **fields) -> dict:
    doc = {
        "@timestamp": time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime()),
        "kind": kind,
        "decision": decision,
        "reason": reason,
        "build": os.getenv("BUILD_NUMBER", "local"),
        **fields,
    }
    print(f"[{kind}] {decision}: {reason}")
    try:
        httpx.post(f"{config.ES_URL}/driftguard-decisions/_doc", json=doc, timeout=5).raise_for_status()
    except httpx.HTTPError as exc:  # logging must never break a release
        print(f"warning: could not write decision to Elasticsearch: {exc}")
    return doc


def write_json(path: str, doc: dict) -> None:
    with open(path, "w") as f:
        json.dump(doc, f, indent=2, default=float)
