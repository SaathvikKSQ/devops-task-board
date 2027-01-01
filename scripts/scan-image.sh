#!/usr/bin/env bash
# Scan a local Docker image with Trivy. CI and local runs share this file.
# Threshold: any HIGH or CRITICAL vulnerability, or an embedded secret, fails.
set -euo pipefail

image="${1:?usage: scripts/scan-image.sh IMAGE}"
# aquasec/trivy:0.77.0
trivy="aquasec/trivy@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36"

# Pass the image as a file, so Trivy does not need the Docker socket.
workdir="$(mktemp -d)"
trap 'rm -rf "$workdir"' EXIT
docker save "$image" -o "$workdir/image.tar"
chmod 755 "$workdir" && chmod 644 "$workdir/image.tar"

docker run --rm \
  -v "$workdir:/scan:ro" \
  -v trivy-cache:/root/.cache \
  "$trivy" image --input /scan/image.tar \
  --scanners vuln,secret --severity HIGH,CRITICAL --exit-code 1 --no-progress
