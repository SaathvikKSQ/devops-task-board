#!/usr/bin/env bash
# Install Prometheus, Grafana, Loki, Alloy and the alert receiver, and show free
# memory before and after each one. Safe to run again, for example after changing a
# dashboard or an alert.
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"
ns=monitoring

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT

memory() {
  echo "MEMORY $1: $(free -m | awk '/^Mem:/ {print $7 " MB available of " $2 " MB"}')"
}

# install NAME URL SHA256 VALUES [extra helm options]
install() {
  local name=$1 url=$2 sha=$3 values=$4
  shift 4
  curl -fsSL -o "$workdir/$name.tgz" "$url"
  echo "$sha  $workdir/$name.tgz" | sha256sum --check --quiet
  memory "before $name"
  helm upgrade --install "$name" "$workdir/$name.tgz" --namespace "$ns" \
    --values "$values" --wait --timeout 5m "$@" >/dev/null
  sleep 20 # let memory use settle
  memory "after $name"
}

kubectl get namespace "$ns" >/dev/null 2>&1 || kubectl create namespace "$ns"
# Alloy gets permission to read logs in this namespace, so it must exist first.
kubectl get namespace task-board >/dev/null 2>&1 || kubectl create namespace task-board

# The Grafana password exists only in the cluster.
if ! kubectl -n "$ns" get secret grafana-admin >/dev/null 2>&1; then
  kubectl create -f - <<YAML
apiVersion: v1
kind: Secret
metadata: {name: grafana-admin, namespace: $ns}
stringData:
  admin-user: admin
  admin-password: "$(openssl rand -hex 16)"
YAML
fi

memory "before alert-receiver"
kubectl apply -k monitoring
kubectl -n "$ns" rollout status deployment/alert-receiver --timeout=90s
memory "after alert-receiver"

# Grafana reads alerts only when it starts. The hash restarts it when files change.
config_hash="$(cat monitoring/dashboards/* monitoring/alerts/* | sha256sum | cut -c1-16)"

install monitoring \
  https://github.com/prometheus-community/helm-charts/releases/download/kube-prometheus-stack-97.3.1/kube-prometheus-stack-97.3.1.tgz \
  4a263e4d73f1111a6a52ef2c96961f579726e518fec48e93c9472c760a1dce30 \
  monitoring/values-prometheus.yaml \
  --set-string "grafana.podAnnotations.config-hash=$config_hash"

install loki \
  https://github.com/grafana-community/helm-charts/releases/download/loki-22.8.4/loki-22.8.4.tgz \
  8db173b87a03755b5c0da88c42006e5524723be2587b403caee9d57b355d36b7 \
  monitoring/values-loki.yaml

install alloy \
  https://github.com/grafana/helm-charts/releases/download/alloy-1.17.0/alloy-1.17.0.tgz \
  e2af4b49a3daac2ef6710c3ee77ea05bee785aa994964b808648a16a90c0147b \
  monitoring/values-alloy.yaml

kubectl -n "$ns" get pods
