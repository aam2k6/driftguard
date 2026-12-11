"""Post-deploy smoke check through the real ingress. Exit 1 makes Jenkins roll back.

Checks: every answer comes from the new release, no failed requests, valid scores, p95 latency.
"""

from __future__ import annotations

import argparse
import os
import sys
import time

import httpx

from tests.integration.test_container import ROW


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8081")
    ap.add_argument("--release", required=True)
    ap.add_argument("--requests", type=int, default=60)
    ap.add_argument("--max-p95-ms", type=float, default=800)
    args = ap.parse_args()
    headers = {"x-api-key": os.environ.get("DG_API_KEY", "")}

    failures, latencies, releases = 0, [], set()
    with httpx.Client(base_url=args.url, timeout=5) as c:
        for i in range(args.requests):
            t0 = time.perf_counter()
            try:
                if i % 3 == 0:
                    r = c.get("/health")
                    if r.status_code == 200:
                        releases.add(r.json()["release"])
                else:
                    r = c.post("/predict", json={"rows": [ROW]}, headers=headers)
                    if r.status_code == 200:
                        score = r.json()["results"][0]["score"]
                        releases.add(r.json()["release"])
                        if not 0.0 <= score <= 1.0:
                            failures += 1
                if r.status_code != 200:
                    failures += 1
            except httpx.HTTPError:
                failures += 1
            latencies.append((time.perf_counter() - t0) * 1000)
    latencies.sort()
    p95 = latencies[int(len(latencies) * 0.95) - 1]
    print(
        f"smoke: {args.requests} requests, {failures} failed, p95 {p95:.0f} ms, "
        f"releases seen {sorted(releases)}"
    )
    ok = failures == 0 and p95 <= args.max_p95_ms and releases == {args.release}
    if not ok:
        print("smoke check FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
