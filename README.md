# DevOps Task Board

A small Python task board, and everything needed to deliver and run it: CI checks, GitOps
deployment, a shared database, monitoring, logs, alerts and incident reports. It all runs
on one server with 2 vCPU and 8 GB RAM. The task is in [`docs/ASSESSMENT.md`](docs/ASSESSMENT.md).

**Final report with screenshots:** [`docs/final-report.md`](docs/final-report.md)

**What is proven and what is missing:** [`docs/acceptance.md`](docs/acceptance.md)

## Architecture

```mermaid
flowchart TB
  dev([Developer]) -->|pull request| ci["pr.yml: lint, tests,<br>security scans"]
  ci -->|merge| main[main branch]

  subgraph github [GitHub]
    ci
    main --> release["release.yml:<br>build, scan, publish"]
    release -->|image, tag = commit SHA| ghcr[(GHCR)]
    release -->|commit new tag| gitops[gitops branch]
  end

  subgraph server [One server with K3s]
    argocd[Argo CD]
    subgraph app [namespace task-board]
      ingress[Traefik Ingress] --> svc[Service] --> pods["3 to 5 app Pods"]
      pods --> pg[("PostgreSQL<br>+ 1 Gi volume")]
    end
    subgraph mon [namespace monitoring]
      prom[Prometheus] --> grafana[Grafana]
      alloy[Alloy] --> loki[Loki] --> grafana
      grafana -->|alerts| hook[Webhook receiver]
    end
    argocd -->|deploys| app
    pods -.->|metrics| prom
    pods -.->|JSON logs| alloy
  end

  gitops -->|watched by| argocd
  ghcr -.->|image pull| pods
  user([User]) --> ingress
```

| Decision | Why |
|---|---|
| Tasks live in PostgreSQL | In memory, a restart lost them and each replica had its own list. See [`docs/state-problem.md`](docs/state-problem.md) |
| Manifests are on the `gitops` branch | The release can update them without pushing to `main` |
| Images are tagged with the commit SHA | Every release can be traced and rolled back. `latest` is never used |
| Web pages listen on `127.0.0.1` only | Nothing is open to the internet. Use SSH port forwarding |

## Set up from zero

**You need:** Ubuntu 24.04 on x86-64, 2 vCPU, 8 GB RAM, 20 GB free disk, `sudo`, `git`, `curl`
and `openssl`. Docker is needed only for local tests.

```bash
git clone https://github.com/SaathvikKSQ/devops-task-board.git
cd devops-task-board

scripts/cluster/1-install-k3s.sh
source ~/.bashrc
scripts/cluster/2-install-helm.sh
scripts/cluster/5-install-monitoring.sh   # before Argo CD, see below
scripts/cluster/3-install-argocd.sh
scripts/cluster/4-create-db-secret.sh
```

**The order matters.** The app's manifests use a type called `ServiceMonitor`, which step 5
installs. Without it, Argo CD deploys nothing.

Every script can be run again safely. Passwords are generated on the server and stored only
in the cluster.

### Open the pages

Forward these ports with VS Code (**Ports** panel), or with
`ssh -L 30080:localhost:30080 -L 30443:localhost:30443 -L 30300:localhost:30300 USER@SERVER`.

| Page | Address | User `admin`, password from |
|---|---|---|
| App | http://localhost:30080 | no login |
| Argo CD | https://localhost:30443 (self-signed certificate) | `kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' \| base64 -d; echo` |
| Grafana | http://localhost:30300 | `kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' \| base64 -d; echo` |

### Use your own fork

1. Copy the `gitops` branch too. GitHub copies only `main` unless you untick that option.
2. On `main`, change the repository address in `argocd/application.yaml` (two places).
3. On `gitops`, change `newName` in `task-board/kustomization.yaml` to your image, in lower case.
4. Enable Actions. After the first release, make the GHCR package public.
5. Protect `main`: **Settings → Rules → Rulesets → New branch ruleset**, target `main`. Turn on
   "Require a pull request before merging" and "Require status checks to pass", and add the six
   checks from `pr.yml`.

## Check that it works

