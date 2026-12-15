"""Generate the DriftGuard Kibana dashboard as saved objects (NDJSON).

    uv run python scripts/kibana_dashboard.py            # writes the logging role's NDJSON file
    uv run python scripts/kibana_dashboard.py --import   # also imports it into http://localhost:5601

The logging role imports the same file, so a rebuilt cluster gets the dashboard back.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import httpx

OUT = Path(__file__).resolve().parent.parent / "ansible/roles/logging/files/kibana-dashboards.ndjson"
LOGS, DECISIONS = "driftguard-logs", "driftguard-decisions"
PRED = 'dg.event : "prediction"'
DRIFT = 'kind : "drift" and metrics.live_recall : *'


def count_col(label="Count of records"):
    return {
        "label": label,
        "dataType": "number",
        "operationType": "count",
        "isBucketed": False,
        "scale": "ratio",
        "sourceField": "___records___",
        "params": {"emptyAsNull": True},
    }


def date_col():
    return {
        "label": "@timestamp",
        "dataType": "date",
        "operationType": "date_histogram",
        "sourceField": "@timestamp",
        "isBucketed": True,
        "scale": "interval",
        "params": {"interval": "auto", "includeEmptyRows": True, "dropPartials": False},
    }


def terms_col(field, size=6, order_by="count"):
    return {
        "label": f"Top values of {field}",
        "dataType": "string",
        "operationType": "terms",
        "sourceField": field,
        "isBucketed": True,
        "scale": "ordinal",
        "params": {
            "size": size,
            "orderBy": {"type": "column", "columnId": order_by},
            "orderDirection": "desc",
            "otherBucket": True,
            "missingBucket": False,
            "parentFormat": {"id": "terms"},
        },
    }


def avg_col(field, label):
    return {
        "label": label,
        "customLabel": True,
        "dataType": "number",
        "operationType": "average",
        "sourceField": field,
        "isBucketed": False,
        "scale": "ratio",
        "params": {"emptyAsNull": True},
    }


def column_order(columns: dict) -> list[str]:
    """Lens nests buckets in this order: breakdown (terms) first, then the date axis, then metrics.
    A metric before a bucket breaks the chart ("Provided column name or index is invalid")."""

    def rank(col_id: str) -> int:
        col = columns[col_id]
        if not col["isBucketed"]:
            return 2
        return 1 if col["operationType"] == "date_histogram" else 0

    return sorted(columns, key=rank)


def lens(obj_id, title, index, query, columns, visualization, vis_type):
    state = {
        "datasourceStates": {
            "formBased": {
                "layers": {
                    "layer1": {
                        "columns": columns,
                        "columnOrder": column_order(columns),
                        "incompleteColumns": {},
                    }
                }
            }
        },
        "visualization": visualization,
        "query": {"query": query, "language": "kuery"},
        "filters": [],
        "internalReferences": [],
        "adHocDataViews": {},
    }
    return {
        "id": obj_id,
        "type": "lens",
        "attributes": {"title": title, "description": "", "visualizationType": vis_type, "state": state},
        "references": [
            {"type": "index-pattern", "id": index, "name": "indexpattern-datasource-layer-layer1"}
        ],
    }


def xy(obj_id, title, index, query, columns, x, y, split=None, series="line"):
    layer = {
        "layerId": "layer1",
        "layerType": "data",
        "seriesType": series,
        "xAccessor": x,
        "accessors": [y] if isinstance(y, str) else list(y),
        "position": "top",
        "showGridlines": False,
    }
    if split:
        layer["splitAccessor"] = split
    vis = {
        "legend": {"isVisible": True, "position": "right"},
        "valueLabels": "hide",
        "preferredSeriesType": series,
        "layers": [layer],
    }
    return lens(obj_id, title, index, query, columns, vis, "lnsXY")


def metric(obj_id, title, index, query):
    vis = {"layerId": "layer1", "layerType": "data", "metricAccessor": "count"}
    return lens(obj_id, title, index, query, {"count": count_col(title)}, vis, "lnsMetric")


def saved_search(obj_id, title, index, query, columns):
    source = {
        "query": {"query": query, "language": "kuery"},
        "filter": [],
        "indexRefName": "kibanaSavedObjectMeta.searchSourceJSON.index",
    }
    return {
        "id": obj_id,
        "type": "search",
        "attributes": {
            "title": title,
            "description": "",
            "columns": columns,
            "sort": [["@timestamp", "desc"]],
            "kibanaSavedObjectMeta": {"searchSourceJSON": json.dumps(source)},
        },
        "references": [
            {"name": "kibanaSavedObjectMeta.searchSourceJSON.index", "type": "index-pattern", "id": index}
        ],
    }


def build() -> list[dict]:
    objs = [
        metric("dg-total-predictions", "Predictions scored", LOGS, PRED),
        metric("dg-fraud-flags", "Applications flagged as fraud", LOGS, PRED + " and dg.flagged : true"),
        xy(
            "dg-traffic-by-release",
            "Traffic by release (image tag)",
            LOGS,
            PRED,
            {"date": date_col(), "count": count_col(), "release": terms_col("dg.release")},
            "date",
            "count",
            "release",
        ),
        xy(
            "dg-traffic-by-model",
            "Traffic by model version",
            LOGS,
            PRED,
            {"date": date_col(), "count": count_col(), "model": terms_col("dg.model_version")},
            "date",
            "count",
            "model",
            series="bar_stacked",
        ),
        xy(
            "dg-avg-score",
            "Average fraud score by model version",
            LOGS,
            PRED,
            {
                "date": date_col(),
                "score": avg_col("dg.score", "Average score"),
                "model": terms_col("dg.model_version", order_by="score"),
            },
            "date",
            "score",
            "model",
        ),
        xy(
            "dg-flags-by-scenario",
            "Traffic by replay scenario",
            LOGS,
            PRED,
            {"scenario": terms_col("dg.tags.scenario"), "count": count_col()},
            "scenario",
            "count",
            series="bar",
        ),
        xy(
            "dg-decisions-by-kind",
            "Automated decisions",
            DECISIONS,
            "",
            {"date": date_col(), "count": count_col(), "decision": terms_col("decision", size=10)},
            "date",
            "count",
            "decision",
            series="bar_stacked",
        ),
        xy(
            "dg-recall",
            "Fraud caught by the live model vs at validation (monitor checks)",
            DECISIONS,
            DRIFT,
            {
                "date": date_col(),
                "live": avg_col("metrics.live_recall", "Fraud caught now"),
                "expected": avg_col("metrics.expected_recall", "Fraud caught at validation"),
            },
            "date",
            ["live", "expected"],
        ),
        xy(
            "dg-psi",
            "Largest input drift (PSI, above 0.25 = big change)",
            DECISIONS,
            DRIFT,
            {"date": date_col(), "psi": avg_col("metrics.max_psi", "Largest PSI")},
            "date",
            "psi",
            series="bar",
        ),
        saved_search(
            "dg-decision-log",
            "Decision log (gate, drift, promotion, rollback)",
            DECISIONS,
            "",
            ["kind", "decision", "reason", "model_version", "build"],
        ),
        saved_search(
            "dg-api-errors",
            "API logs that are not predictions or labels",
            LOGS,
            'not dg.event : "prediction" and not dg.event : "label"',
            ["pod", "dg.event", "dg.release", "message"],
        ),
    ]
    layout = [  # (object index, x, y, w, h)
        (0, 0, 0, 12, 8),
        (1, 12, 0, 12, 8),
        (5, 24, 0, 24, 8),
        (2, 0, 8, 24, 14),
        (3, 24, 8, 24, 14),
        (4, 0, 22, 24, 14),
        (6, 24, 22, 24, 14),
        (7, 0, 36, 24, 14),
        (8, 24, 36, 24, 14),
        (9, 0, 50, 48, 16),
        (10, 0, 66, 48, 12),
    ]
    panels, refs = [], []
    for n, (i, x, y, w, h) in enumerate(layout):
        o = objs[i]
        panels.append(
            {
                "type": o["type"],
                "gridData": {"x": x, "y": y, "w": w, "h": h, "i": str(n)},
                "panelIndex": str(n),
                "embeddableConfig": {},
                "panelRefName": f"panel_{n}",
            }
        )
        refs.append({"name": f"panel_{n}", "type": o["type"], "id": o["id"]})
    dashboard = {
        "id": "driftguard-overview",
        "type": "dashboard",
        "attributes": {
            "title": "DriftGuard overview",
            "description": "Traffic, releases, model versions and every automated decision with its reason.",
            "panelsJSON": json.dumps(panels),
            "optionsJSON": json.dumps({"useMargins": True, "syncColors": True, "hidePanelTitles": False}),
            "timeRestore": True,
            "timeFrom": "now-12h",
            "timeTo": "now",
            "refreshInterval": {"pause": False, "value": 30000},
            "kibanaSavedObjectMeta": {
                "searchSourceJSON": json.dumps({"query": {"query": "", "language": "kuery"}, "filter": []})
            },
        },
        "references": refs,
    }
    # Stamp versions so Kibana only runs migrations newer than this format (otherwise it tries
    # to upgrade the objects from the 7.x Lens format and fails).
    versions = {"lens": "8.9.0", "dashboard": "8.9.0", "search": "8.0.0"}
    for o in objs + [dashboard]:
        o["coreMigrationVersion"] = "8.8.0"
        o["typeMigrationVersion"] = versions[o["type"]]
    return objs + [dashboard]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--import", dest="do_import", action="store_true")
    ap.add_argument("--kibana", default="http://localhost:5601")
    args = ap.parse_args()
    OUT.write_text("".join(json.dumps(o) + "\n" for o in build()))
    print(f"wrote {OUT}")
    if args.do_import:
        r = httpx.post(
            f"{args.kibana}/api/saved_objects/_import",
            params={"overwrite": "true"},
            headers={"kbn-xsrf": "true"},
            files={"file": ("dg.ndjson", OUT.read_bytes())},
            timeout=30,
        )
        body = r.json()
        print("import:", r.status_code, "success" if body.get("success") else body)
        print(f"open {args.kibana}/app/dashboards#/view/driftguard-overview")


if __name__ == "__main__":
    main()
