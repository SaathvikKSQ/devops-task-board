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

- `devops-task-board/`: the app (`app.py`) and its frontend
- `test/test_app.py`: unit tests. `test/api/`: tests against a running container
- `scripts/scan-image.sh`: Trivy scan, used by CI and locally
- `.github/workflows/`: `pr.yml` (checks) and `release.yml` (publish to GHCR, then
  commit the new image tag to the `gitops` branch)
- `scripts/cluster/`: install K3s, Helm and Argo CD. Guide: `docs/kubernetes.md`
- `argocd/`: Argo CD Helm values and the Application
- `gitops` branch: Kubernetes manifests in `task-board/`. Argo CD deploys this branch.
  Change the cluster through Git, not `kubectl edit`.

## Commands

```bash
pip install --require-hashes -r requirements-dev.txt   # Python 3.14, in a venv
ruff check . && pytest && bandit -r devops-task-board
docker build -t devops-task-board:dev . && scripts/scan-image.sh devops-task-board:dev
docker run -d --name task-board -p 8080:8080 devops-task-board:dev
BASE_URL=http://localhost:8080 pytest test/api
```

After editing `requirements-dev.in`, regenerate the lock file:
`uv pip compile --universal --python-version 3.14 --generate-hashes requirements-dev.in -o requirements-dev.txt`
