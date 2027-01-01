# Incident 1: Database down

Planned test on 2027-01-01. The whole app was down for about 2 min 30 s. No tasks were lost.

| Time (UTC) | Event |
|---|---|
| 17:33:27 | Commit `836c1fb` sets PostgreSQL to 0 replicas |
| 17:33:38 | PostgreSQL is gone, `/readyz` returns 503 |
| 17:33:47 | No app Pod is ready |
| 17:35:10 | **Firing:** "Database unavailable" and "Application unavailable" |
| 17:35:51 | Revert commit `67bdc92` |
| 17:36:06 | The app answers again |
| 17:36:10 | **Resolved:** "Application unavailable" |
| 17:38:10 | **Resolved:** "Database unavailable" |

## Symptoms

- Every address, including the page itself, returned `503 no available server`.
- All 3 app Pods were `Running` with 0 restarts, but `0/1` ready.
- Two critical alerts reached the webhook.

## Investigation

**1. Is the app or the database broken?**

```bash
kubectl -n task-board get pods,statefulset,deployment,pvc -o wide
```

The app Pods ran without restarts. There was no `postgres-0` Pod, and its StatefulSet showed
`0/0`: zero Pods were *wanted*. The volume was still there (`Bound`).

**2. What do users see?**

```bash
curl -si http://localhost:30080/readyz
curl -si http://localhost:30080/api/tasks
```

Both returned 503. The answer came from the Ingress controller, because no app Pod was ready
to receive traffic.

**3. What happened in the cluster?**

```bash
kubectl -n task-board get events --sort-by=.lastTimestamp
```

`Stopping container postgres`, then `Readiness probe failed: 503` on all 3 app Pods.

**4. What does the app say?**

```bash
kubectl -n task-board logs deploy/task-board -c task-board --tail=3
```

`failed to resolve host 'postgres'`. The name has no address when no database Pod is ready.

The same search in Loki covers all replicas. These queries also work in Grafana under
**Explore**:

```bash
loki() {
  kubectl get --raw "/api/v1/namespaces/monitoring/services/loki:3100/proxy/loki/api/v1/query_range?limit=6&since=10m&query=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$1")"
}
loki '{namespace="task-board", app="task-board", level="ERROR"}'
loki '{job="loki.source.kubernetes_events"} |= "postgres"'
```

All 3 replicas logged `database_unavailable`. The events showed who removed the Pod: the
StatefulSet controller. So it was scaled down and did not crash.

**5. Who changed it?**

```bash
kubectl -n argocd get application task-board
git fetch && git log -1 -p origin/gitops
```

Argo CD was `Synced`, so the cluster matched Git and the mistake had to be in Git. The newest
commit, `836c1fb`, changed `replicas: 1` to `0`.

## Root cause

Commit `836c1fb` on `gitops` set `replicas: 0` for PostgreSQL, and Argo CD applied it.

All app Pods need the same single database. Without it `/readyz` fails on all of them, and
Kubernetes stops sending them traffic. That is why the page went down too.

## Fix

Revert the commit on the `gitops` branch. Revert commit: `67bdc92`.

```bash
git revert 836c1fb
git push origin HEAD:gitops
```

Scaling by hand with `kubectl` would not last, because Argo CD would set it back to 0.

Checked afterwards: Argo CD is Synced and Healthy with auto-sync on, `/healthcheck` and
`/readyz` return 200, and the task list is identical. "Database unavailable" resolved 2 minutes
after the repair because it counts the errors of the last 2 minutes.

## Prevention

Already in place:

- The volume is kept when PostgreSQL is scaled down (`Retain`).
- `/healthcheck` does not use the database, so the app Pods are not restarted for nothing and
  recover by themselves within seconds.
- Two alerts cover this failure.

Recommended, not done yet:

- Require a pull request for manual changes to `gitops`. The release workflow pushes there
  directly, so it needs an exception.
- Add a check on `gitops` that fails if PostgreSQL has fewer than 1 replica.
- Back up the database on a schedule. The volume does not protect against losing the server.

One PostgreSQL Pod remains a single point of failure. That is accepted on one small server.

## Evidence

In `docs/evidence/`: `block7-inc1-state.txt`, `block7-inc1-firing.png`,
`block7-inc1-webhook.txt` and `block7-inc1-resolved.png`.
