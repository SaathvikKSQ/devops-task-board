# Final report: DevOps Task Board

Date: 2027-01-01 · Assignment: [`ASSESSMENT.md`](ASSESSMENT.md) · Setup: [`README.md`](../README.md)

## 1. Summary

We took a small Python web app that lost its data on every restart, and built everything needed
to run it reliably: automatic checks, automatic deployment, a shared database, monitoring, logs,
alerts and tested recovery. It all runs on one server with 2 vCPU and 8 GB RAM.

| Question | Answer |
|---|---|
| Are the minimum acceptance criteria met? | **Yes, all 10.** Item 10 was tested on a throwaway cluster, not on a new server |
| Is the full assignment complete? | **No, but nearly.** The high latency incident and the proof that Argo CD undoes a manual change are missing |
| How does a change reach users? | Merge a pull request. The new version is live about 3 minutes later, with no failed requests in the release we measured |
| Do tasks survive a restart? | Yes, including a restart of the database |
| How much load can it take? | About 357 requests per second with 3 copies of the app |
| What is the biggest risk? | There is one server and **no database backup** |

![The running app](evidence/phase-6/10-app-with-filters.png)

*The app today. The progress bar and the filter buttons were released through the pipeline.*

## 2. How it works

```mermaid
flowchart LR
  dev([Developer]) -->|pull request| checks[6 automatic checks]
  checks -->|merge| build[Build and scan image]
  build --> registry[(Image registry)]
  build -->|new version number| gitops[gitops branch]
  gitops --> argo[Argo CD]
  argo -->|deploys| pods[3 to 5 app Pods]
  registry -.-> pods
  user([User]) --> pods
  pods --> db[(PostgreSQL)]
  pods -.->|metrics, logs| mon[Prometheus and Loki]
  mon --> graf[Grafana]
  graf -->|alerts| hook[Webhook]
```

1. A developer opens a pull request. Six checks must pass before it can be merged.
2. After the merge, GitHub Actions builds an image, scans it and publishes it. Its tag is the
   commit SHA, so every version can be traced.
3. GitHub Actions writes the new tag to the `gitops` branch.
4. Argo CD sees the change and updates the cluster, one Pod at a time.
5. Every app Pod reads and writes the same PostgreSQL database.
6. Metrics and logs go to Grafana, which sends an alert when something is wrong.

**Terms used here.** A *Pod* is one running copy of a program. *GitOps* means the cluster always
follows what is written in Git. *p95 latency* is the time within which 95% of requests finish.

| Part | Tool |
|---|---|
| App | Python 3.14, PostgreSQL 18.7 |
| Cluster | K3s (Kubernetes) with Traefik |
| Checks | Ruff, pytest, Bandit, pip-audit, Gitleaks, Trivy |
| Delivery | GitHub Actions, GHCR, Argo CD, Kustomize |
| Monitoring | Prometheus, Grafana, Loki, Alloy |
| Load test | k6 |

## 3. What was built

### 3.1 A secure pipeline (Task 1)

- The image is about 24 MB compressed. The app runs as a normal user and cannot change its own files.
- Each pull request runs lint, unit tests, a code scan, a dependency scan, a secret scan, and an
  image build with a vulnerability scan and API tests.
- `main` accepts changes only through a pull request with all six checks green.

![A failing test blocks the merge](evidence/Screenshot%202027-01-02%20011523.png)

*PR #11 has a test that fails on purpose. The failed check is "Required" and the merge button is disabled.*

This protection was added late. Pull requests up to #10 were merged without it, although their
checks had passed.

### 3.2 Deployment from Git (Task 2)

- Argo CD deploys the `gitops` branch. Nobody needs to run `kubectl` to release.
- Everything is blocked by default on the network, and only the needed paths are open.
- The app has no access to the Kubernetes API. Viewers can look but not change anything.
- The namespace has limits for CPU, memory and Pods.

![Argo CD](evidence/Screenshot%202027-01-01%20163802.png)

*Argo CD: the cluster matches Git, and all parts are healthy. The release was written by `github-actions[bot]`.*

We also checked the controls: a viewer could not read Secrets, a Pod over the quota was refused,
and a Pod running as root was refused ([output](evidence/phase-6/09-access-and-quota.txt)).

### 3.3 The central problem: lost and different data (Task 3)

The original app kept tasks in its own memory. We first proved the defect:

