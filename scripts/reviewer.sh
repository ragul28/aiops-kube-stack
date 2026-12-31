#!/usr/bin/env bash
set -euo pipefail
umask 077
export AWS_PROFILE="${DEPLOY_PROFILE:-sandbox-admin}"
dir="${STATE_DIR:-$HOME/.local/state/${CLUSTER_NAME:-sentinelops}}"
export KUBECONFIG="$dir/kube"
region="${AWS_REGION:-us-west-2}"
account=$(aws sts get-caller-identity --region "$region" --query Account --output text)
[[ "$(kubectl config current-context)" == "arn:aws:eks:${region}:${account}:cluster/${CLUSTER_NAME:-sentinelops}" ]] || exit 1
if [[ ${1:-} == init ]] && [[ -z $(kubectl -n sentinel get secret reviewer --ignore-not-found -o name) ]]; then
  python3 -c 'import secrets,sys;sys.stdout.write(secrets.token_urlsafe(36))' |
    kubectl -n sentinel create secret generic reviewer --from-file=password=/dev/stdin
fi
tmp=$(mktemp "$dir/access.XXXXXX")
kubectl -n sentinel get secret reviewer -o 'jsonpath={.data.password}' | base64 -d > "$tmp"
test "$(wc -c < "$tmp")" -ge 32
mv "$tmp" "$dir/reviewer-password"
if [[ ${1:-} == copy ]]; then pbcopy < "$dir/reviewer-password"; fi
