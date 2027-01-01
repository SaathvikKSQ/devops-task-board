# Monitoring, logs and alerts

```text
app Pods --/metrics--> Prometheus --+
Kubernetes and server metrics ------+--> Grafana --alerts--> alert-receiver (webhook)
app and database logs -> Alloy -> Loki -+
```

Everything runs in the `monitoring` namespace, with one replica of each part and 2 days of
data, to fit on a server with 8 GB RAM.

## Install or update

```bash
scripts/cluster/5-install-monitoring.sh
```

Run it again after changing anything in `monitoring/`. It prints free memory before and
after each part.

## Open Grafana

Forward port `30300` in VS Code, then open http://localhost:30300. User: `admin`. Password:

```bash
kubectl -n monitoring get secret grafana-admin -o jsonpath='{.data.admin-password}' | base64 -d; echo
```

Dashboards, alerts and data sources come from Git. Changes made in the web page are not kept.

## Dashboards

| Dashboard | Shows |
|---|---|
| Task Board: Infrastructure | Server CPU, memory, disk. Pods, restarts, CPU and memory per Pod. PostgreSQL |
| Task Board: Application | SLOs and error budget, request rate, errors, latency, traffic per Pod, task changes, log search |

## Metrics from the app

| Metric | Labels |
|---|---|
| `http_requests_total` | `method`, `route`, `status` |
| `http_request_duration_seconds` | `method`, `route` |
| `task_operations_total` | `operation`: create, complete, reopen, delete |
| `task_operation_failures_total` | `operation`: create, update, delete. `reason`: invalid, not_found, database |
| `database_connection_errors_total` | none |

`route` is a pattern such as `/api/tasks/{id}`, never the real address. Otherwise every task
would create new series and Prometheus would run out of memory.

## Logs

The app writes one JSON object per line with `timestamp`, `level`, `event`, `method`, `route`
and `status`. Successful health checks and metric reads are not logged, because they would
drown out everything else. Failed ones are.

Search in Grafana under **Explore**, data source **Loki**:

| To find | Query |
|---|---|
| All app logs | `{namespace="task-board", app="task-board"}` |
| One replica | `{namespace="task-board", pod="<pod name>"}` |
| Errors only | `{namespace="task-board", level="ERROR"}` |
| Failed requests | `{app="task-board"} \| json \| status >= 400` |
| Kubernetes events | `{job="loki.source.kubernetes_events"}` |

## Alerts

| Alert | Fires when | For |
|---|---|---|
| Application unavailable | No app Pod is ready | 1 min |
| High API error rate | Over 5% of API requests return 5xx, with at least 0.1 requests per second | 2 min |
| High API latency | p95 is over 500 ms, with the same minimum traffic | 2 min |
| Database unavailable | More than 2 connection errors in 2 minutes | 1 min |
| Excessive restarts | One container restarts more than twice in 10 minutes | 1 min |
| Rollout stuck | An app Pod is not ready while others still work | 3 min |

Alerts go to a small webhook receiver that prints them:
`kubectl -n monitoring logs deploy/alert-receiver`
