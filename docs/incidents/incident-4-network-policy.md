# Incident 4: Network rule blocks the database

Planned test on 2027-01-01. The whole app was down for about 2 minutes. No tasks were lost.

| Time (UTC) | Event |
|---|---|
| 20:02:27 | Commit `4afcf6f` removes the rule that lets the app reach PostgreSQL |
| 20:02:30 | Argo CD applies it. **The app keeps working** |
| 20:02:59 | The app's open database connections are closed, to speed up the test |
| 20:03:04 | `/readyz` returns 503 |
| 20:03:13 | No app Pod is ready |
| 20:04:20 | **Firing:** "Database unavailable" |
| 20:04:50 | **Firing:** "Application unavailable" |
| 20:04:54 | Revert commit `92b726e` |
| 20:04:58 | The app answers again |
| 20:05:20 | **Resolved:** "Application unavailable" |
| 20:06:50 | **Resolved:** "Database unavailable" |

## Symptoms

- Every address returned `503 no available server`.
- All 3 app Pods were `Running` with 0 restarts, but `0/1` ready.
- Unlike in [incident 1](incident-1-database-down.md), the database Pod was running and ready.

## Investigation

**1. Is the database down?** No.

```bash
kubectl -n task-board get pods
kubectl -n task-board exec postgres-0 -c postgres -- pg_isready -h 127.0.0.1
```

`postgres-0` was `1/1`, and it was accepting connections.

**2. What does the app say?**

```bash
kubectl -n task-board logs deploy/task-board -c task-board --tail=3
```

`couldn't get a connection after 2.00 sec`. So the app works, the database works, and the
problem is between them.

**3. Is it the name or the connection?** Test both from inside an app Pod:

```bash
kubectl -n task-board exec -i deploy/task-board -c task-board -- python - <<'PY'
import socket
ip = socket.gethostbyname("postgres")
print("DNS:", ip)
socket.create_connection((ip, 5432), 3)
print("connected")
PY
```

The name was found, but the connection failed with `Connection refused`. PostgreSQL was
listening, so something on the way refused it: a network rule.

**4. Which rule?**

```bash
kubectl -n task-board get networkpolicy
kubectl -n task-board describe networkpolicy allow-app-to-database
```

`default-deny` blocks everything that is not allowed. `allow-app-to-database` allowed only port
53 (DNS). Port 5432 was missing, in a rule named after the database.

**5. Who changed it?**

```bash
git fetch && git log -p origin/gitops -- task-board/network-policy.yaml
```

Commit `4afcf6f` had removed those lines.

## Root cause

Commit `4afcf6f` on `gitops` removed the only rule that let the app connect to PostgreSQL.

**Why the app did not fail at once:** network rules are checked only for *new* connections. Each
Pod already had one open. The app replaces its connections about every hour, so without our test
step the failure would have come up to an hour after the change, or at the next restart. Until
then Argo CD showed "Healthy", and nothing warned us.

## Fix

Revert the commit on `gitops`. Revert commit: `92b726e`.

```bash
git revert 4afcf6f
git push origin HEAD:gitops
```

This restores the smallest rule that works: only app Pods, only to PostgreSQL Pods, only on port
5432. Deleting `default-deny` would also bring the app back, but it would open everything.

Checked afterwards: a new connection from an app Pod works, Argo CD is Synced and Healthy,
`/readyz` returns 200, and the task list is identical.

## Prevention

Already in place:

- Two alerts cover the failure once it starts.
- New Pods wait for the database before they start, and old Pods are kept until new ones are
  ready. A normal release would therefore get stuck instead of taking the app down.

Recommended, not done yet:

- After every change to a network rule, test a **new** connection (step 3). Opening the page is
  not enough.
- Require a pull request for manual changes to `gitops`.

## Evidence

In `docs/evidence/`: `incident-4-state.txt`, `incident-4-firing.png`, `incident-4-webhook.txt` and
`incident-4-resolved.png`. Pull requests #13 and #14 were released during this test. Their
rollouts appear in the recorded changes and did not cause the outage.
