# Project rules

DevOps Task Board: a small Python web app we deliver, deploy and monitor for the
assessment in `docs/ASSESSMENT.md`. Goal: the "Minimum acceptance criteria" in 3 days.

## Rules

- **No GitHub CLI.** Push branches with plain `git`, then give the user the PR title and
  description. The user opens and merges PRs and pastes CI errors back. Never push to `main`.
- **Never commit secrets.** Never use `latest` tags. Never weaken or skip a check to make
  it pass: fix the cause. A suppression needs a written reason next to it.
- **One EC2 server (2 vCPU, 8 GB RAM) running K3s.** Keep everything light: small images,
  low resource requests, few components.
- **Test by running things.** Save command output in `docs/evidence/`.
- **Explain results in simple language.**

## Layout

- `devops-task-board/`: `app.py` (HTTP), `database.py` (PostgreSQL), `observability.py`
  (metrics, JSON logs), `schema.sql`, frontend
- `test/test_app.py`: unit tests, need PostgreSQL. `test/api/`: tests against a running
  container, started by `scripts/test-container.sh`
- `test/load/`: k6 load test, run on the server with `python test/load/run.py NAME`. Results: `docs/performance.md`
- `scripts/scan-image.sh`: Trivy scan, used by CI and locally
- `.github/workflows/`: `pr.yml` (checks) and `release.yml` (publish to GHCR, then
  commit the new image tag to the `gitops` branch)
- `scripts/cluster/`: install K3s, Helm and Argo CD, create the database Secret. Guide: `docs/kubernetes.md`
- `argocd/`: Argo CD Helm values and the Application
- `monitoring/`: Helm values, dashboards and alerts. Apply with
  `scripts/cluster/5-install-monitoring.sh`. Guide: `docs/monitoring.md`
- `gitops` branch: Kubernetes manifests in `task-board/`. Argo CD deploys this branch.
  Change the cluster through Git, not `kubectl edit`.

## Commands

```bash
# Python 3.14, in a venv
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
export $(scripts/start-test-db.sh)   # throwaway PostgreSQL with a random password
ruff check . && pytest && bandit -r devops-task-board
docker build -t devops-task-board:dev . && scripts/scan-image.sh devops-task-board:dev
scripts/test-container.sh devops-task-board:dev   # API, restart and outage tests
```

After editing a `requirements*.in` file, regenerate the lock files:

```bash
opts="--universal --python-version 3.14 --generate-hashes"
uv pip compile $opts requirements.in -o requirements.txt
uv pip compile $opts -c requirements.txt requirements-dev.in -o requirements-dev.txt
```