| Test | Before | After moving to PostgreSQL |
|---|---|---|
| Restart the app | 8 tasks became 3 | All tasks kept |
| Three copies of the app | Three different lists | The same list everywhere |
| Delete one task by its id, three times | Three *different* tasks deleted | Each id exists only once |
| Requests during a restart | Not measured | 396 succeeded, 0 failed |
| Delete the database Pod | No database | All tasks kept on the volume |

If the database is down, the app says so clearly (503) and recovers by itself. Kubernetes does not
restart it for nothing. Details: [`state-problem.md`](state-problem.md) and
[the validation output](evidence/phase-3/postgresql-live/validation.txt).

**Release with a visible change.** PR #9 added the progress bar. During the rollout 280 requests
succeeded, none failed, and the tasks stayed the same
([output](evidence/phase-6/06-visible-ui-release.txt)).

### 3.4 Monitoring, logs and alerts (Task 4)

![Infrastructure dashboard](evidence/Screenshot%202027-01-01%20172458.png)

*Infrastructure: server CPU, memory and disk, Pods, restarts and the database.*

![Logs from several Pods](evidence/Screenshot%202027-01-01%20222257.png)

*Logs of all app Pods in one place. A test also found the successful and failed requests of all
three Pods ([output](evidence/phase-6/03-logs-from-every-replica.txt)).*

| Alert | Tested on purpose? |
|---|---|
| Application unavailable | Yes |
| Database unavailable | Yes |
| Excessive restarts | Yes |
| Rollout stuck | Yes |
| High API latency | No. It fired once as a side effect |
| High API error rate | No |

The four tested alerts fired, reached the webhook and resolved.

| Firing | Resolved |
|---|---|
| ![Firing](evidence/block7-inc1-firing.png) | ![Resolved](evidence/block7-inc1-resolved.png) |

### 3.5 Speed and scaling (Task 5)

| | 1 copy | 3 copies |
|---|---:|---:|
| Requests per second | 154 | 357 |
| p95 latency | 95 ms | 55 ms |
| Failed requests | 0 | 0 |
| Server CPU used | 0.97 of 2 | 1.98 of 2 |

- Three copies were 2.3 times faster, not 3 times, because the **server** ran out of CPU. The
  database was never the bottleneck.
- The autoscaler went from 3 to 5 Pods 52 seconds after the load started, and back to 3 about 2
  minutes after it ended. None of the 32,593 requests failed.
- The load generator ran on the same server, so these are not the app's maximum numbers.

![SLO panels](evidence/phase-5/slo-panels.png)

*The targets: 99.9% of requests succeed, and 95% finish within 500 ms. Both were met. The panels do
not count full outages, because the app counts its own requests.*

Details and the five answers: [`performance.md`](performance.md).

### 3.6 Incidents (Task 6)

Each one was caused on purpose, detected by an alert and fixed through Git. No tasks were lost.

| Incident | Effect on users | Found by | Root cause | Report |
|---|---|---|---|---|
| 1. Database down | Down about 2.5 minutes | Two alerts | Database set to 0 copies | [Report](incidents/incident-1-database-down.md) |
| 2. Crash loop | None | Excessive restarts | Bad `PORT` value | [Report](incidents/incident-2-crashloopbackoff.md) |
| 3. Failing readiness check | None | Rollout stuck | Wrong probe address | [Report](incidents/incident-3-readiness-probe.md) |
| 4. Network rule | Down about 2 minutes | Two alerts | Rule to the database removed | [Report](incidents/incident-4-network-policy.md) |

![Incident 4 alert](evidence/incident-4-firing.png)

*Incident 4. The app kept working at first, because network rules affect only new connections.*

**What we learned**

- Bad releases did not reach users, because old Pods stay until new ones are ready.
- One database is a single point of failure. Both outages were about reaching it.
- "Healthy" in Argo CD does not prove that everything works, as incident 4 showed.
- Testing the documentation is worth it. Installing on an empty cluster found two setup bugs, now
  fixed.

## 4. Comparison with the assignment

**Done** means shown with evidence. **Partly** means it works or exists, but a requested proof is
missing.

