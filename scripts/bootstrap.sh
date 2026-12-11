#!/usr/bin/env bash
# Create the k3d cluster (if missing) and install the whole platform with Ansible.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! k3d cluster list 2>/dev/null | grep -q '^driftguard '; then
  k3d cluster create driftguard --image rancher/k3s:v1.36.7-k3s1 --api-port 6550 --agents 2 \
    -p "8081:80@loadbalancer" -p "5601:30601@server:0" -p "5000:30500@server:0" \
    -p "8200:30820@server:0" -p "9200:30920@server:0" --wait
fi
make setup
cd ansible && uv run ansible-playbook site.yml "$@"
