# Incident 2: CrashLoopBackOff after a bad setting

Planned test on 2027-01-01. Users were not affected: 3 app Pods stayed ready the whole time.

| Time (UTC) | Event |
|---|---|
| 17:40:56 | Commit `f1adc17` sets `PORT` to `80a80` |
| 17:41:05 | Argo CD has applied it. One new Pod starts and crashes |
| 17:41:19 | First `CrashLoopBackOff` |
| 17:42:40 | **Firing:** "Excessive restarts" |
| 17:43:33 | Revert commit `b2255d3` |
| 17:43:40 | The broken Pod is gone. Argo CD is Synced and Healthy |
| 17:51:40 | **Resolved:** "Excessive restarts" |

## Symptoms

- One new app Pod was in `CrashLoopBackOff`, with 4 restarts in about 2 minutes.
- The rollout was stuck: 1 updated Pod, not ready. Argo CD showed `Progressing`.
- The app still answered 200.

## Investigation

**1. Which Pods fail?**

```bash
kubectl -n task-board get pods,deployment,replicasets -o wide
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:30080/readyz
```

Only the newest Pod failed. The old ones had 0 restarts, so the problem came with a change
and not from the server or the database.

**2. Why does it restart?**

```bash
pod=task-board-7f54b47d55-kdbpc
kubectl -n task-board get events --sort-by=.lastTimestamp --field-selector involvedObject.name=$pod
kubectl -n task-board describe pod $pod | grep -E 'State:|Reason:|Exit Code:|Restart Count:|PORT:'
```

`Exit Code: 1` means the app stopped itself. Running out of memory would show 137. The events
also show a failed startup probe with `connection refused`. That is a result of the crash, not
its cause.

**3. What did the app say before it stopped?**

```bash
kubectl -n task-board logs $pod -c task-board --previous
```

`Invalid configuration: invalid literal for int() with base 10: '80a80'`

The same in Loki, where the log is kept after the Pod is deleted. These queries also work in
Grafana under **Explore**:

```bash
loki() {
  kubectl get --raw "/api/v1/namespaces/monitoring/services/loki:3100/proxy/loki/api/v1/query_range?limit=6&since=10m&query=$(python3 -c 'import sys,urllib.parse;print(urllib.parse.quote(sys.argv[1]))' "$1")"
}
loki '{namespace="task-board", app="task-board", level="CRITICAL"}'
loki '{job="loki.source.kubernetes_events"} |= "BackOff"'
```

**4. Where does the value come from?**

```bash
git fetch && git log -1 -p origin/gitops
```

The newest commit, `f1adc17`, added `PORT: "80a80"`.

## Root cause

Commit `f1adc17` on `gitops` gave the app a port that is not a number. The app checks its
settings when it starts, logs the problem and exits. Kubernetes restarted it, and it failed the
same way each time.

Users were not affected because of the rolling update settings (`maxUnavailable: 0`): an old
Pod is removed only after a new one is ready.

## Fix

Revert the commit on the `gitops` branch. Revert commit: `b2255d3`.

```bash
git revert f1adc17
git push origin HEAD:gitops
```

Restarting or deleting the Pod would not help, because the new one would get the same setting.

The alert resolved about 8 minutes after the repair because it counts the restarts of the
last 10 minutes. For this alert, "still firing" does not always mean "still broken".

## Prevention

Already in place:

- Rolling updates keep the old Pods until the new ones work.
- The app reports bad settings clearly and stops, instead of running with a wrong value.
- An alert covers repeated restarts.

Recommended, not done yet:

- Require a pull request for manual changes to `gitops`. The release workflow pushes there
  directly, so it needs an exception.
- Add a check on `gitops` that starts the app with the new settings before they are deployed.
  A check of the YAML alone would not find this, because the file was valid.

## Evidence

In `docs/evidence/`: `block7-inc2-state.txt`, `block7-inc2-firing.png`,
`block7-inc2-webhook.txt` and `block7-inc2-resolved.png`.
