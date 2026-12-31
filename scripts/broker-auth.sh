#!/usr/bin/env bash
set -euo pipefail
umask 077

# Initialize or rotate the private API <-> Sandbox Broker bearer token outside Git and Terraform state.
cmd=${1:-init}
namespace=${SANDBOX_API_NAMESPACE:-sentinel}

case "$cmd" in
  init)
    if kubectl -n "$namespace" get secret sentinel-broker-auth >/dev/null 2>&1; then
      echo "Secret sentinel/sentinel-broker-auth already exists."
      exit 0
    fi
    token=$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')
    kubectl -n "$namespace" create secret generic sentinel-broker-auth --from-literal="token=${token}" >/dev/null
    echo "Created secret sentinel/sentinel-broker-auth."
    ;;
  rotate)
    token=$(python3 -c 'import secrets; print(secrets.token_urlsafe(36))')
    kubectl -n "$namespace" create secret generic sentinel-broker-auth --from-literal="token=${token}" \
      --dry-run=client -o yaml | kubectl apply -f - >/dev/null
    echo "Rotated secret sentinel/sentinel-broker-auth. Restart sentinel and sentinel-broker deployments."
    ;;
  *)
    echo "Usage: bash scripts/broker-auth.sh [init|rotate]" >&2
    exit 1
    ;;
esac
