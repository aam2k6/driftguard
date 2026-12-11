"""Replay months 6-7 of BAF as production traffic, then send the true labels later.

Scenarios
  none      the data as it is
  harmless  a large shift in a feature the model barely uses (session length doubles for everyone):
            input drift, but fraud is still caught. The monitor should NOT retrain.
  harmful   a fraud ring changes tactics: fraud applications now copy the housing, device and
            address profile of genuine customers (the model's strongest signals) and come in by
            phone (TELEAPP) from x11 devices. Only ~1.4% of traffic is fraud, so input drift is small,
            but recall collapses. The monitor SHOULD retrain.

Labels arrive in batches after `--label-delay` predictions, like chargebacks arriving days later.

    python -m replayer.replay --url http://localhost:8081 --scenario harmful --rows 40000
"""

from __future__ import annotations

import argparse
import asyncio
import os
import time
import uuid

import httpx
import numpy as np
import pandas as pd

from pipeline import config, data
from pipeline.features import FEATURES, LABEL

# Columns the harmful scenario copies from genuine applications (the model's top signals).
MIMIC = [
    "housing_status",
    "device_os",
    "current_address_months_count",
    "has_other_cards",
    "phone_home_valid",
    "keep_alive_session",
    "name_email_similarity",
]


def apply_scenario(df: pd.DataFrame, scenario: str, seed: int = 11) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    df = df.copy()
    if scenario == "harmless":
        df["session_length_in_minutes"] = df["session_length_in_minutes"] * 2.0 + 5.0
    elif scenario == "harmful":
        fraud = df[LABEL] == 1
        legit = df.loc[~fraud]
        donors = legit.sample(int(fraud.sum()), replace=True, random_state=seed)
        for col in MIMIC:
            df.loc[fraud, col] = donors[col].to_numpy()
        # The new signature: the ring applies by phone from x11 machines.
        new_channel = fraud & (rng.random(len(df)) < 0.7)
        df.loc[new_channel, "source"] = "TELEAPP"
        df.loc[new_channel, "device_os"] = "x11"
    return df


async def send(args: argparse.Namespace) -> None:
    base = data.load_base()
    live = data.months(base, config.LIVE_MONTHS)
    live = live.sample(frac=1.0, random_state=args.seed).head(args.rows).reset_index(drop=True)
    live = apply_scenario(live, args.scenario, args.seed)
    run = f"{args.scenario}-{time.strftime('%H%M%S')}"
    headers = {"x-api-key": args.api_key}
    tags = {"scenario": args.scenario, "run": run}
    pending: list[dict] = []
    sent = 0
    sem = asyncio.Semaphore(args.concurrency)
    started = time.time()

    async with httpx.AsyncClient(base_url=args.url, timeout=30) as client:

        async def post_batch(chunk: pd.DataFrame) -> None:
            ids = [uuid.uuid4().hex for _ in range(len(chunk))]
            rows = chunk[FEATURES].astype(object).where(chunk[FEATURES].notna(), None).to_dict("records")
            async with sem:
                r = await client.post(
                    "/predict", json={"rows": rows, "ids": ids, "tags": tags}, headers=headers
                )
            r.raise_for_status()
            pending.extend({"id": i, "label": int(y)} for i, y in zip(ids, chunk[LABEL], strict=True))

        async def flush_labels(final: bool = False) -> None:
            while len(pending) >= args.label_delay or (final and pending):
                batch = pending[: min(len(pending), 2000)]
                del pending[: len(batch)]
                r = await client.post("/feedback", json={"items": batch, "tags": tags}, headers=headers)
                r.raise_for_status()

        step = args.batch * args.concurrency
        for start in range(0, len(live), step):
            window = live.iloc[start : start + step]
            await asyncio.gather(
                *(post_batch(window.iloc[i : i + args.batch]) for i in range(0, len(window), args.batch))
            )
            sent += len(window)
            # Labels lag predictions: keep `label_delay` predictions waiting for their outcome.
            if len(pending) > 2 * args.label_delay:
                excess = pending[: len(pending) - args.label_delay]
                del pending[: len(excess)]
                for i in range(0, len(excess), 2000):
                    r = await client.post(
                        "/feedback", json={"items": excess[i : i + 2000], "tags": tags}, headers=headers
                    )
                    r.raise_for_status()
            if args.rate:
                await asyncio.sleep(max(0.0, sent / args.rate - (time.time() - started)))
            if sent % 5000 < step:
                print(f"{run}: {sent}/{len(live)} scored, {len(pending)} waiting for labels", flush=True)
        if not args.hold_labels:
            await flush_labels(final=True)
    fraud = int(live[LABEL].sum())
    print(f"{run}: done, {sent} rows ({fraud} fraud) in {time.time() - started:.0f}s")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8081")
    ap.add_argument("--scenario", default="none", choices=["none", "harmless", "harmful"])
    ap.add_argument("--rows", type=int, default=30000)
    ap.add_argument("--batch", type=int, default=50, help="rows per /predict call")
    ap.add_argument("--concurrency", type=int, default=8)
    ap.add_argument("--rate", type=float, default=0, help="max rows per second (0 = as fast as possible)")
    ap.add_argument(
        "--label-delay", type=int, default=3000, help="labels trail predictions by this many rows"
    )
    ap.add_argument("--hold-labels", action="store_true", help="do not send the last labels at the end")
    ap.add_argument("--seed", type=int, default=5)
    ap.add_argument("--api-key", default=os.getenv("DG_API_KEY", ""))
    asyncio.run(send(ap.parse_args()))


if __name__ == "__main__":
    main()
