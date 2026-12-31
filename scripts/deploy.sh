#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${EXPECTED_CONTEXT:?set the intended Kubernetes context}" "${IMAGE:?set the published image digest reference}"
[[ "$(kubectl config current-context)" == "$EXPECTED_CONTEXT" ]] || { echo 'Context mismatch' >&2; exit 1; }
[[ "$IMAGE" =~ ^[a-zA-Z0-9./_:-]+@sha256:[0-9a-f]{64}$ ]] || { echo 'Invalid image digest reference' >&2; exit 1; }
helm upgrade --install demand ./chart --kube-context "$EXPECTED_CONTEXT" -n demo --create-namespace \
  --set-string image="$IMAGE" --wait --timeout 5m
bash scripts/verify.sh