| Task | Status | Evidence, or what is missing |
|---|---|---|
| 1.1 Docker image | Done | [Runtime checks](evidence/phase-1/10-container-runtime.txt), [dashboard](evidence/phase-1/12-dashboard.png) |
| 1.2 Pull request checks | Done | Blocked merge above, [all gates fail on bad code](evidence/phase-1/11-gates-fail-on-bad-code.txt) |
| 1.3 Release pipeline | Done | [PR #8 from merge to running Pods](evidence/phase-6/01-release-from-pr-8.txt) |
| 2.1 Argo CD | **Partly** | Automatic deployment is shown. Missing: proof that a manual change is undone. The setting is on |
| 2.2 App on Kubernetes | Done | Probes, limits and rolling updates, used in every release |
| 2.3 Security controls | Done | [Access and quota](evidence/phase-6/09-access-and-quota.txt), [blocked network traffic](evidence/phase-3/postgresql-live/validation.txt) |
| 3.1 and 3.2 State problem | Done | [Lost tasks](evidence/phase-3/01-tasks-lost-after-restart.txt), [different lists](evidence/phase-3/02-replicas-disagree.txt) |
| 3.3 PostgreSQL | Done | [Validation](evidence/phase-3/postgresql-live/validation.txt) |
| 3.4 Rollout and rollback | Done | [Visible release](evidence/phase-6/06-visible-ui-release.txt), [failed rollout and revert](incidents/incident-3-readiness-probe.md) |
| 4.1 Monitoring tools | Done | [Setup output](evidence/phase-6/04-setup-from-zero.txt) |
| 4.2 Infrastructure dashboard | **Partly** | The dashboard works. Scaling from 1 to 3 was [measured](evidence/phase-5/comparison.md), but there is no dashboard picture of it |
| 4.3 App metrics | Done | All 5 requested metrics, see [`monitoring.md`](monitoring.md) |
| 4.4 Central logs | Done | [Logs of every Pod](evidence/phase-6/03-logs-from-every-replica.txt) |
| 4.5 Alerts | Done | 4 tested, 3 required. Bonus done: webhook |
| 5.1 and 5.2 Load tests | Done | [Comparison](evidence/phase-5/comparison.md) |
| 5.3 Autoscaler | Done | [Timeline](evidence/phase-5/hpa-timeline.txt) |
| 5.4 SLOs | Done | Panels above. Bonus not done: burn-rate alert |
| 6 Incidents | **Partly** | 4 of 5. Missing: high latency. The minimum of 3 is met |
| 7 Documentation | Done | All 14 requested parts are in the repository |
| 7 Final demonstration | **To do** | The live demo itself. A new small change is needed, because both prepared ones are already live |

The ten minimum criteria, one by one: [`acceptance.md`](acceptance.md).

### Where we chose differently

| Assignment | Our choice | Why |
|---|---|---|
| Memory limit 256 Mi (suggested) | 128 Mi | The app used about 30 Mi under load |
| `gitops` in the same or another repository | A separate branch | `main` stays protected, and the release never pushes to it |
| At least 2 copies | 3 to 5 | Set by the autoscaler |
| Estimated 13 to 18 working days | Much less time | The focus was on the minimum criteria first, so some extra proofs are missing |

## 5. Suggested improvements

### First: finish the assignment

| # | Improvement | Why |
|---|---|---|
| 1 | Record that Argo CD undoes a manual change | Completes Task 2.1. Quick, no downtime |
| 2 | Run the high latency incident | Completes Task 6 and tests the latency alert |
| 3 | Take a dashboard picture while scaling from 1 to 3 | Completes Task 4.2 |
| 4 | Follow the README on a new server | Makes the "reproducible" claim complete |

### Next: the biggest risks

| # | Improvement | Why |
|---|---|---|
| 5 | **Back up the database every day, outside the server, and test a restore** | Losing the server today means losing all tasks |
| 6 | Require a pull request for manual changes to `gitops` | All four incidents began with a direct change there |
| 7 | Check the site from outside the server | If the server fails, Grafana fails with it and nobody is told |
| 8 | Send alerts to email or Slack | The webhook only prints them, so somebody has to look |
| 9 | Count requests at the Ingress for the SLO | Full outages are missed today |

### Later: if the app grows

| # | Improvement | Why |
|---|---|---|
| 10 | Add login and HTTPS | Everybody who can reach the app can change every task. Today it is reachable only through a tunnel |
| 11 | Load the task list in pages | Each request reads every task |
| 12 | Add a burn-rate alert | Warns early when errors use up the budget too fast |
| 13 | Add a test environment | Changes now go straight to the live app |
| 14 | Use a second server and a database copy | Removes the single point of failure, but costs more |
| 15 | Sign the images | Proves that an image came from our pipeline |

**If there is time for only three:** do 1 and 2 to complete the assignment, and 5 to protect the data.

## 6. Conclusion

The project meets all ten minimum criteria. The main goal is reached: the app no longer loses
data, a change goes live safely by merging a pull request, and failures are detected and can be
undone through Git. It is a solid setup for learning and for small internal use. Before real
users depend on it, it needs at least backups, outside monitoring and login.
