"""Small helpers around the MLflow model registry."""

from __future__ import annotations

import json
import shutil
import tempfile
from pathlib import Path

from pipeline import config


def client():
    import mlflow
    from mlflow import MlflowClient

    mlflow.set_tracking_uri(config.MLFLOW_URI)
    return MlflowClient()


def alias_version(alias: str) -> str | None:
    try:
        return str(client().get_model_version_by_alias(config.MODEL_NAME, alias).version)
    except Exception:
        return None


def download(version: str, dest: str | Path) -> Path:
    """Download one registered version into `dest` and stamp meta.json with its registry version."""
    import mlflow

    dest = Path(dest)
    mv = client().get_model_version(config.MODEL_NAME, version)
    with tempfile.TemporaryDirectory() as tmp:
        local = Path(mlflow.artifacts.download_artifacts(artifact_uri=mv.source, dst_path=tmp))
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(local, dest)
    meta_path = dest / "meta.json"
    meta = json.loads(meta_path.read_text())
    meta["version"] = str(version)
    meta_path.write_text(json.dumps(meta, indent=2))
    return dest
