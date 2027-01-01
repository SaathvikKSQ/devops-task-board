# Acceptance check

Each item from the [assessment](ASSESSMENT.md), compared with the recorded evidence on
2027-01-01. "Met" means the evidence shows it happening, not only that it is configured.

| # | Minimum acceptance item | Result |
|---|---|---|
| 1 | CI blocks failing code or security checks | **Not met** |
| 2 | Merged PR builds and publishes a versioned image | Met |
| 3 | Argo CD deploys new images automatically | Met |
| 4 | Multiple replicas share persistent task data | Met |
| 5 | Tasks survive application Pod restarts | Met |
| 6 | Grafana shows real infrastructure and application metrics | Met |
| 7 | Centralized logging works across replicas | Met |
| 8 | At least three alerts are demonstrated | Met |
| 9 | At least three incidents are diagnosed and resolved | Met |
| 10 | The environment can be reproduced from documentation | Met on a test cluster |

## Evidence

**1. CI blocks failing code: not met.** The checks work: a failing test turned PR #2 red
([screenshot](evidence/Screenshot%202027-01-01%20143125.png)), and lint, test, code, secret and
image checks all fail on bad code ([output](evidence/phase-1/11-gates-fail-on-bad-code.txt)).
But `main` has no protection rule, so GitHub still allows a merge when checks are red
([output](evidence/phase-6/02-branch-protection.txt)). The screenshot does not show the merge button.

**2 and 3. Image published and deployed.** PR #8 was merged at 18:59:05. The image was
published, the tag was committed to `gitops`, and Argo CD deployed it at 19:00:29. The running
Pods use the image tagged with the merge commit
([output](evidence/phase-6/01-release-from-pr-8.txt)).

PR #9 released a visible change, a progress bar ([screenshot](evidence/phase-6/07-progress-bar-live.png)).
During the rollout 280 requests succeeded and none failed, and the tasks stayed the same
([output](evidence/phase-6/06-visible-ui-release.txt)).

**4 and 5. Shared data that survives restarts.** A new task was visible through all three
Pods. After a rolling restart the tasks were the same, with 396 requests succeeding and none
failing. They also survived deleting the database Pod
([output](evidence/phase-3/postgresql-live/validation.txt)). Before the fix, tasks were lost
([restart](evidence/phase-3/01-tasks-lost-after-restart.txt),
[replicas](evidence/phase-3/02-replicas-disagree.txt)).

**6. Real metrics.** [Infrastructure](evidence/Screenshot%202027-01-01%20172458.png),
[application](evidence/Screenshot%202027-01-01%20172445.png) and
[SLO](evidence/phase-5/slo-panels.png) panels with live data.

**7. Central logs.** Successful and failed requests from all three replicas, read from Loki
([output](evidence/phase-6/03-logs-from-every-replica.txt),
[screenshot](evidence/Screenshot%202027-01-01%20222257.png)).

**8. Alerts.** Four different alerts fired, reached the webhook and resolved:

| Alert | Firing | Webhook | Resolved |
|---|---|---|---|
| Database unavailable, Application unavailable | [image](evidence/block7-inc1-firing.png) | [output](evidence/block7-inc1-webhook.txt) | [image](evidence/block7-inc1-resolved.png) |
| Excessive restarts | [image](evidence/block7-inc2-firing.png) | [output](evidence/block7-inc2-webhook.txt) | [image](evidence/block7-inc2-resolved.png) |
| Rollout stuck | [image](evidence/block7-inc3-firing.png) | [output](evidence/block7-inc3-webhook.txt) | [image](evidence/block7-inc3-resolved.png) |

**9. Incidents.** [Database down](incidents/incident-1-database-down.md),
[CrashLoopBackOff](incidents/incident-2-crashloopbackoff.md) and
[failing readiness probe](incidents/incident-3-readiness-probe.md).

**10. Reproducible.** The documented steps were run on an empty throwaway cluster. About six
minutes later the app, database, metrics and logs all worked
([output](evidence/phase-6/04-setup-from-zero.txt)). The test found two setup bugs, now fixed:

- In the old order, Argo CD deployed nothing ([output](evidence/phase-6/05-old-setup-order-fails.txt)).
- The log collector failed to install, because its namespace did not exist yet.

Limit: scripts 1 and 2 (K3s and Helm) were not part of this test. They built the real server.

## What is missing

**Needed for the minimum criteria**

1. Protect `main` (steps in the [README](../README.md#use-your-own-fork), point 5). Then open a
   PR with a failing test and take a screenshot that includes the blocked merge button.

**Would make item 10 stronger**

1. Follow the README on a brand new server, including scripts 1 and 2.

**Asked for elsewhere in the assessment**

| Task | Missing |
|---|---|
| 2.1 | Recorded proof that Argo CD undoes a manual replica change. It is switched on. The autoscaler now controls the replica count, so test it with another field |
| 2.3 | Recorded proof of denied RBAC access and of the ResourceQuota limit. Blocked database traffic is [recorded](evidence/phase-3/postgresql-live/validation.txt) |
| 4.5 | "High API error rate" has never been triggered on purpose. Three alerts are required, so this is extra |
| 6 | Two of the five incidents: NetworkPolicy failure and high latency |

**Evidence files that do not prove what their name says**

| File | Problem |
|---|---|
| `block4-3replicas-reads.txt` | All reads are the same. Use `phase-3/02-replicas-disagree.txt` |
| `block4-restart-loss.txt` | No task is lost. Use `phase-3/01-tasks-lost-after-restart.txt` |
| `block5-health-vs-readyz.txt` | The answers are empty. Use `phase-3/postgresql-live/validation.txt`, part 4 |
| `block5-restart-persistence.txt` | No task list after the restart. Use `phase-3/postgresql-live/validation.txt`, part 2 |
