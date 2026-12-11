"""Log in to Vault with the Jenkins AppRole and print one secret field to stdout.

    python -m pipeline.vault_login driftguard/dockerhub token | docker login -u ... --password-stdin

VAULT_ROLE_ID and VAULT_SECRET_ID come from Jenkins credentials. The token Vault returns lives
for 20 minutes and can only read the two DriftGuard secrets.
"""

from __future__ import annotations

import os
import sys

import httpx

VAULT_ADDR = os.getenv("VAULT_ADDR", "http://localhost:8200")


def main() -> int:
    path, field = sys.argv[1], sys.argv[2]
    login = httpx.post(
        f"{VAULT_ADDR}/v1/auth/approle/login",
        json={"role_id": os.environ["VAULT_ROLE_ID"], "secret_id": os.environ["VAULT_SECRET_ID"]},
        timeout=10,
    )
    login.raise_for_status()
    token = login.json()["auth"]["client_token"]
    r = httpx.get(f"{VAULT_ADDR}/v1/secret/data/{path}", headers={"X-Vault-Token": token}, timeout=10)
    r.raise_for_status()
    sys.stdout.write(r.json()["data"]["data"][field])
    return 0


if __name__ == "__main__":
    sys.exit(main())
