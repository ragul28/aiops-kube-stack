#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
: "${EKS_CLUSTER:?}" "${AWS_REGION:?}" "${EXPECTED_ACCOUNT:?}"
export AWS_PROFILE="${DEPLOY_PROFILE:-sandbox}"
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
export KUBECONFIG="$tmp/config"
export EXPECTED_CONTEXT="arn:aws:eks:$AWS_REGION:$EXPECTED_ACCOUNT:cluster/$EKS_CLUSTER"
aws --profile "$AWS_PROFILE" eks update-kubeconfig --region "$AWS_REGION" --name "$EKS_CLUSTER" --kubeconfig "$KUBECONFIG"
[[ "$(kubectl config current-context)" == "$EXPECTED_CONTEXT" ]] || exit 1
IMAGE=$(bash scripts/publish.sh)
export IMAGE
bash scripts/deploy.sh
