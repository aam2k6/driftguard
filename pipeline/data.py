"""Loading the BAF base file and the labelled live rows."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from pipeline import config
from pipeline.features import LABEL, TIME


def load_base(path: Path | None = None) -> pd.DataFrame:
    df = pd.read_csv(path or config.data_path())
    return df.drop(columns=["device_fraud_count"], errors="ignore")


def months(df: pd.DataFrame, which: list[int]) -> pd.DataFrame:
    return df[df[TIME].isin(which)].reset_index(drop=True)


def load_live(path: str | Path | None) -> pd.DataFrame | None:
    """Labelled production rows exported from Elasticsearch by pipeline.fetch_live (parquet)."""
    if not path or not Path(path).exists():
        return None
    live = pd.read_parquet(path)
    live = live.dropna(subset=[LABEL])
    return live if len(live) else None


def split_live(live: pd.DataFrame, holdout_share: float = 0.4) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Oldest rows go to training, the most recent rows are kept out to judge the models."""
    live = live.sort_values("ts").reset_index(drop=True)
    cut = int(len(live) * (1 - holdout_share))
    return live.iloc[:cut].reset_index(drop=True), live.iloc[cut:].reset_index(drop=True)
