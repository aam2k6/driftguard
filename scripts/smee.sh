#!/usr/bin/env bash
# Relay GitHub webhooks to the local Jenkins (Jenkins is not reachable from the internet).
# The channel URL is kept in ~/.driftguard/smee-url, outside the repository.
set -euo pipefail
URL_FILE="$HOME/.driftguard/smee-url"
mkdir -p "$HOME/.driftguard"
if [ ! -s "$URL_FILE" ]; then
  curl -Ls -o /dev/null -w '%{url_effective}' https://smee.io/new > "$URL_FILE"
fi
echo "smee channel: $(cat "$URL_FILE")"
exec npx --yes smee-client@5.0.0 --url "$(cat "$URL_FILE")" --target "http://localhost:8080/github-webhook/?relay=smee"  # query keeps the trailing slash (smee strips it otherwise)
