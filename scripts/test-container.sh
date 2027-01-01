#!/usr/bin/env bash
# Test a built image against a real PostgreSQL: the API, a restart of the app, and a
# database outage. Needs pytest. Usage: scripts/test-container.sh IMAGE
set -euo pipefail
cd "$(dirname "$0")/.."

image="${1:?usage: scripts/test-container.sh IMAGE}"
app=task-board-test-app
db=task-board-test-db
network=task-board-test
export BASE_URL=http://127.0.0.1:18080

cleanup() {
  status=$?
  if [ "$status" -ne 0 ]; then
    echo "== FAILED. App log:"
    docker logs --tail 50 "$app" 2>&1 || true
  fi
  docker rm -fv "$app" "$db" >/dev/null 2>&1 || true
  docker network rm "$network" >/dev/null 2>&1 || true
}
trap cleanup EXIT

code() { curl -s -o /dev/null -m 10 -w '%{http_code}' "$BASE_URL$1" || true; }

# Wait up to 30 seconds for PATH to return CODE.
wait_for() {
  for _ in $(seq 60); do
    [ "$(code "$1")" = "$2" ] && { echo "$1 returns $2"; return; }
    sleep 0.5
  done
  echo "$1 did not return $2 (last: $(code "$1"))"
  return 1
}

settings="$(scripts/start-test-db.sh)"
DB_PASSWORD="$(sed -n 's/^DB_PASSWORD=//p' <<<"$settings")"
export DB_PASSWORD
docker network create "$network" >/dev/null
docker network connect "$network" "$db"

# The same restrictions as in Kubernetes.
docker run -d --name "$app" --network "$network" -p 127.0.0.1:18080:8080 \
  --read-only --cap-drop ALL --security-opt no-new-privileges \
  -e DB_HOST="$db" -e DB_NAME=taskboard -e DB_USER=taskboard -e DB_PASSWORD \
  "$image" >/dev/null

echo "== API tests"
wait_for /readyz 200
pytest -v test/api

echo "== Tasks survive an app restart"
curl -fsS -X POST -d '{"title":"Survives a restart"}' "$BASE_URL/api/tasks"; echo
docker restart "$app" >/dev/null
wait_for /readyz 200
curl -fsS "$BASE_URL/api/tasks" | grep -q "Survives a restart"
echo "The task is still there"

echo "== Database outage: not ready, but still alive"
docker stop "$db" >/dev/null
wait_for /readyz 503
wait_for /healthcheck 200
wait_for /api/tasks 503
curl -s "$BASE_URL/api/tasks"; echo

echo "== Recovery without restarting the app"
docker start "$db" >/dev/null
wait_for /readyz 200
curl -fsS "$BASE_URL/api/tasks" | grep -q "Survives a restart"
[ "$(docker inspect -f '{{.RestartCount}} {{.State.Running}}' "$app")" = "0 true" ]
echo "== Every log line is JSON, including startup and shutdown"
docker stop "$app" >/dev/null
docker logs "$app" 2>&1 | python3 -c '
import json, sys
events = {json.loads(line)["event"] for line in sys.stdin}
print("events:", ", ".join(sorted(events)))
missing = {"startup", "shutdown", "http_request", "task_create", "database_unavailable"} - events
sys.exit(f"missing: {missing}" if missing else 0)'
echo "ALL CONTAINER TESTS PASSED"
