# DriftGuard

Fraud model release and monitoring platform. A LightGBM model scores bank account applications
(BAF dataset, Feedzai, NeurIPS 2022). Code changes and model changes take the same route to production:
GitHub webhook → Jenkins → tests → quality gate → Docker Hub → Ansible → Kubernetes, with logs in ELK
and secrets in Vault. A drift monitor reads production predictions and late labels back from
Elasticsearch, tells harmful drift from harmless drift, and starts a retrain that ships only if the
new model is provably better on recent data.

## Components

| Part | Tool | Where |
|---|---|---|
| Source and trigger | GitHub webhook (smee.io relay to local Jenkins) | `scripts/smee.sh` |
| CI/CD | Jenkins declarative pipeline | `jenkins/Jenkinsfile` |
| Model training and registry | LightGBM, MLflow (aliases `champion`, `challenger`) | `pipeline/train.py`, `pipeline/registry.py` |
| Quality gate | TPR at 5% FPR, paired bootstrap, old-data regression guard | `pipeline/gate.py` |
| Image | Docker (model baked in, non-root), Docker Compose for integration tests | `Dockerfile`, `compose.yaml` |
| Secrets | HashiCorp Vault, AppRole for Jenkins and Ansible | `ansible/roles/vault` |
| Deployment | Ansible roles → k3d Kubernetes, rolling update, HPA | `ansible/` |
| Logs | Filebeat → Logstash → Elasticsearch → Kibana | `ansible/roles/logging` |
| Drift monitor | PSI + recall on late labels, decision table, cooldown | `pipeline/monitor.py`, `jenkins/Jenkinsfile.monitor` |

## Run it

```bash
sudo bash scripts/host-setup.sh            # once: kubectl, uv, inotify, data folder, Jenkins kubeconfig
scripts/bootstrap.sh                       # k3d cluster + full platform (site.yml)
make setup lint test                       # local checks
```

Service URLs: app http://localhost:8081, Kibana http://localhost:5601, MLflow http://localhost:5000,
Vault http://localhost:8200, Elasticsearch http://localhost:9200.

Secrets never enter the repository. They live in `~/.driftguard/` (Vault root token, AppRole ids,
Docker Hub token) and in Vault.

## Data

BAF Base.csv (1M applications, months 0–7, about 1.1% fraud), CC BY-NC-SA 4.0.
Train on months 0–4, threshold and regression guard on month 5, months 6–7 replayed as live traffic.
