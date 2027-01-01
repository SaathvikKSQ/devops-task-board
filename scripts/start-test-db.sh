#!/usr/bin/env bash
# Start a throwaway PostgreSQL for tests, with a random password, and print its
# settings. Usage: export $(scripts/start-test-db.sh)
# Remove it with: docker rm -fv task-board-test-db
set -euo pipefail

# postgres:18.7-alpine, the same image the cluster runs
image="postgres@sha256:8b91ad9fee480dd9c050dd82285299bd6922db2a7cf19afb00fdb936ec561ce5"
name=task-board-test-db
port=55432
password="$(openssl rand -hex 24)"

docker rm -fv "$name" >/dev/null 2>&1 || true
POSTGRES_PASSWORD="$password" docker run -d --name "$name" \
  -p "127.0.0.1:$port:5432" \
  -e POSTGRES_PASSWORD -e POSTGRES_USER=taskboard -e POSTGRES_DB=taskboard \
  "$image" >/dev/null

# Use TCP: while it initializes, PostgreSQL answers only on its local socket.
for _ in $(seq 60); do
  if docker exec "$name" pg_isready -q -h 127.0.0.1 -U taskboard; then
    printf '%s\n' "DB_HOST=127.0.0.1" "DB_PORT=$port" "DB_NAME=taskboard" \
      "DB_USER=taskboard" "DB_PASSWORD=$password"
    exit 0
  fi
  sleep 0.5
done
echo "PostgreSQL did not start" >&2
docker logs "$name" >&2
exit 1
