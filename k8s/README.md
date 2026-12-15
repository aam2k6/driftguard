# Kubernetes manifests

Plain YAML for everything DriftGuard runs on Kubernetes. These files are generated from the Ansible
role templates (`make manifests`), so they always match what Ansible applies. Edit the templates under
`ansible/roles/*/templates/`, not these files. `make lint` fails if they are out of date.

| File | Namespace | What it runs |
|---|---|---|
| `app.yaml` | app | DriftGuard API: Deployment (rolling update, readiness probe), Service, Ingress, HPA (2 to 6 pods) |
| `vault.yaml` | platform | Vault server with file storage on a persistent volume |
| `mlflow.yaml` | platform | MLflow tracking server and model registry |
| `elasticsearch.yaml` | platform | Elasticsearch (single node) |
| `logstash.yaml` | platform | Logstash pipeline: parses the API's JSON logs |
| `kibana.yaml` | platform | Kibana |
| `filebeat.yaml` | platform | Filebeat DaemonSet: ships container logs from every node |

`RELEASE_TAG` in `app.yaml` is replaced by Jenkins with the image tag of each release
(`<commit>-<build number>`). The API key Secret is created by Ansible from Vault and is not in this folder.
