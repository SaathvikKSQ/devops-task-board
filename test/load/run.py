"""Run the k6 test and record who used the CPU meanwhile.

Usage: python test/load/run.py NAME [VUS] [DURATION]
Writes NAME-k6.txt (raw k6 output) and NAME.json (numbers) to docs/evidence/phase-5/.
Runs on the K3s server itself: it reads CPU counters from /sys/fs/cgroup.
"""

import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

K6 = (
    "grafana/k6:2.4.0@sha256:"
    "d41bb79cd8de5a7ad619b53570e3712633e8bff0937010a5c6c57a4747e7a276"
)
ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "docs/evidence/phase-5"
CGROUP = Path("/sys/fs/cgroup")
SQL = (
    "select (select count(*) from pg_stat_activity where datname = 'taskboard'), "
    "(select count(*) from pg_stat_activity "
    "where datname = 'taskboard' and state = 'active'), "
    "(select xact_commit from pg_stat_database where datname = 'taskboard')"
)


def run(*args):
    return subprocess.run(
        args, capture_output=True, text=True, check=True
    ).stdout.strip()


def pods(namespace, app):
    items = json.loads(
        run(
            "kubectl",
            "-n",
            namespace,
            "get",
            "pods",
            "-o",
            "json",
            "-l",
            f"app.kubernetes.io/name={app}",
        )
    )["items"]
    return {
        p["metadata"]["name"]: p["metadata"]["uid"].replace("-", "_")
        for p in items
        if not p["metadata"].get("deletionTimestamp")
    }


def cgroup_of(uid):
    return next(CGROUP.glob(f"kubepods.slice/**/*pod{uid}.slice"))


def cpu(path):
    stats = dict(line.split() for line in (path / "cpu.stat").read_text().splitlines())
    # Throttling is counted per container, so look one level down.
    throttled = periods = 0
    for child in path.glob("*.scope/cpu.stat"):
        values = dict(line.split() for line in child.read_text().splitlines())
        throttled += int(values.get("nr_throttled", 0))
        periods += int(values.get("nr_periods", 0))
    return int(stats["usage_usec"]) / 1e6, throttled, periods


def server_cpu():
    fields = [int(x) for x in Path("/proc/stat").read_text().split("\n")[0].split()[1:]]
    return (sum(fields) - fields[3] - fields[4]) / os.sysconf("SC_CLK_TCK")


def database():
    row = run(
        "kubectl",
        "-n",
        "task-board",
        "exec",
        "postgres-0",
        "--",
        "psql",
        "-U",
        "postgres",
        "-AtF",
        " ",
        "-c",
        SQL,
    )
    return [int(x) for x in row.split()]


def main():
    name = sys.argv[1]
    vus = sys.argv[2] if len(sys.argv) > 2 else "10"
    duration = sys.argv[3] if len(sys.argv) > 3 else "60s"
    app = {n: cgroup_of(u) for n, u in pods("task-board", "task-board").items()}
    others = {
        "postgres": cgroup_of(pods("task-board", "postgres")["postgres-0"]),
        "ingress": cgroup_of(next(iter(pods("kube-system", "traefik").values()))),
    }
    groups = app | others
    OUT.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        os.chmod(tmp, 0o777)  # the k6 image runs as another user
        commits = database()[2]
        before = {n: cpu(p) for n, p in groups.items()}
        server, start = server_cpu(), time.monotonic()
        with open(OUT / f"{name}-k6.txt", "w") as raw:
            k6 = subprocess.Popen(
                [
                    "docker",
                    "run",
                    "--rm",
                    "-i",
                    "--name",
                    "k6-load",
                    "--network",
                    "host",
                    "-v",
                    f"{tmp}:/out",
                    "-e",
                    f"VUS={vus}",
                    "-e",
                    f"DURATION={duration}",
                    "-e",
                    "BASE_URL=http://localhost:30080",
                    K6,
                    "run",
                    "--quiet",
                    "--no-color",
                    "--summary-export=/out/summary.json",
                    "-",
                ],
                stdin=open(ROOT / "test/load/tasks.js"),
                stdout=raw,
                stderr=subprocess.STDOUT,
            )
            connections, active, memory, k6_cpu = [], [], {n: 0 for n in groups}, 0
            k6_group = None
            while k6.poll() is None:
                if k6_group is None:
                    cid = subprocess.run(
                        ["docker", "inspect", "-f", "{{.Id}}", "k6-load"],
                        capture_output=True,
                        text=True,
                    ).stdout.strip()
                    k6_group = (
                        CGROUP / f"system.slice/docker-{cid}.scope" if cid else None
                    )
                try:
                    k6_cpu = cpu(k6_group)[0] if k6_group else 0
                except FileNotFoundError:
                    pass  # not started yet, or just finished
                if len(connections) < (time.monotonic() - start) / 5:
                    total, busy, _ = database()
                    connections.append(total)
                    active.append(busy)
                for n, p in groups.items():
                    memory[n] = max(memory[n], int((p / "memory.current").read_text()))
                time.sleep(0.5)
        seconds = time.monotonic() - start
        server = server_cpu() - server
        after = {n: cpu(p) for n, p in groups.items()}
        commits = database()[2] - commits
        summary = json.loads(Path(tmp, "summary.json").read_text())["metrics"]

    # Starting the k6 container takes a few seconds in which the app is idle.
    test_seconds = summary["http_reqs"]["count"] / summary["http_reqs"]["rate"]

    def used(n):
        return (after[n][0] - before[n][0]) / test_seconds

    def throttled(names):
        periods = sum(after[n][2] - before[n][2] for n in names)
        return (
            round(100 * sum(after[n][1] - before[n][1] for n in names) / periods)
            if periods
            else 0
        )

    def latency(metric):
        m = summary[metric]
        return {"avg": round(m["avg"], 1), "p95": round(m["p(95)"], 1)}

    result = {
        "name": name,
        "replicas": len(app),
        "virtual_users": int(vus),
        "duration": duration,
        "k6_exit_code": k6.returncode,
        "requests_per_second": round(summary["http_reqs"]["rate"], 1),
        "error_percent": round(100 * summary["http_req_failed"]["value"], 3),
        "latency_ms": {"all": latency("http_req_duration")}
        | {
            op: latency(f"http_req_duration{{name:{op}}}")
            for op in ("list", "create", "complete", "delete")
        },
        "cpu_cores": {
            "app_total": round(sum(used(n) for n in app), 3),
            "app_per_pod": {n: round(used(n), 3) for n in app},
            "postgres": round(used("postgres"), 3),
            "ingress": round(used("ingress"), 3),
            "k6": round(k6_cpu / test_seconds, 3),
            "whole_server": round(server / seconds, 3),
        },
        "cpu_throttled_percent": {
            "app": throttled(app),
            "postgres": throttled(["postgres"]),
        },
        "memory_max_mib": {n: round(b / 2**20) for n, b in memory.items()},
        "database": {
            "connections_max": max(connections),
            "active_max": max(active),
            "transactions_per_second": round(commits / test_seconds, 1),
        },
    }
    (OUT / f"{name}.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
