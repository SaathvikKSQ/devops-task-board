#!/usr/bin/env bash
# Generate the database passwords and store them only in the cluster, as a Secret.
# They are never printed or written to disk here. Safe to run again: an existing
# Secret is kept, because PostgreSQL would not accept a new password.
set -euo pipefail
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"

namespace=task-board
secret=task-board-db

kubectl get namespace "$namespace" >/dev/null 2>&1 || kubectl create namespace "$namespace"

if kubectl -n "$namespace" get secret "$secret" >/dev/null 2>&1; then
  echo "Secret $secret already exists. Keeping it."
  exit 0
fi

# admin-password: PostgreSQL superuser. app-password: the app's limited user.
# Passed through stdin, so the passwords do not show up in the process list.
kubectl create -f - <<YAML
apiVersion: v1
kind: Secret
metadata:
  name: $secret
  namespace: $namespace
type: Opaque
stringData:
  admin-password: "$(openssl rand -hex 24)"
  app-password: "$(openssl rand -hex 24)"
YAML
