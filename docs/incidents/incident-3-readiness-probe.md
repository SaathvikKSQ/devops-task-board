# Incident 3: Failing readiness probe

Planned test on 2027-01-01. Users were not affected: the 3 old app Pods kept serving.

| Time (UTC) | Event |
|---|---|
| 17:54:23 | Commit `7cc75d2` points the readiness probe at `/ready` |
| 17:54:30 | Argo CD has applied it. One new Pod starts |
| 17:54:35 | The new Pod runs, but its readiness check gets 404 |
| 17:58:00 | **Firing:** "Rollout stuck" |
| 17:58:50 | Revert commit `4c6a6b6` |
| 17:59:02 | The broken Pod is gone. Argo CD is Synced and Healthy |
| 17:59:30 | **Resolved:** "Rollout stuck" |

## Symptoms

- One new app Pod was `Running` with 0 restarts, but stayed `0/1` ready.
- The rollout did not move: 1 updated Pod, 3 old Pods. Argo CD showed `Progressing`.
- The app still answered 200.

This failure is quiet. Nothing crashes and users notice nothing, but new versions do not arrive.

## Investigation

**1. Which Pod is not ready, and does it receive traffic?**

```bash
kubectl -n task-board get pods,deployment,replicasets
kubectl -n task-board get endpointslices -l kubernetes.io/service-name=task-board -o jsonpath='{range .items[*].endpoints[*]}{.targetRef.name} ready={.conditions.ready}{"\n"}{end}'
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:30080/api/tasks
```

Only the newest Pod was not ready, so it got no traffic. The 3 old Pods did.

**2. Why is it not ready?**

```bash
pod=task-board-d666c88bd-sgkdt
kubectl -n task-board get events --sort-by=.lastTimestamp --field-selector involvedObject.name=$pod
kubectl -n task-board describe pod $pod | grep -E 'Ready:|Restart Count:|Liveness:|Readiness:|Startup:'
```

`Readiness probe failed: HTTP probe failed with statuscode: 404`. In Incident 1 the code was
503, which means the app answers but cannot reach the database. 404 means the address does not
exist.

**3. Is the app itself healthy?**

```bash
ip=$(kubectl -n task-board get pod $pod -o jsonpath='{.status.podIP}')
curl -s -w ' %{http_code}\n' http://$ip:8080/ready    # 404 Not found
curl -s -w ' %{http_code}\n' http://$ip:8080/readyz   # 200 ready
```

Yes. The app was ready, but the probe asked at the wrong address.

**4. What do the logs say?**

```bash
kubectl -n task-board logs $pod -c task-board --tail=5
```

A `404` every 5 seconds, which is exactly how often the probe runs. The same in Loki. These
queries also work in Grafana under **Explore**:

```bash
loki() {
  kubectl get --raw "/api/v1/namespaces/monitoring/services/loki:3100/proxy/loki/api/v1/query_range?limit=6&since=10m&query=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$1")"
}
loki '{namespace="task-board", app="task-board"} | json | status="404"'
loki '{job="loki.source.kubernetes_events"} |= "Readiness probe failed"'
```

**5. Who changed it?**

```bash
git fetch && git log -1 -p origin/gitops
```

The newest commit, `7cc75d2`, changed the probe path from `/readyz` to `/ready`.

## Root cause

Commit `7cc75d2` on `gitops` pointed the readiness probe at `/ready`, an address the app does
not have. Every check got 404, so Kubernetes never marked the new Pod as ready.

Users were not affected because of the rolling update settings (`maxUnavailable: 0`): an old
Pod is removed only after a new one is ready.

## Fix

Revert the commit on the `gitops` branch. **Revert commit:
`4c6a6b687a5c50c0ad714fc87bd7f0ea6d6120d4`.**

```bash
git revert 7cc75d2
git push origin HEAD:gitops
```

Argo CD applied it and removed the broken Pod. The 3 old Pods already matched the reverted
settings, so they kept running without a restart.

## Prevention

Done:

- Added the alert "Rollout stuck": an app Pod is not ready for 3 minutes while others still
  work. Before this, none of the alerts covered this failure. This incident was its first test.

Already in place: rolling updates keep the old Pods until the new ones are ready.

Recommended, not done yet:

- Require a pull request for manual changes to `gitops`. The release workflow pushes there
  directly, so it needs an exception.
- Add a check on `gitops` that starts the app and calls the probe addresses from the manifest.
  The YAML was valid, so a syntax check would not find this.

## Evidence

In `docs/evidence/`: `block7-inc3-state.txt`, `block7-inc3-firing.png`,
`block7-inc3-webhook.txt` and `block7-inc3-resolved.png`.
