# DriftGuard

DriftGuard runs a fraud detection model and automates everything around it: testing, building,
releasing, logging and monitoring. The model is LightGBM, trained on the Bank Account Fraud (BAF)
dataset. When the model starts missing fraud, DriftGuard retrains it and releases the new model only
if it is better.

Course project for CSE 816 Software Production Engineering .

## What happens on a git push

1. GitHub sends a webhook. A smee.io relay forwards it to Jenkins on the local machine.
2. Jenkins scans the git history for leaked secrets (gitleaks), then runs lint (ruff) and unit tests (pytest).
3. Jenkins builds a Docker image with the current approved model inside, scans it for known
   vulnerabilities (Trivy) and tests it with Docker Compose.
4. Jenkins reads the Docker Hub token from Vault and pushes the image to Docker Hub.
5. Ansible deploys the new image to Kubernetes with a rolling update, so the site never goes down.
6. A smoke test checks the new version. If it fails, or the rollout itself fails, Jenkins rolls back
   to the previous version.

Refresh http://localhost:8081 and the change is visible.

## What happens when the model gets worse

- The API logs every prediction to Elasticsearch. The real fraud labels arrive later.
- Every 5 minutes the `driftguard-monitor` Jenkins job checks two things: did the input data change,
  and does the model still catch fraud.
- Inputs changed but fraud is still caught: no action. Retraining here would be wasted work.
- Fraud is being missed in two checks in a row: the monitor starts the main pipeline with `REASON=retrain`.
- The new model goes live only if it catches more of the recent fraud than the current model (checked
  with a bootstrap test) and is not more than 4 points worse on older data.

## Tools

| Need | Tool | Where |
|---|---|---|
| Version control and trigger | Git, GitHub webhook, smee.io relay | `scripts/smee.sh` |
| CI/CD | Jenkins pipelines | `jenkins/Jenkinsfile`, `jenkins/Jenkinsfile.monitor` |
| Containers | Docker, Docker Compose | `Dockerfile`, `compose.yaml` |
| Configuration | Ansible roles: common, cluster, vault, logging, mlops, app | `ansible/` |
| Orchestration and scaling | Kubernetes (k3d), rolling update, HPA (2 to 6 pods) | `k8s/` (rendered from the Ansible templates) |
| Logs | Filebeat, Logstash, Elasticsearch, Kibana | `ansible/roles/logging` |
| Secrets | HashiCorp Vault (persistent storage) with AppRole login | `ansible/roles/vault` |
| Security scans | gitleaks (secrets in git), Trivy (image vulnerabilities) | `jenkins/Jenkinsfile`, `Makefile` |
| Model registry | MLflow (`champion`, `challenger`, `previous`) | `pipeline/registry.py` |
| Model code | Training, quality gate, drift monitor | `pipeline/` |
| Test traffic | Replays later months of the dataset as live requests | `replayer/replay.py` |

## Results

| Test | Result |
|---|---|
| Push to live | A text change was visible on the site about 70 seconds after the push |
| Zero downtime | 8,856 requests during a rollout, 0 failed |
| Auto rollback | A failed smoke test rolled the release back on its own |
| Autoscaling | Under load the HPA went from 2 to 6 pods, and back to 2 after the load stopped (`docs/evidence/hpa-load-test.txt`) |
| Harmful drift | Fraud caught fell from 57% to 17%. The system retrained by itself; the new model caught 88% of recent fraud |
| Harmless drift | Session length changed a lot, but fraud caught stayed at 55%. No retrain, as expected |
| Security scans | No secrets in the git history; 0 HIGH or CRITICAL vulnerabilities in the image |

## Run it

```bash
sudo bash scripts/host-setup.sh     # once: kubectl, uv, data folder, Jenkins kubeconfig
scripts/bootstrap.sh                # creates the k3d cluster and installs the platform with Ansible
make setup lint test                # local checks
```

The dataset goes in `/opt/driftguard/data/Base.csv`. In Jenkins, create two pipeline jobs from this
repository: `driftguard` (script `jenkins/Jenkinsfile`, GitHub hook trigger on) and
`driftguard-monitor` (script `jenkins/Jenkinsfile.monitor`).

| Service | URL |
|---|---|
| App | http://localhost:8081 |
| Kibana | http://localhost:5601 |
| MLflow | http://localhost:5000 |
| Vault | http://localhost:8200 |

After a restart of the machine, run `make recover`. It restarts stuck cluster nodes, waits for all
pods, unseals Vault (it starts sealed after a restart) and starts the webhook relay.

Secrets are never stored in this repository. They are kept in `~/.driftguard/` and in Vault.

## Demo traffic

```bash
export DG_API_KEY=$(cat ~/.driftguard/api-key)
uv run python -m replayer.replay --scenario none --rows 30000       # normal traffic
uv run python -m replayer.replay --scenario harmless --rows 30000   # inputs change, model still fine
uv run python -m replayer.replay --scenario harmful --rows 30000    # fraud changes, model misses it
```

## Data

BAF Base.csv: 1 million bank account applications over 8 months (0 to 7), about 1.1% fraud,
CC BY-NC-SA 4.0. Months 0 to 4 are used for training, month 5 for the threshold and checks, and
months 6 and 7 are replayed as live traffic.
