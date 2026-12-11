"""Feature definitions shared by training, the API and the monitor.

The API image copies this file, so it must only depend on numpy and pandas.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

LABEL = "fraud_bool"
TIME = "month"

# Fixed category lists so training, serving and monitoring always encode the same way.
CATEGORIES: dict[str, list[str]] = {
    "payment_type": ["AA", "AB", "AC", "AD", "AE"],
    "employment_status": ["CA", "CB", "CC", "CD", "CE", "CF", "CG"],
    "housing_status": ["BA", "BB", "BC", "BD", "BE", "BF", "BG"],
    "source": ["INTERNET", "TELEAPP"],
    "device_os": ["linux", "macintosh", "other", "windows", "x11"],
}

NUMERIC: list[str] = [
    "income",
    "name_email_similarity",
    "prev_address_months_count",
    "current_address_months_count",
    "customer_age",
    "days_since_request",
    "intended_balcon_amount",
    "zip_count_4w",
    "velocity_6h",
    "velocity_24h",
    "velocity_4w",
    "bank_branch_count_8w",
    "date_of_birth_distinct_emails_4w",
    "credit_risk_score",
    "email_is_free",
    "phone_home_valid",
    "phone_mobile_valid",
    "bank_months_count",
    "has_other_cards",
    "proposed_credit_limit",
    "foreign_request",
    "session_length_in_minutes",
    "keep_alive_session",
    "device_distinct_emails_8w",
]

# device_fraud_count is constant (0) in the BAF base file, so it carries no signal.
FEATURES: list[str] = NUMERIC + list(CATEGORIES)


def to_frame(rows: list[dict] | pd.DataFrame) -> pd.DataFrame:
    """Return a model-ready frame with the fixed column order and category encoding.

    Unknown categories become NaN, which LightGBM treats as missing instead of failing.
    """
    df = pd.DataFrame(rows) if not isinstance(rows, pd.DataFrame) else rows
    missing = [c for c in FEATURES if c not in df.columns]
    if missing:
        raise ValueError(f"missing features: {', '.join(missing)}")
    out = df[FEATURES].copy()
    for col in NUMERIC:
        out[col] = pd.to_numeric(out[col], errors="coerce").astype(np.float64)
    for col, cats in CATEGORIES.items():
        values = out[col].astype("string")
        out[col] = pd.Categorical(values.where(values.isin(cats)), categories=cats)
    return out
