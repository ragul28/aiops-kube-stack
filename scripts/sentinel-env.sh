#!/usr/bin/env bash
# Source from the repository root in Bash. Never put credentials here.
: "${EXPECTED_ACCOUNT:?set the expected AWS account number}"
: "${OPERATOR_CIDR:?set your public IPv4 /32}"
umask 077
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE="${DEPLOY_PROFILE:-sandbox-admin}"
export AWS_REGION="${AWS_REGION:-us-west-2}"
export TF_VAR_region="$AWS_REGION" TF_VAR_account="$EXPECTED_ACCOUNT"
export TF_VAR_sentinel=true TF_VAR_name="${CLUSTER_NAME:-sentinelops}" TF_VAR_operator_cidr="$OPERATOR_CIDR"
export STATE_DIR="${STATE_DIR:-$HOME/.local/state/$TF_VAR_name}"
mkdir -p "$STATE_DIR"
export KUBECONFIG="$STATE_DIR/kube" TF_VAR_kubeconfig="$STATE_DIR/kube"
export TF_VAR_context="arn:aws:eks:${AWS_REGION}:${EXPECTED_ACCOUNT}:cluster/$TF_VAR_name"
if [[ "$(aws sts get-caller-identity --query Account --output text)" != "$EXPECTED_ACCOUNT" ]]; then
  echo 'AWS identity mismatch' >&2
  return 1
fi

sentinel_delivery_identity() {
  local prefix
  prefix=$(gh api 'repos/{owner}/{repo}/actions/oidc/customization/sub' --jq .sub_claim_prefix) || return 1
  [[ "$prefix" == repo:* ]] || { echo 'Inspect GitHub OIDC subject configuration' >&2; return 1; }
  export TF_VAR_subject_prefix="$prefix"
}

sentinel_init() {
  bash scripts/sentinel-state.sh init "$@"
}

sentinel_connect() {
  local outputs settings
  outputs=$(terraform -chdir=infra/cluster output -json) || return 1
  settings=$(jq -ce --arg context "$TF_VAR_context" --arg region "$AWS_REGION" '
    select(.context.value==$context) |
    {registry:.url.value,region:$region,vector_bucket:.vector_bucket.value,
     vector_index:.vector_index.value,report_bucket:.report_bucket.value,
     model_bucket:.model_bucket.value,table:.table.value}
    | select(all(.[]; type=="string" and length>0))' <<<"$outputs") || return 1
  export TF_VAR_settings="$settings"
  export TF_VAR_karpenter_interruption_queue="$(jq -r '.karpenter_interruption_queue.value // ""' <<<"$outputs")"
  export TF_VAR_karpenter_instance_profile="$(jq -r '.karpenter_instance_profile.value // ""' <<<"$outputs")"
  aws eks update-kubeconfig --name "$TF_VAR_name" --kubeconfig "$KUBECONFIG" || return 1
  [[ "$(kubectl config current-context)" == "$TF_VAR_context" ]]
}

sentinel_publish_setup() {
  local role
  role=$(terraform -chdir=infra/delivery output -raw publisher) || return 1
  [[ "$role" == "arn:aws:iam::${EXPECTED_ACCOUNT}:role/"* ]] || return 1
  gh variable set SENTINEL_ROLE --body "$role" || return 1
  gh variable set SENTINEL_REGION --body "$AWS_REGION" || return 1
  gh variable set SENTINEL_REPOSITORY --body "$TF_VAR_name"
}
