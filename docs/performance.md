# Load test, scaling and SLOs (Task 5)

**In short:** going from 1 to 3 replicas made the app 2.3 times faster, not 3 times. With
1 replica the app's own CPU limit was the bottleneck. With 3 replicas the whole server was full.
PostgreSQL was never the bottleneck.

## Read this first: limits of these results

**k6 ran on the same server as everything it tested** (2 vCPU, 8 GB RAM), together with K3s,
Argo CD, Prometheus, Grafana and Loki.

- The numbers show how this server behaves. They are not the app's maximum on other hardware.
- With 3 replicas the server used 1.98 of its 2 CPUs. k6 alone took 0.11, so the app would
  probably be somewhat faster with k6 on another machine.
- The comparison between 1 and 3 replicas is fair: same server, same test, and repeated runs
  differed by about 1%.
- The tests are short (60 seconds) and the task list was short (3 tasks plus those being
  tested). Long lists would cost the app and the database more.

## How it was tested

10 virtual users repeat, without pauses: list, create, complete, delete. Each test ran twice.

```bash
python test/load/run.py 1-replica-run-a 10 60s   # name, users, duration
```

The script starts k6, and meanwhile reads the CPU counters of each Pod and the connection count
of PostgreSQL. Replicas were changed through the `gitops` branch (`9869424` and `4ee67ff`).

k6 used `http://localhost:30080`, the Ingress. Port 8081 was not open, and the usual way to open
it, `kubectl port-forward`, sends all traffic to **one** Pod. Extra replicas would get nothing.

## Results (5.1 and 5.2)

Averages of two runs:

| | 1 replica | 3 replicas | Change |
|---|---:|---:|---:|
| Requests per second | 154 | 357 | 2.3 x |
| Average latency | 64 ms | 28 ms | -57% |
| p95 latency | 95 ms | 55 ms | -42% |
| Failed requests | 0 | 0 | |
| CPU, all app Pods | 0.25 cores | 0.60 cores | 2.4 x |
| CPU, PostgreSQL | 0.07 cores | 0.16 cores | 2.2 x |
| CPU, whole server | 0.97 of 2 | 1.98 of 2 | full |
| App held back by its CPU limit | 98% of periods | 2% of periods | |
| Memory per app Pod | 30 MiB | 30 MiB | |
| Database connections | 5 | 15 | 5 per Pod |

All numbers: [`comparison.md`](evidence/phase-5/comparison.md).

About 0.8 of the 2 CPUs at 3 replicas went to work outside the app, PostgreSQL, the Ingress and
k6. We did not measure it in detail. Likely parts are networking, log collection and K3s itself.

## Questions

### Does adding replicas always improve throughput?

No. It helps only while the app itself is the bottleneck and there is free CPU.

- From 1 to 3 replicas it helped, because the single Pod was stuck at its CPU limit.
- It gave 2.3 times more and not 3 times, because the server ran out of CPU first. Each of the
  3 Pods used only 0.20 of the 0.25 cores it was allowed.
- More Pods than that did not help. In the autoscaler test the app grew to 5 Pods, and the
  average was 326 requests per second, no better than the 357 with a steady 3. (That test began
  with 3 Pods, so the two are not exactly comparable.)

### Can PostgreSQL become the bottleneck?

Yes, but not here. At 357 requests per second it used 0.16 of its 0.5 cores and was never held
back by its limit. Tested alone, it answered about 10,800 list queries per second.

It would become the bottleneck with:

- **Too many connections.** The limit is 40, and each app Pod opens up to 5. More than 7 Pods
  would not fit, so the autoscaler stops at 5 (plus 1 during updates: 30 connections).
- **Long task lists.** Each list request reads every task, because the API has no paging.
- **Many writes**, which must all go to the same database and disk.

### What happens at the CPU limit?

The app gets slower, but it does not crash. Linux lets the Pod run for its share of each
0.1 second and then pauses it until the next one. With 1 replica this happened in 98% of the
periods. Requests waited in line, and the p95 latency was 95 ms instead of 55 ms.

Memory is different: a container that goes over its *memory* limit is stopped and restarted.

The server was half idle during the 1-replica test. So low server CPU does not prove that
the app has enough CPU.

### When does database connection pooling help?

When requests are short and frequent, because opening a connection costs far more than a small
query. We measured PostgreSQL alone with 5 connections, for 10 seconds each:

| | Queries per second | Average time |
|---|---:|---:|
| Connections kept open, like a pool | 10,777 | 0.5 ms |
| New connection for every query | 77 | 65 ms |

A pool also protects the database: a busy Pod waits for a free connection and never opens more
than 5. In the tests, 10 users were served by 5 connections without errors.

A pool does **not** help when queries themselves are slow, or when PostgreSQL has no CPU left.
Too many pools can even hurt: every new Pod brings 5 more connections.

Output: [`postgres-alone.txt`](evidence/phase-5/postgres-alone.txt).

### How does application scaling differ from database scaling?

| | App | PostgreSQL |
|---|---|---|
| Keeps data? | No, any Pod can answer any request | Yes, there must be one correct copy |
| Add more copies | Easy, done in seconds by the autoscaler | Copies can only read. Writes still go to one server |
| Usual first step | More Pods | More CPU and memory, better queries, indexes, a pool |
| If one copy stops | The others continue | The app is down until it is back ([incident 1](incidents/incident-1-database-down.md)) |

The app could be scaled this way only after the tasks moved out of its memory
([state problem](state-problem.md)).

## Autoscaler (HPA)

`task-board/autoscaler.yaml` on the `gitops` branch keeps 3 to 5 app Pods. It adds Pods when
they use more than 125m CPU on average, half of their limit, and waits for 2 quiet minutes before
it removes any.

What happened with 100 seconds of load, in UTC:

| Time | |
|---|---|
| 18:21:46 | Load starts, 3 Pods |
| 18:22:24 | 198m CPU per Pod, over the target |
| 18:22:38 | 5 Pods ready |
| 18:23:26 | Load ends. 32,593 requests, none failed |
| 18:25:42 | Back to 3 Pods |

Full output: [`hpa-timeline.txt`](evidence/phase-5/hpa-timeline.txt).

The Deployment no longer has a `replicas` number. Argo CD would keep resetting it and work against
the autoscaler. To change the number of Pods, edit `minReplicas` and `maxReplicas`.

On this server the extra Pods add safety rather than speed, because 3 busy Pods already fill it.

## SLOs

Two panels at the top of the dashboard **Task Board: Application**, in
`monitoring/dashboards/application.json`:

| SLO, over 24 hours | Why this target | Measured |
|---|---|---:|
| 99.9% of API requests succeed (no 5xx) | One failure in 1,000 is acceptable for a small tool on one server | 99.999% |
| 95% of API requests finish within 500 ms | Below this, a click feels quick | 100.00% |

![SLO panels](evidence/phase-5/slo-panels.png)

The period is 24 hours because Prometheus keeps only 2 days of data. In production it would
usually be about 30 days.

**Error budget.** 99.9% success leaves 0.1% that may fail: 1 in every 1,000 requests. The panels
show how much of that is left. While there is budget, release normally. When it is used up, stop
releasing features and fix reliability first.

**Two weaknesses to know about:**

- **Full outages are missed.** The app counts its own requests, so when no Pod is ready nobody
  counts. Today's planned outages are almost invisible in the 99.999%. The alert "Application
  unavailable" covers that case. Counting at the Ingress instead would fix it.
- **The load tests dominate today's numbers.** Almost all requests in this period came from k6.
