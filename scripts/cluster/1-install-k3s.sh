#!/usr/bin/env bash
# Install a single-node K3s cluster. Safe to run again. Needs sudo.
set -euo pipefail

K3S_VERSION="v1.37.4+k3s1"
INSTALLER_SHA256="ed01f89fd977bf20ac1516bbebf8370bf3ddbaa55dac8aba610956a4c78cc00b"

sudo install -d -m 755 /etc/rancher/k3s
sudo install -d -m 700 /var/lib/rancher/k3s/server/manifests

# NodePorts answer on 127.0.0.1 only, so nothing is published to the internet.
# The cluster load balancer is off because we do not need it.
sudo tee /etc/rancher/k3s/config.yaml >/dev/null <<'YAML'
write-kubeconfig-mode: "0600"
secrets-encryption: true
disable:
  - servicelb
kube-proxy-arg:
  - proxy-mode=iptables
  - nodeport-addresses=127.0.0.0/8
YAML

# Traefik is the Ingress controller that ships with K3s. Open it on port 30080.
sudo tee /var/lib/rancher/k3s/server/manifests/traefik-config.yaml >/dev/null <<'YAML'
apiVersion: helm.cattle.io/v1
kind: HelmChartConfig
metadata:
  name: traefik
  namespace: kube-system
spec:
  valuesContent: |-
    service:
      type: NodePort
    ports:
      web:
        nodePort: 30080
    # Report an address on each Ingress. Argo CD needs it to call the app healthy.
    providers:
      kubernetesIngress:
        publishedService:
          enabled: false
    additionalArguments:
      - --providers.kubernetesingress.ingressendpoint.ip=127.0.0.1
    resources:
      requests:
        cpu: 50m
        memory: 64Mi
      limits:
        memory: 256Mi
YAML

# Use the installer from the release tag and check it before running it.
# The installer itself checks the K3s binary's checksum.
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
curl -fsSL -o "$workdir/install.sh" \
  "https://raw.githubusercontent.com/k3s-io/k3s/${K3S_VERSION/+/%2B}/install.sh"
echo "$INSTALLER_SHA256  $workdir/install.sh" | sha256sum --check
INSTALL_K3S_VERSION="$K3S_VERSION" sh "$workdir/install.sh"

# Let the current user run kubectl without sudo.
install -d -m 700 "$HOME/.kube"
if [ -f "$HOME/.kube/config" ] && ! sudo cmp -s /etc/rancher/k3s/k3s.yaml "$HOME/.kube/config"; then
  cp "$HOME/.kube/config" "$HOME/.kube/config.backup"
fi
sudo cat /etc/rancher/k3s/k3s.yaml > "$HOME/.kube/config"
chmod 600 "$HOME/.kube/config"
export KUBECONFIG="$HOME/.kube/config"
# K3s kubectl ignores ~/.kube/config unless this is set.
line='export KUBECONFIG="$HOME/.kube/config"'
grep -qxF "$line" "$HOME/.bashrc" || echo "$line" >> "$HOME/.bashrc"

echo "Waiting for the cluster..."
timeout 180 sh -c 'until kubectl get nodes 2>/dev/null | grep -q " Ready"; do sleep 2; done'
timeout 240 sh -c 'until kubectl -n kube-system get deployment traefik >/dev/null 2>&1; do sleep 2; done'
kubectl -n kube-system rollout status deployment --timeout=180s
kubectl get nodes
