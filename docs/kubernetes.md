# Kubernetes and Argo CD setup

One EC2 server runs K3s (Kubernetes), Argo CD, the app and its PostgreSQL database.

```text
merge to main -> release.yml builds, scans and pushes the image to GHCR
              -> release.yml commits the new tag to the gitops branch
              -> Argo CD sees the commit (within about a minute) and deploys it
```

## Install

Run on the server, in this order. Versions and checksums are pinned in the scripts,
and each script is safe to run again.

```bash
scripts/cluster/1-install-k3s.sh
source ~/.bashrc
scripts/cluster/2-install-helm.sh
scripts/cluster/5-install-monitoring.sh  # see docs/monitoring.md
scripts/cluster/3-install-argocd.sh
scripts/cluster/4-create-db-secret.sh   # the database waits until this exists
```

Monitoring comes before Argo CD because the app's manifests contain a `ServiceMonitor`.
Until monitoring has installed that type, Argo CD deploys nothing.

The `gitops` branch must exist first, because Argo CD deploys from it.

## Open the app and Argo CD

Both listen on the server's `127.0.0.1` only, so use VS Code port forwarding:

1. Connect to the server with VS Code Remote-SSH.
2. Open the **Ports** panel and choose **Forward a Port**.
3. Forward `30080` and `30443`.

| What | Address on your computer |
|---|---|
| App | http://localhost:30080 |
| Argo CD | https://localhost:30443 (accept the self-signed certificate warning) |

Argo CD user: `admin`. Print the password with:

```bash
kubectl -n argocd get secret argocd-initial-admin-secret -o jsonpath='{.data.password}' | base64 -d; echo
```

## Database

```text
Ingress -> Service -> 3 app Pods -> postgres Service -> PostgreSQL Pod -> 1 Gi volume
```

- **Storage:** PostgreSQL runs as a StatefulSet. Its volume is kept even if the
  StatefulSet is deleted. It is a folder on this server's disk, so it does not protect
  against losing the server. There are no backups yet.
- **Passwords:** `4-create-db-secret.sh` generates them and stores them only in the
  cluster, in the Secret `task-board-db`. They are never in Git. The app gets only its own
  password, for a database user that is not a superuser.
- **Schema:** the app creates its table on first use, from `devops-task-board/schema.sql`.
  A database lock makes sure only one replica does it.
- **Connections:** each Pod keeps a pool of 1 to 5 connections and replaces broken ones.
- **Network:** only app Pods can reach PostgreSQL. App Pods can reach only PostgreSQL and
  the cluster DNS.

When the database is down:

| Endpoint | Result | Why |
|---|---|---|
| `/healthcheck` | 200 | The app itself is fine. Restarting it would not help |
| `/readyz` | 503 | The Pod cannot serve tasks, so it gets no traffic |
| `/api/tasks` | 503 with a clear message | If every Pod is unready, the Ingress answers 503 itself |

The app recovers by itself when the database returns.

Open a database shell:
`kubectl -n task-board exec -it postgres-0 -- psql -U postgres taskboard`

## Where things are

| Path | Branch | Purpose |
|---|---|---|
| `scripts/cluster/` | `main` | Install scripts |
| `argocd/` | `main` | Argo CD settings and the Application |
| `task-board/` | `gitops` | Kubernetes manifests (Kustomize) |

## Troubleshooting

| Problem | Try |
|---|---|
| App not updating | `kubectl -n argocd get app task-board`, then look at the Application in the UI |
| Pod not starting | `kubectl -n task-board describe pod -l app.kubernetes.io/name=task-board` |
| App Pod stuck in `Init` | It is waiting for PostgreSQL: `kubectl -n task-board get pod postgres-0` |
| `postgres-0` shows `CreateContainerConfigError` | The Secret is missing. Run `scripts/cluster/4-create-db-secret.sh` |
| App logs | `kubectl -n task-board logs -l app.kubernetes.io/name=task-board --prefix` |
| A manual change disappears | Expected: Argo CD restores what Git says. Change the `gitops` branch instead |
| Roll back a release | `git revert` the "Deploy image" commit on `gitops` and push |

To remove everything: `/usr/local/bin/k3s-uninstall.sh` (this deletes all cluster data).
