#!/usr/bin/env bash
set -euo pipefail
: "${EXPECTED_CONTEXT:?set the EKS cluster ARN}"
[[ "$(kubectl config current-context)" == "$EXPECTED_CONTEXT" ]] || exit 1
k=(kubectl --context "$EXPECTED_CONTEXT" -n demo)
job=$("${k[@]}" create -o name -f - <<'YAML'
apiVersion: batch/v1
kind: Job
metadata:
  generateName: cuda-vector-add-
spec:
  backoffLimit: 0
  activeDeadlineSeconds: 240
  ttlSecondsAfterFinished: 600
  template:
    spec:
      restartPolicy: Never
      automountServiceAccountToken: false
      nodeSelector:
        eks.amazonaws.com/capacityType: SPOT
        eks.amazonaws.com/nodegroup: gpu
      tolerations:
        - key: nvidia.com/gpu
          operator: Exists
          effect: NoSchedule
      containers:
        - name: vector-add
          image: nvcr.io/nvidia/k8s/cuda-sample@sha256:7c7540bdf1f942d4fb6db97069fd6c289471b54ac29e3c7fcdf914cf77af7d41
          resources:
            limits:
              nvidia.com/gpu: 1
          securityContext:
            allowPrivilegeEscalation: false
            capabilities:
              drop: ["ALL"]
YAML
)
if ! "${k[@]}" wait --for=condition=complete --timeout=250s "$job"; then
  "${k[@]}" describe pods -l "job-name=${job#*/}"
  "${k[@]}" logs "$job" || true
  exit 1
fi
"${k[@]}" get pods -l "job-name=${job#*/}" -o wide
logs=$("${k[@]}" logs "$job")
printf '%s\n' "$logs"
grep -Fq 'Test PASSED' <<< "$logs"