```bash
kubectl -n argocd get application task-board      # Synced, Healthy
kubectl -n task-board get pods                    # 3 app Pods and postgres-0, all ready
curl http://localhost:30080/readyz                # the app can reach its database
curl http://localhost:30080/api/tasks             # the task list
```

**Tasks survive a restart.** Add a task, restart every app Pod, and list the tasks again:

```bash
curl -X POST -H 'Content-Type: application/json' -d '{"title":"Keep me"}' http://localhost:30080/api/tasks
kubectl -n task-board rollout restart deployment/task-board
kubectl -n task-board rollout status deployment/task-board
curl http://localhost:30080/api/tasks
```

**Metrics, logs and alerts.** In Grafana, open the dashboards *Task Board: Infrastructure* and
*Task Board: Application*. For logs, use **Explore → Loki** with
`{namespace="task-board", app="task-board"}`. Alerts that fired are printed by:

```bash
kubectl -n monitoring logs deploy/alert-receiver
```

## Change the app

1. Create a branch, commit, push, and open a pull request. Six checks run.
2. Merge it. Within about 3 minutes the new version is running
   ([example](docs/evidence/phase-6/06-visible-ui-release.txt)).
3. To roll back, run `git revert` on the "Deploy image" commit in the `gitops` branch and push.

Run the same checks locally (Python 3.14 in a virtual environment, and Docker):

```bash
pip install --require-hashes -r requirements.txt -r requirements-dev.txt
export $(scripts/start-test-db.sh)
ruff check . && pytest && bandit -r devops-task-board
docker build -t devops-task-board:dev . && scripts/scan-image.sh devops-task-board:dev
scripts/test-container.sh devops-task-board:dev
```

## Troubleshooting

Start with `kubectl -n argocd get application task-board` and `kubectl -n task-board get pods`.

| Problem | Likely cause | What to do |
|---|---|---|
| Argo CD says `ServiceMonitor` was not found, and there are no Pods | Monitoring is not installed | Run `5-install-monitoring.sh`, then `3-install-argocd.sh`. If it stays `OutOfSync`, press **Sync** in Argo CD |
| `postgres-0` shows `CreateContainerConfigError` | The database Secret is missing | Run `4-create-db-secret.sh` |
| App Pods stay in `Init` | They are waiting for PostgreSQL | `kubectl -n task-board describe pod postgres-0` |
| App Pods run but are not ready | The database is down, or a network rule blocks it | See [incident 1](docs/incidents/incident-1-database-down.md) and [incident 4](docs/incidents/incident-4-network-policy.md) |
| `CrashLoopBackOff` | The app stops at startup | `kubectl -n task-board logs POD --previous`. See [incident 2](docs/incidents/incident-2-crashloopbackoff.md) |
| A new version never becomes ready | Bad release. The old Pods keep serving | Revert the commit on `gitops`. See [incident 3](docs/incidents/incident-3-readiness-probe.md) |
| `ImagePullBackOff` | The image tag does not exist, or the GHCR package is private | Compare `newTag` on `gitops` with the tags in GHCR |
| A change made with `kubectl` disappears | Argo CD restores what Git says | Change the `gitops` branch |
| A page does not open on your computer | The port is not forwarded | Forward it again. Grafana restarts can also break a forward |
| `kubectl` says permission denied | `KUBECONFIG` is not set | `source ~/.bashrc` |

To remove everything, **including all tasks**: `/usr/local/bin/k3s-uninstall.sh`

## Known limits

- One server: if it is lost, the app and its data are lost. There are no database backups.
- Grafana runs on the same server, so it cannot report that the whole server is down.

## More

| Topic | File |
|---|---|
| Kubernetes, Argo CD and the database | [`docs/kubernetes.md`](docs/kubernetes.md) |
| Dashboards, metrics, logs and alerts | [`docs/monitoring.md`](docs/monitoring.md) |
| Load tests, autoscaling and SLOs | [`docs/performance.md`](docs/performance.md) |
| Incident reports | [`docs/incidents/`](docs/incidents/) |
| Recorded output and screenshots | [`docs/evidence/`](docs/evidence/) |
