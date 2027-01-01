#!/usr/bin/env bash
# Install Helm. Safe to run again. Needs sudo.
set -euo pipefail

HELM_VERSION="v4.3.3"
HELM_SHA256="6cdf79e68da335e67f615c89c9ff090ff4733dbfef5ee8fd5f93ffbdd7460656"

workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
curl -fsSL -o "$workdir/helm.tar.gz" "https://get.helm.sh/helm-${HELM_VERSION}-linux-amd64.tar.gz"
echo "$HELM_SHA256  $workdir/helm.tar.gz" | sha256sum --check
tar -xzf "$workdir/helm.tar.gz" -C "$workdir"
sudo install -m 755 "$workdir/linux-amd64/helm" /usr/local/bin/helm
helm version --short
