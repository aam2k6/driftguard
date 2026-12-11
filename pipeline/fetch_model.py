"""Download the model to bake into the image.

python -m pipeline.fetch_model --version 4      # a specific version (a challenger that passed the gate)
python -m pipeline.fetch_model                  # the current champion
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from pipeline import registry


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version", default=None)
    ap.add_argument("--out", default="model")
    args = ap.parse_args()
    version = args.version or registry.alias_version("champion")
    if not version:
        print("No champion model yet. Run the pipeline with REASON=retrain (or initial) first.")
        return 2
    registry.download(version, args.out)
    Path("model_version.txt").write_text(version)
    print(f"model version {version} -> {args.out}/")
    return 0


if __name__ == "__main__":
    sys.exit(main())
