"""Zero-downtime probe: send steady traffic while a release rolls out, and count failures.

    uv run python scripts/probe.py --seconds 120        # start this, then push a change / run deploy

Prints every release change it sees and a summary: total requests, failures, p95 latency.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time

import httpx

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.integration.test_container import ROW  # noqa: E402


async def worker(client, stop, stats, headers):
    while time.time() < stop:
        t0 = time.perf_counter()
        try:
            r = await client.post("/predict", json={"rows": [ROW]}, headers=headers)
            ok = r.status_code == 200
            if ok:
                rel = r.json()["release"]
                if rel not in stats["releases"]:
                    print(f"{time.strftime('%H:%M:%S')} first answer from release {rel}", flush=True)
                    stats["releases"].append(rel)
                stats["last"] = rel
        except httpx.HTTPError:
            ok = False
        stats["n"] += 1
        stats["fail"] += 0 if ok else 1
        stats["lat"].append((time.perf_counter() - t0) * 1000)
        await asyncio.sleep(0.02)


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8081")
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--workers", type=int, default=4)
    args = ap.parse_args()
    headers = {"x-api-key": os.getenv("DG_API_KEY", "")}
    stats = {"n": 0, "fail": 0, "lat": [], "releases": [], "last": None}
    stop = time.time() + args.seconds
    async with httpx.AsyncClient(base_url=args.url, timeout=5) as client:
        await asyncio.gather(*(worker(client, stop, stats, headers) for _ in range(args.workers)))
    lat = sorted(stats["lat"])
    p95 = lat[int(len(lat) * 0.95) - 1] if lat else 0
    print(
        f"requests={stats['n']} failed={stats['fail']} p95={p95:.0f}ms "
        f"releases seen={stats['releases']} serving at end={stats['last']}"
    )


if __name__ == "__main__":
    asyncio.run(main())
