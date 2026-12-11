#!/usr/bin/env bash
# One-time host setup for DriftGuard. Run with: sudo bash scripts/host-setup.sh
# Safe to re-run. It needs root because it touches /usr/local/bin, /etc/sysctl.d, /opt and the jenkins home.
set -euo pipefail

OWNER="${SUDO_USER:-ashok_ubun}"
OWNER_HOME="$(getent passwd "$OWNER" | cut -d: -f6)"
CLUSTER="driftguard"

echo "1. Raise inotify limits (k3d, Filebeat and Elasticsearch need more than 128 instances)"
cat > /etc/sysctl.d/99-driftguard.conf <<SYSCTL
fs.inotify.max_user_instances=1024
fs.inotify.max_user_watches=524288
vm.max_map_count=1048576
SYSCTL
sysctl --system >/dev/null

echo "2. Install kubectl and k3d to /usr/local/bin (the old kubectl symlink pointed at a missing Docker Desktop path)"
rm -f /usr/local/bin/kubectl
install -m 0755 "$OWNER_HOME/.local/bin/kubectl" /usr/local/bin/kubectl
install -m 0755 "$OWNER_HOME/.local/bin/k3d" /usr/local/bin/k3d

echo "3. Install uv to /usr/local/bin (Jenkins uses it to build the Python environment)"
if ! command -v uv >/dev/null; then
  curl -LsSf https://astral.sh/uv/install.sh | env UV_INSTALL_DIR=/usr/local/bin UV_NO_MODIFY_PATH=1 sh
fi

echo "4. Shared data folder /opt/driftguard (dataset is public; readable by jenkins)"
install -d -o "$OWNER" -g "$OWNER" -m 0755 /opt/driftguard /opt/driftguard/data
if [ -f "$OWNER_HOME/driftguard-data/raw/Base.csv" ] && [ ! -f /opt/driftguard/data/Base.csv ]; then
  install -o "$OWNER" -g "$OWNER" -m 0644 "$OWNER_HOME/driftguard-data/raw/Base.csv" /opt/driftguard/data/Base.csv
fi

echo "5. Give the jenkins user a kubeconfig for the k3d cluster (if the cluster exists)"
if sudo -u "$OWNER" k3d cluster list 2>/dev/null | grep -q "^$CLUSTER "; then
  install -d -o jenkins -g jenkins -m 0700 /var/lib/jenkins/.kube
  sudo -u "$OWNER" k3d kubeconfig get "$CLUSTER" > /var/lib/jenkins/.kube/config
  chown jenkins:jenkins /var/lib/jenkins/.kube/config
  chmod 0600 /var/lib/jenkins/.kube/config
  sudo -u jenkins kubectl get nodes
else
  echo "   cluster '$CLUSTER' not found yet; re-run this script after creating it"
fi

echo "Done."
