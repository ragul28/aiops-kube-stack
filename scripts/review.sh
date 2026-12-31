#!/usr/bin/env bash
# Only expose the private demo on the operator's loopback interface.
set -euo pipefail
export AWS_PROFILE="${DEPLOY_PROFILE:-sandbox-admin}"
export KUBECONFIG="${STATE_DIR:-$HOME/.local/state/${CLUSTER_NAME:-sentinelops}}/kube"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
account=$(aws sts get-caller-identity --query Account --output text --region "${AWS_REGION:-us-west-2}")
context="arn:aws:eks:${AWS_REGION:-us-west-2}:${account}:cluster/${CLUSTER_NAME:-sentinelops}"
[[ "$(kubectl config current-context)" == "$context" ]] || { echo "Unexpected context" >&2; exit 1; }
exec kubectl --context "$context" -n sentinel port-forward --address 127.0.0.1 svc/sentinel "${PORT:-8787}:80"
