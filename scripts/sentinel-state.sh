#!/usr/bin/env bash
set -euo pipefail

die() { printf '%s\n' "$*" >&2; exit 1; }

usage() {
  die 'Usage: bash scripts/sentinel-state.sh init [--new] [cluster|delivery|gitops] | migrate {cluster|delivery|gitops}'
}

mode=${1:-}
[[ -n "$mode" ]] || usage
shift
new=false
roots=(cluster delivery gitops)
case "$mode" in
  init) if [[ ${1:-} == --new ]]; then new=true; shift; fi ;;
  migrate) [[ $# == 1 ]] || usage ;;
  *) usage ;;
esac
[[ $# -le 1 ]] || usage
if [[ $# == 1 ]]; then
  case "$1" in cluster|delivery|gitops) roots=("$1") ;; *) usage ;; esac
fi

: "${EXPECTED_ACCOUNT:?source scripts/sentinel-env.sh first}"
: "${STATE_DIR:?source scripts/sentinel-env.sh first}"
: "${TF_STATE_BUCKET:?set the state bucket name}"
: "${AWS_REGION:?set the state bucket region}"
prefix=${TF_STATE_PREFIX:-${TF_VAR_name:-sentinelops}}
[[ "$EXPECTED_ACCOUNT" =~ ^[0-9]{12}$ ]] || die 'Invalid expected account.'
[[ "$prefix" =~ ^[a-z][a-z0-9-]{2,39}$ ]] || die 'Invalid state key prefix.'
[[ "$STATE_DIR" == /* ]] || die 'Use an absolute private STATE_DIR.'
[[ -z ${TF_DATA_DIR:-} && ${TF_WORKSPACE:-default} == default ]] ||
  die 'Unset TF_DATA_DIR and select the default Terraform workspace.'
unset TF_CLI_ARGS TF_CLI_ARGS_init
export TF_WORKSPACE=default AWS_PAGER=
umask 077

repo_dir=$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)
[[ "$(aws sts get-caller-identity --query Account --output text)" == "$EXPECTED_ACCOUNT" ]] ||
  die 'AWS identity mismatch.'

s3() {
  local operation=$1
  shift
  aws s3api "$operation" --region "$AWS_REGION" --bucket "$TF_STATE_BUCKET" \
    --expected-bucket-owner "$EXPECTED_ACCOUNT" "$@"
}

[[ "$(s3 get-bucket-versioning --query Status --output text)" == Enabled ]] ||
  die 'State bucket versioning must be enabled.'

state_filename() {
  case "$1" in
    cluster) printf '%s\n' aws.tfstate ;;
    *) printf '%s.tfstate\n' "$1" ;;
  esac
}

s3_init() {
  local directory=$1 key=$2
  shift 2
  terraform -chdir="$directory" init "$@" -lock-timeout=60s \
    -backend-config="bucket=$TF_STATE_BUCKET" -backend-config="key=$key" \
    -backend-config="region=$AWS_REGION" -backend-config="encrypt=true" \
    -backend-config="use_lockfile=true" -backend-config="allowed_account_ids=[\"$EXPECTED_ACCOUNT\"]"
}

require_unused_key() {
  local key=$1 history
  history=$(s3 list-object-versions --prefix "$key" --output json) ||
    die "Unable to check versions of $key."
  jq -e --arg key "$key" '
    [.Versions[]?, .DeleteMarkers[]?]
    | all(.Key != $key and (.Key != ($key + ".tflock") or .IsLatest != true or .Size == null))
  ' <<< "$history" >/dev/null ||
    die "State history or an active lock exists for $key. Inspect the destination before continuing."
}

require_remote_state() {
  local key=$1 metadata
  metadata=$(s3 head-object --key "$key" --output json) ||
    die "Unable to read $key. Verify the bucket or complete migration first."
  jq -e '.ContentLength > 0 and (.VersionId // "null") != "null" and .ServerSideEncryption == "AES256"' \
    <<< "$metadata" >/dev/null ||
    die "Expected nonempty, versioned SSE-S3 state at $key."
}

if [[ "$mode" == init ]]; then
  for root in "${roots[@]}"; do
    directory="$repo_dir/infra/$root"
    if [[ -s "$directory/.terraform/environment" && "$(cat "$directory/.terraform/environment")" != default ]]; then
      die "Select the default Terraform workspace for $root before proceeding."
    fi
    key="$prefix/$root.tfstate"
    if [[ "$new" == true ]]; then
      local_state="$STATE_DIR/$(state_filename "$root")"
      [[ ! -e "$local_state" && ! -e "$directory/terraform.tfstate" ]] ||
        die "Local state exists for $root. Use state migration for an existing deployment."
      metadata="$directory/.terraform/terraform.tfstate"
      if [[ -e "$metadata" ]]; then
        jq -e --arg bucket "$TF_STATE_BUCKET" --arg key "$key" '
          .backend.type == "s3" and .backend.config.bucket == $bucket and .backend.config.key == $key
        ' "$metadata" >/dev/null ||
          die "Backend metadata for $root points to another destination. Use a fresh checkout."
      fi
      require_unused_key "$key"
    else
      require_remote_state "$key"
    fi
  done
  for root in "${roots[@]}"; do
    s3_init "$repo_dir/infra/$root" "$prefix/$root.tfstate" -reconfigure -input=false -lockfile=readonly
  done
  exit 0
fi

root=$1
key="$prefix/$root.tfstate"
source_state="$STATE_DIR/$(state_filename "$root")"
[[ -s "$source_state" && -f "$source_state" ]] || die "No local state at $source_state."
jq -e '.version == 4 and (.lineage | type == "string" and length > 0)' "$source_state" >/dev/null ||
  die "Invalid state lineage in $source_state."
require_unused_key "$key"

backup=$(mktemp -d "$STATE_DIR/state-migration-$root.XXXXXXXX")
cp "$source_state" "$backup/source.tfstate"
mkdir "$backup/migration"
migration="$backup/migration"
cp "$backup/source.tfstate" "$migration/terraform.tfstate"
printf 'Backed up %s to %s\n' "$root" "$backup"
printf 'terraform {\n  backend "local" {}\n}\n' > "$migration/backend.tf"
terraform -chdir="$migration" init -input=false
printf 'terraform {\n  backend "s3" {}\n}\n' > "$migration/backend.tf"
s3_init "$migration" "$key" -migrate-state -input=true
require_remote_state "$key"
terraform -chdir="$migration" state pull > "$backup/remote.tfstate"
jq -e -s '
  length == 2 and ((.[0].lineage == .[1].lineage and .[1].serial >= .[0].serial) or (.[1].serial == 1 and (.[1].lineage|length)>0))
  and .[0].resources == .[1].resources and .[0].outputs == .[1].outputs
' "$backup/source.tfstate" "$backup/remote.tfstate" >/dev/null ||
  die "Remote state verification failed for $root. Keep $backup and inspect before proceeding."
printf 'Verified migrated %s state at %s. Keep the private migration backup.\n' "$root" "$key"
