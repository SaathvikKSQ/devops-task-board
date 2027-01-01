# The state problem (Tasks 3.1 and 3.2)

**In short:** the app keeps tasks in the memory of its own process. Restarting it erases
them, and running several copies gives every copy a different list.

Both experiments ran on the K3s cluster on 2027-01-01. Replica counts were changed by
committing to the `gitops` branch, because Argo CD undoes manual scaling.

## 3.1 Tasks vanish after a restart

With one replica, we created five tasks and ran
`kubectl rollout restart deployment/task-board -n task-board`.

| | Tasks in the list |
|---|---|
| Before the restart | 8 (3 built-in + our 5) |
| After the restart | 3 (built-in only) |

Full output: [`01-tasks-lost-after-restart.txt`](evidence/phase-3/01-tasks-lost-after-restart.txt)

### Where were the tasks stored?

In a Python list called `TASKS` in `devops-task-board/app.py`. It exists only in the
memory of the running process. Nothing is written to a disk or a database.

### Why does a restart lose them?

A restart does not pause and resume a Pod. Kubernetes starts a **new** Pod and deletes the
old one. The old process ends and its memory is freed. The new process runs `app.py` from
the top, which fills the list with the three built-in tasks.

The same happens on every release, crash, out-of-memory kill, eviction or server reboot.
The app reported no error, and Argo CD still showed "Healthy". The data loss is silent.

### Stateless and stateful services

| | Stateless | Stateful |
|---|---|---|
| Keeps data between requests? | No, or only in an outside store | Yes |
| Can any copy be replaced? | Yes, nothing is lost | Only if its data is kept safely elsewhere |
| How to scale | Add more copies | Needs shared storage or replication |
| Kubernetes object | Deployment | Usually a StatefulSet with a persistent volume |
| Example | A web front end | PostgreSQL |

Our app is **stateful but deployed as if it were stateless**. That is the defect.

## 3.2 Three replicas return different lists

With three fresh replicas, we created tasks A to F through the normal app address, then
asked each Pod for its list.

| Pod | Tasks it knows (besides the 3 built-in ones) |
|---|---|
| `...s48kn` | A, F |
| `...spfgw` | C, E |
| `...wr7jb` | B, D |

No Pod has all six. Asking the **same address** nine times gave three different answers,
depending on which Pod replied. A user sees tasks appear and disappear on refresh.

Full output: [`02-replicas-disagree.txt`](evidence/phase-3/02-replicas-disagree.txt)

### It also damages data

Each Pod counts its own ids, so tasks A, B and C **all received id 4**. We then sent
`DELETE /api/tasks/4` three times. Each request reached a different Pod and succeeded, so
one repeated action deleted three different tasks.

```text
Browser
   |
Ingress / Service
   |-----------|-----------|
 Pod s48kn   Pod spfgw   Pod wr7jb
 A(4) F(5)   C(4) E(5)   B(4) D(5)      (number = task id)
```

### Why doesn't the Kubernetes Service fix this?

A Service only decides **where to send** a request. It keeps a list of ready Pods and
passes each connection to one of them. It does not read the request, copy it to the other
Pods, or know that the app holds data. Each Pod is a separate process with separate
memory, and Kubernetes never synchronizes that memory.

### Would a workaround be enough?

| Idea | Why it is not enough |
|---|---|
| Run one replica | Tasks are still lost on every restart, and there is no spare Pod |
| Sticky sessions (each user stays on one Pod) | Users see different lists, and restarts still lose tasks |
| Save to a file in the Pod | The file is deleted with the Pod, and is not shared |

## What fixes it

Move the tasks out of the app into one shared, persistent store: **PostgreSQL with a
persistent volume** (Task 3.3). Every replica then reads the same list, the database hands
out unique ids, and app Pods can be restarted or scaled without losing anything.

## Repeat the experiment

1. On the `gitops` branch, set `replicas` in `task-board/deployment.yaml` to 1 or 3, then
   commit and push. Argo CD applies it in about a minute.
2. Wait about 10 seconds after new Pods are ready. The Ingress needs a moment to start
   using them, and testing too early sends everything to the old Pod.
3. Create tasks at `http://127.0.0.1:30080/api/tasks`.
4. Read one Pod directly, from the server:
   `curl http://<pod-ip>:8080/api/tasks` (IPs: `kubectl -n task-board get pods -o wide`).
