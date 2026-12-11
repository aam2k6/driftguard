import json

import pytest
from fastapi.testclient import TestClient

from tests.unit.conftest import sample_row


@pytest.fixture()
def client(model_dir, monkeypatch):
    monkeypatch.setenv("DG_MODEL_DIR", str(model_dir))
    monkeypatch.setenv("DG_RELEASE", "test-release")
    monkeypatch.setenv("DG_API_KEY", "secret")
    import api.main

    with TestClient(api.main.app) as c:
        yield c


def test_health_reports_release_and_model(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "release": "test-release", "model_version": "test-1"}


def test_predict_requires_api_key(client):
    r = client.post("/predict", json={"rows": [sample_row()]})
    assert r.status_code == 401


def test_predict_scores_and_logs(client, capsys):
    r = client.post(
        "/predict",
        json={"rows": [sample_row(1), sample_row(2)], "ids": ["a", "b"]},
        headers={"x-api-key": "secret"},
    )
    assert r.status_code == 200
    body = r.json()
    assert [x["id"] for x in body["results"]] == ["a", "b"]
    assert all(0 <= x["score"] <= 1 for x in body["results"])
    lines = [json.loads(line) for line in capsys.readouterr().out.splitlines() if line.startswith("{")]
    preds = [x for x in lines if x["event"] == "prediction"]
    assert {p["id"] for p in preds} == {"a", "b"}
    assert preds[0]["release"] == "test-release" and "features" in preds[0]


def test_predict_rejects_bad_rows(client):
    r = client.post("/predict", json={"rows": [{"income": 1}]}, headers={"x-api-key": "secret"})
    assert r.status_code == 422


def test_feedback_is_logged(client, capsys):
    r = client.post("/feedback", json={"items": [{"id": "a", "label": 1}]}, headers={"x-api-key": "secret"})
    assert r.json() == {"received": 1}
    assert '"event": "label"' in capsys.readouterr().out


def test_page_shows_release(client):
    assert "test-release" in client.get("/").text
