"""Settings, read from environment variables so Jenkins, Compose and Kubernetes can override them."""

from __future__ import annotations

import os
from pathlib import Path

MODEL_NAME = os.getenv("DG_MODEL_NAME", "driftguard-fraud")
EXPERIMENT = os.getenv("DG_EXPERIMENT", "driftguard")
MLFLOW_URI = os.getenv("MLFLOW_TRACKING_URI", "http://localhost:5000")
ES_URL = os.getenv("DG_ES_URL", "http://localhost:9200")
ES_INDEX = os.getenv("DG_ES_INDEX", "driftguard-*")


def data_path() -> Path:
    """Location of BAF Base.csv. /opt/driftguard/data is shared with the jenkins user."""
    for candidate in (
        os.getenv("DG_DATA"),
        "/opt/driftguard/data/Base.csv",
        str(Path.home() / "driftguard-data/raw/Base.csv"),
    ):
        if candidate and Path(candidate).exists():
            return Path(candidate)
    raise FileNotFoundError("BAF Base.csv not found. Set DG_DATA or run scripts/host-setup.sh")


# Time split. The months come from the dataset itself, so there is no leakage from the future.
TRAIN_MONTHS = [0, 1, 2, 3, 4]
VALID_MONTHS = [5]  # threshold and the "old data" regression guard
LIVE_MONTHS = [6, 7]  # replayed as production traffic

# Gate settings
MIN_BASELINE_TPR = 0.30  # first model must catch at least 30% of fraud at a 5% alert rate
MAX_OLD_DROP = 0.03  # a new model may lose at most 3 points on the old holdout
