#!/usr/bin/env bash
# HPA demo: send heavy traffic for a few minutes and print CPU and replica count every 10 s,
# then keep watching while it scales back down.  Usage: scripts/hpa_test.sh [rows] [watch_seconds]
set -euo pipefail
cd "$(dirname "$0")/.."
ROWS="${1:-600000}"
WATCH="${2:-420}"
export DG_API_KEY="${DG_API_KEY:-$(cat ~/.driftguard/api-key)}"
uv run python -m replayer.replay --scenario none --rows "$ROWS" --batch 20 --concurrency 24 \
  --label-delay 5000 > /tmp/hpa-load.log 2>&1 &
LOAD=$!
echo "time      cpu%  desired  current"
end=$(( $(date +%s) + WATCH ))
while [ "$(date +%s)" -lt "$end" ]; do
  kubectl -n app get hpa driftguard-api -o jsonpath='{.status.currentMetrics[0].resource.current.averageUtilization} {.status.desiredReplicas} {.status.currentReplicas}' \
    | awk -v t="$(date +%T)" '{printf "%s  %4s  %7s  %7s\n", t, $1, $2, $3}'
  sleep 10
done
wait "$LOAD" || true
tail -1 /tmp/hpa-load.log
