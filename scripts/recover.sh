#!/usr/bin/env bash
# Bring DriftGuard back after the laptop or WSL restarts. Safe to run any time.
#   1. start the k3d cluster if it is stopped
#   2. restart agent nodes that stay "unreachable" (their kubelet does not reconnect on its own)
#   3. wait until every pod is running and ready
#   4. run site.yml (unseals Vault, which starts sealed after a restart, and checks the platform)
#   5. start the GitHub webhook relay if it is not running
set -euo pipefail
cd "$(dirname "$0")/.."
CLUSTER=driftguard

step() { printf '\n== %s\n' "$*"; }

step "Cluster"
if ! kubectl get nodes >/dev/null 2>&1; then
  k3d cluster start "$CLUSTER"
fi

unreachable_agents() {
  kubectl get nodes -o jsonpath='{range .items[*]}{.metadata.name} {.spec.taints[*].key}{"\n"}{end}' \
    | awk '/unreachable|not-ready/ {print $1}' | grep agent || true
}
# Give the nodes a minute to check in by themselves before restarting anything.
for _ in $(seq 1 12); do
  [ -z "$(unreachable_agents)" ] && break
  sleep 5
done
stuck=$(unreachable_agents)
if [ -n "$stuck" ]; then
  echo "restarting stuck nodes: $stuck"
  # shellcheck disable=SC2086
  docker restart $stuck >/dev/null
  for _ in $(seq 1 40); do
    [ -z "$(unreachable_agents)" ] && break
    sleep 3
  done
fi
kubectl get nodes

step "Pods"
for _ in $(seq 1 90); do
  # Pods of finished Jobs (phase Succeeded, shown as Completed) never become Running; skip them.
  waiting=$(kubectl get pods -A --no-headers --field-selector=status.phase!=Succeeded | awk '{split($3,a,"/"); if ($4!="Running" || a[1]!=a[2]) print $1"/"$2}')
  [ -z "$waiting" ] && break
  sleep 5
done
if [ -n "$waiting" ]; then
  echo "still not ready:"; echo "$waiting"; exit 1
fi
echo "all pods ready"

step "Platform (unseal Vault, check everything)"
make site

step "Webhook relay"
if pgrep -f '[s]mee --url' >/dev/null; then
  echo "already running"
else
  nohup scripts/smee.sh >"$HOME/.driftguard/smee.log" 2>&1 &
  sleep 5
  tail -1 "$HOME/.driftguard/smee.log"
fi

step "App"
curl -s http://localhost:8081/health; echo
