"""DriftGuard scoring API.

Endpoints
  GET  /          status page (release, model version, recent decisions)
  GET  /health    readiness and liveness
  POST /predict   score one or more account applications
  POST /feedback  late label for an earlier prediction (fraud or not)
  GET  /metrics   Prometheus metrics

Every prediction and label is written to stdout as one JSON line. Filebeat ships these lines to
Logstash and Elasticsearch, where Kibana shows them and the drift monitor reads them back.
"""

from __future__ import annotations

import json
import os
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

import lightgbm as lgb
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import HTMLResponse, PlainTextResponse
from prometheus_client import CONTENT_TYPE_LATEST, Counter, Histogram, generate_latest
from pydantic import BaseModel, Field

from pipeline.features import FEATURES, to_frame


class Settings:
    """Read at startup (not import) so tests and containers can change them."""

    def __init__(self) -> None:
        self.model_dir = Path(os.getenv("DG_MODEL_DIR", "model"))
        self.release = os.getenv("DG_RELEASE", "dev")
        self.api_key = os.getenv("DG_API_KEY", "")  # injected from Vault through a Kubernetes Secret
        self.message = os.getenv("DG_MESSAGE", "")


settings = Settings()

PAGE_TITLE = "DriftGuard"
PAGE_TAGLINE = (
    "Fraud scoring with a model that is tested, gated and monitored for drift before and after every release."
)


PREDICTIONS = Counter("dg_predictions_total", "Scored applications", ["release", "model_version", "flagged"])
LABELS = Counter("dg_labels_total", "Late labels received", ["release", "label"])
LATENCY = Histogram("dg_predict_seconds", "Time to score one request", ["release"])
ERRORS = Counter("dg_errors_total", "Failed requests", ["release", "endpoint"])


def emit(event: str, **fields) -> None:
    # One JSON object per line on stdout: Filebeat -> Logstash -> Elasticsearch.
    print(
        json.dumps({"event": event, "release": settings.release, "ts": time.time(), **fields}, default=float),
        flush=True,
    )


class Model:
    def __init__(self, directory: Path) -> None:
        meta = json.loads((directory / "meta.json").read_text())
        self.booster = lgb.Booster(model_file=str(directory / "model.txt"))
        self.threshold = float(meta["threshold"])
        self.version = str(meta.get("version", "unknown"))
        self.meta = meta

    def score(self, rows: list[dict]) -> list[float]:
        return self.booster.predict(to_frame(rows)).tolist()


model: Model | None = None


@asynccontextmanager
async def lifespan(_: FastAPI):
    global model, settings
    settings = Settings()
    model = Model(settings.model_dir)
    emit("startup", model_version=model.version, threshold=model.threshold)
    yield


app = FastAPI(title="DriftGuard", version="0.1.0", lifespan=lifespan)


class PredictRequest(BaseModel):
    rows: list[dict] = Field(..., min_length=1, max_length=500)
    # Optional ids from the caller (the replayer uses them to send labels later)
    ids: list[str] | None = None
    # Free-form tags copied into the logs, e.g. the replay scenario
    tags: dict[str, str] | None = None


class FeedbackItem(BaseModel):
    id: str
    label: int = Field(..., ge=0, le=1)


class FeedbackRequest(BaseModel):
    items: list[FeedbackItem] = Field(..., min_length=1, max_length=2000)
    tags: dict[str, str] | None = None


def check_key(key: str | None) -> None:
    if settings.api_key and key != settings.api_key:
        raise HTTPException(status_code=401, detail="invalid api key")


@app.get("/health")
def health() -> dict:
    if model is None:
        raise HTTPException(status_code=503, detail="model not loaded")
    return {"status": "ok", "release": settings.release, "model_version": model.version}


@app.post("/predict")
def predict(req: PredictRequest, x_api_key: str | None = Header(default=None)) -> dict:
    check_key(x_api_key)
    assert model is not None
    if req.ids is not None and len(req.ids) != len(req.rows):
        raise HTTPException(status_code=422, detail="ids and rows must have the same length")
    started = time.perf_counter()
    try:
        scores = model.score(req.rows)
    except ValueError as exc:
        ERRORS.labels(settings.release, "predict").inc()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    LATENCY.labels(settings.release).observe(time.perf_counter() - started)
    ids = req.ids or [uuid.uuid4().hex for _ in req.rows]
    results = []
    for pid, row, score in zip(ids, req.rows, scores, strict=True):
        flagged = score > model.threshold
        PREDICTIONS.labels(settings.release, model.version, str(flagged).lower()).inc()
        features = {k: row.get(k) for k in FEATURES}
        emit(
            "prediction",
            id=pid,
            model_version=model.version,
            score=round(score, 6),
            flagged=flagged,
            features=features,
            tags=req.tags or {},
        )
        results.append({"id": pid, "score": score, "flagged": flagged})
    return {"model_version": model.version, "release": settings.release, "results": results}


@app.post("/feedback")
def feedback(req: FeedbackRequest, x_api_key: str | None = Header(default=None)) -> dict:
    check_key(x_api_key)
    for item in req.items:
        LABELS.labels(settings.release, str(item.label)).inc()
        emit("label", id=item.id, label=item.label, tags=req.tags or {})
    return {"received": len(req.items)}


@app.get("/metrics")
def metrics() -> PlainTextResponse:
    return PlainTextResponse(generate_latest(), media_type=CONTENT_TYPE_LATEST)


@app.get("/", response_class=HTMLResponse)
def index() -> str:
    assert model is not None
    m = model.meta.get("metrics", {})
    tpr = m.get("valid_tpr_at_5fpr")
    trained = model.meta.get("trained_at", "?")
    reason = model.meta.get("reason", "?")
    message = f"<p class='msg'>{settings.message}</p>" if settings.message else ""
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{PAGE_TITLE}</title>
<style>
body{{font-family:system-ui,sans-serif;max-width:720px;margin:40px auto;padding:0 16px;color:#1d2433;background:#f7f8fa}}
h1{{margin-bottom:4px}} .tag{{color:#5b6475;margin-top:0}}
table{{border-collapse:collapse;width:100%;background:#fff}} td{{border:1px solid #dde1e8;padding:8px 12px}}
td:first-child{{color:#5b6475;width:45%}} .msg{{background:#e8f1ff;padding:10px 12px;border-radius:6px}}
</style></head><body>
<h1>{PAGE_TITLE}</h1><p class="tag">{PAGE_TAGLINE}</p>{message}
<table>
<tr><td>Release (image tag)</td><td><b>{settings.release}</b></td></tr>
<tr><td>Model version (MLflow)</td><td><b>{model.version}</b></td></tr>
<tr><td>Why it was trained</td><td>{reason}</td></tr>
<tr><td>Trained at (UTC)</td><td>{trained}</td></tr>
<tr><td>Fraud caught at a 5% alert rate (validation)</td><td>{"-" if tpr is None else f"{tpr:.1%}"}</td></tr>
<tr><td>Alert threshold</td><td>{model.threshold:.4f}</td></tr>
</table>
<p class="tag">POST /predict to score applications. Logs go to Kibana; the drift monitor reads them back.</p>
</body></html>"""
