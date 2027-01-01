# Load test: 1 replica and 3 replicas

10 users without pauses, 60 seconds, each test run twice. Made from the `.json` files in this
folder. What it means: [`docs/performance.md`](../../performance.md).

| | 1 replica, run a | 1 replica, run b | 3 replicas, run a | 3 replicas, run b |
|---|---:|---:|---:|---:|
| Requests per second | 153 | 155 | 359 | 355 |
| Average latency (ms) | 65 | 64 | 28 | 28 |
| p95 latency (ms) | 96 | 94 | 55 | 55 |
| p95 list (ms) | 89 | 87 | 50 | 48 |
| p95 create (ms) | 96 | 96 | 56 | 56 |
| p95 complete (ms) | 98 | 95 | 57 | 57 |
| p95 delete (ms) | 96 | 95 | 55 | 57 |
| Failed requests (%) | 0 | 0 | 0 | 0 |
| CPU, all app Pods (cores) | 0.25 | 0.25 | 0.60 | 0.60 |
| CPU, PostgreSQL (cores) | 0.07 | 0.07 | 0.16 | 0.16 |
| CPU, Ingress (cores) | 0.12 | 0.12 | 0.26 | 0.26 |
| CPU, k6 (cores) | 0.06 | 0.06 | 0.11 | 0.12 |
| CPU, whole server (of 2 cores) | 0.98 | 0.96 | 1.98 | 1.97 |
| App slowed down by its CPU limit (% of 0.1 s periods) | 98 | 99 | 2 | 2 |
| PostgreSQL slowed down by its CPU limit (% of 0.1 s periods) | 0 | 0 | 0 | 0 |
| Memory per app Pod, highest (MiB) | 30 | 30 | 30 | 30 |
| Memory PostgreSQL, highest (MiB) | 43 | 46 | 69 | 72 |
| Database connections, highest | 5 | 5 | 15 | 15 |
| Database transactions per second | 305 | 312 | 714 | 708 |
