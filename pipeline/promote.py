"""Move the champion alias to the version that is now live and healthy."""

from __future__ import annotations

import argparse
from pathlib import Path

from pipeline import config, decisions, registry


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--version-file", default="model_version.txt")
    ap.add_argument("--release", default="")
    args = ap.parse_args()
    version = Path(args.version_file).read_text().strip()
    previous = registry.alias_version("champion")
    if previous == version:
        print(f"version {version} is already the champion")
        return
    c = registry.client()
    c.set_registered_model_alias(config.MODEL_NAME, "champion", version)
    if previous:
        c.set_registered_model_alias(config.MODEL_NAME, "previous", previous)
    decisions.record(
        "promotion",
        "promoted",
        f"Model version {version} passed the gate and is serving healthily in release {args.release}; "
        f"it is now the champion (previous: {previous or 'none'}).",
        model_version=version,
        previous=previous,
        release=args.release,
    )


if __name__ == "__main__":
    main()
