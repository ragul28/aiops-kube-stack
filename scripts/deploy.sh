#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${EXPECTED_CONTEXT:?set the intended Kubernetes context}" "${IMAGE:?set the published image digest reference}"
[[ "$(kubectl config current-context)" == "$EXPECTED_CONTEXT" ]] || { echo 'Context mismatch' >&2; exit 1; }
[[ "$IMAGE" =~ ^[a-zA-Z0-9./_:-]+@sha256:[0-9a-f]{64}$ ]] || { echo 'Invalid image digest reference' >&2; exit 1; }
helm upgrade --install demand ./chart --kube-context "$EXPECTED_CONTEXT" -n demo --create-namespace \
  --set-string image="$IMAGE" --wait --timeout 5m
kubectl --context "$EXPECTED_CONTEXT" -n demo rollout status deployment/demand --timeout=2m
kubectl --context "$EXPECTED_CONTEXT" -n demo exec -i deployment/demand -- python - <<'PY'
import json
from urllib.request import urlopen

with urlopen("http://demand/health", timeout=5) as response:
    model = json.load(response)["model"]
with urlopen("http://demand/predict", data=b'{"rps":100}', timeout=5) as response:
    result = json.load(response)
if result != {"workers": 7, "model": model}:
    raise SystemExit(f"Unexpected prediction: {result}")
print(result)
PY
