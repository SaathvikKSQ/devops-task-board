# Kubernetes and Argo CD setup

One EC2 server runs K3s (Kubernetes), Argo CD and the app.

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
scripts/cluster/3-install-argocd.sh
```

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
| App logs | `kubectl -n task-board logs -l app.kubernetes.io/name=task-board --prefix` |
| A manual change disappears | Expected: Argo CD restores what Git says. Change the `gitops` branch instead |
| Roll back a release | `git revert` the "Deploy image" commit on `gitops` and push |

## Not included yet

Secrets and an initContainer come with PostgreSQL. The app has no credentials and
nothing to wait for today, and the assessment asks us not to add them artificially.

To remove everything: `/usr/local/bin/k3s-uninstall.sh` (this deletes all cluster data).
