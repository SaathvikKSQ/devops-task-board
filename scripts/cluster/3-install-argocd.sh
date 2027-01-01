#!/usr/bin/env bash
# Install Argo CD and point it at the gitops branch. Safe to run again.
set -euo pipefail
cd "$(dirname "$0")/../.."
export KUBECONFIG="${KUBECONFIG:-$HOME/.kube/config}"

# The app's manifests contain a ServiceMonitor. Without this type, nothing is deployed.
if ! kubectl get crd servicemonitors.monitoring.coreos.com >/dev/null; then
  echo "Run scripts/cluster/5-install-monitoring.sh first." >&2
  exit 1
fi

CHART_VERSION="10.21.2" # Argo CD v3.6.7
CHART_SHA256="1ad015a37b4aae9baa6062b7f425e809d75508baae5174c55cbb99ab90517975"

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
curl -fsSL -o "$workdir/argo-cd.tgz" \
  "https://github.com/argoproj/argo-helm/releases/download/argo-cd-${CHART_VERSION}/argo-cd-${CHART_VERSION}.tgz"
echo "$CHART_SHA256  $workdir/argo-cd.tgz" | sha256sum --check

helm upgrade --install argocd "$workdir/argo-cd.tgz" \
  --namespace argocd --create-namespace \
  --values argocd/values.yaml \
  --wait --timeout 5m

kubectl apply -f argocd/application.yaml
kubectl -n argocd get pods
