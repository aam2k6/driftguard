"""Runs against the built image started by Docker Compose (make compose-test)."""

import os

import httpx
import pytest

BASE = os.getenv("DG_IT_URL", "http://localhost:18000")
KEY = {"x-api-key": "integration-test-key"}

ROW = {
    "income": 0.3,
    "name_email_similarity": 0.98,
    "prev_address_months_count": -1,
    "current_address_months_count": 25,
    "customer_age": 40,
    "days_since_request": 0.006,
    "intended_balcon_amount": 102.4,
    "payment_type": "AA",
    "zip_count_4w": 1059,
    "velocity_6h": 13096.0,
    "velocity_24h": 7850.9,
    "velocity_4w": 6742.0,
    "bank_branch_count_8w": 5,
    "date_of_birth_distinct_emails_4w": 5,
    "employment_status": "CB",
    "credit_risk_score": 163,
    "email_is_free": 1,
    "housing_status": "BC",
    "phone_home_valid": 0,
    "phone_mobile_valid": 1,
    "bank_months_count": 9,
    "has_other_cards": 0,
    "proposed_credit_limit": 1500.0,
    "foreign_request": 0,
    "source": "INTERNET",
    "session_length_in_minutes": 16.2,
    "device_os": "linux",
    "keep_alive_session": 1,
    "device_distinct_emails_8w": 1,
}


@pytest.fixture(scope="module")
def client():
    with httpx.Client(base_url=BASE, timeout=10) as c:
        yield c


def test_health(client):
    body = client.get("/health").json()
    assert body["status"] == "ok"
    assert body["model_version"] not in ("", "unknown")


def test_predict_with_key(client):
    r = client.post("/predict", json={"rows": [ROW, ROW]}, headers=KEY)
    assert r.status_code == 200
    results = r.json()["results"]
    assert len(results) == 2 and 0.0 <= results[0]["score"] <= 1.0


def test_predict_without_key_is_refused(client):
    assert client.post("/predict", json={"rows": [ROW]}).status_code == 401


def test_metrics_exposed(client):
    assert "dg_predictions_total" in client.get("/metrics").text


def test_status_page(client):
    assert "DriftGuard" in client.get("/").text
