# SentinelOps Terraform state

SentinelOps keeps the cluster, delivery and GitOps state in three separate objects in a private, versioned S3 bucket. Each Terraform root uses its own S3 lockfile. The bucket uses SSE-S3, requires TLS, disables ACLs and blocks public access. The [Terraform S3 backend reference](https://developer.hashicorp.com/terraform/language/backend/s3) describes the state and lock permissions.

Use one prefix per deployment in the expected account and region. The default prefix is the cluster name. Keep the bootstrap state, local migration backups, plans and kubeconfig on an encrypted disk outside the checkout and any synced directory. Restrict access to the state directory and bucket. Use separate authorization for bucket administration and routine Terraform operations when sharing access.

Backend operators need `s3:GetBucketVersioning` and `s3:ListBucket` on the bucket, `s3:GetObject` and `s3:PutObject` on the deployment state keys, and `s3:GetObject`, `s3:PutObject` and `s3:DeleteObject` on the corresponding `.tflock` keys. Migration and fresh initialization also need `s3:ListBucketVersions`. Grant recovery operators `s3:GetObjectVersion` for the required keys. Scope grants to the named bucket and deployment prefix. Review the CI publisher role separately from state access.

## Bootstrap the bucket

From the repository root with Terraform 1.14.4, Bash, AWS CLI v2 and jq, authenticate to the intended AWS account. Use the existing SentinelOps directory for migration. For a fresh deployment pick a new directory and a globally unique bucket name. Review and explicitly approve the bucket plan.

```bash
set -euo pipefail
export EXPECTED_ACCOUNT=123456789012 OPERATOR_CIDR=192.0.2.1/32
export AWS_REGION=us-west-2 DEPLOY_PROFILE=sandbox-admin
export TF_STATE_BUCKET=sentinelops-state-example
source scripts/sentinel-env.sh
export TF_VAR_bucket="$TF_STATE_BUCKET"

terraform -chdir=infra/state init -reconfigure -lockfile=readonly \
  -backend-config="path=$STATE_DIR/bootstrap.tfstate"
terraform -chdir=infra/state plan -out="$STATE_DIR/bootstrap.tfplan"
terraform -chdir=infra/state show "$STATE_DIR/bootstrap.tfplan"
terraform -chdir=infra/state apply "$STATE_DIR/bootstrap.tfplan"
```

Retain a protected backup of `bootstrap.tfstate`. The bucket's Terraform lifecycle blocks destruction and the bucket retains previous state versions. Wait at least 15 minutes after enabling versioning for the first time before writing state. [S3 versioning guidance](https://docs.aws.amazon.com/AmazonS3/latest/userguide/manage-versioning-examples.html)

## Migrate an existing deployment

Pause all Terraform users and automation for the deployment, including runs on the old local backend. Wait for in-flight operations to finish and discard old saved plans before resuming. Confirm the expected account, cluster name, bucket, prefix and `STATE_DIR`. Migrate the default workspace. Each operation backs up the original local file and uses that backup as the source in a separate migration directory. The script requires an unused destination without a current lock. Review the Terraform prompt and confirm that it describes copying local state to an empty S3 backend.

```bash
bash scripts/sentinel-state.sh migrate cluster
bash scripts/sentinel-state.sh migrate delivery
bash scripts/sentinel-state.sh migrate gitops
sentinel_init
```

The script compares each remote state's lineage, serial, resources and outputs with the backup. Keep all three migration directories. If a run is interrupted, inspect the destination and backup before retrying or resuming. A key that already has state history requires manual verification. To resume an interrupted verification, use `sentinel_init cluster`, `sentinel_init delivery` or `sentinel_init gitops` for the affected root, then pull its state to a private file and repeat the comparison before continuing.

Run `sentinel_connect` and `sentinel_delivery_identity` to set deployment inputs. Compare each root's resource addresses against those in its backup. Review a fresh `terraform plan -refresh-only -lock-timeout=60s` for each root before resuming regular operations. A clean backend migration should produce the original resource addresses and outputs. Terraform may initialize a fresh destination with a new lineage at serial 1. The migration script accepts this only with identical resources and outputs. Review a separate normal plan for infrastructure changes.

For a fresh deployment after bootstrap, use `sentinel_init --new` in a clean checkout. This requires unused keys. If setup stops after some roots write state, initialize each existing root with `sentinel_init ROOT` and each unused root with `sentinel_init --new ROOT`. Subsequent regular initialization requires existing state keys.

## Drill locking and recovery

Run the drill only against a fresh disposable key in a prefix reserved for drills. Obtain authorization for S3 writes. These commands use a Terraform resource stored entirely in state and no provider-managed infrastructure. Keep the work directory private. Begin from the repository root with the same authenticated environment used for bootstrap.

```bash
drill_dir=$(mktemp -d "$STATE_DIR/state-drill.XXXXXXXX")
drill_key="recovery-drills/$(basename "$drill_dir").tfstate"
cat > "$drill_dir/main.tf" <<'HCL'
terraform {
  backend "s3" {}
}
variable "value" {
  type = string
}
resource "terraform_data" "drill" {
  input = var.value
}
output "value" {
  value = terraform_data.drill.output
}
HCL
terraform -chdir="$drill_dir" init \
  -backend-config="bucket=$TF_STATE_BUCKET" -backend-config="key=$drill_key" \
  -backend-config="region=$AWS_REGION" -backend-config="encrypt=true" \
  -backend-config="use_lockfile=true" \
  -backend-config="allowed_account_ids=[\"$EXPECTED_ACCOUNT\"]"
terraform -chdir="$drill_dir" apply -var=value=first -auto-approve

version=$(aws s3api head-object --bucket "$TF_STATE_BUCKET" --key "$drill_key" \
  --expected-bucket-owner "$EXPECTED_ACCOUNT" --query VersionId --output text)
test -n "$version" && test "$version" != None && test "$version" != null
terraform -chdir="$drill_dir" apply -var=value=second -auto-approve
test "$(terraform -chdir="$drill_dir" output -raw value)" = second
```

At the interactive prompt from `terraform -chdir="$drill_dir" apply -var=value=lock-check`, leave the apply waiting. Run `terraform -chdir="$drill_dir" plan -var=value=lock-check -lock-timeout=1s` from another terminal against the same drill directory. Verify the second command reports an S3 state lock error. Answer `no` at the first terminal and verify a new plan can acquire the lock.

With both drill operators stopped, restore the first version as the current drill object. The second version remains available in S3 version history.

```bash
encoded_version=$(jq -rn --arg version "$version" '$version | @uri')
aws s3api copy-object --bucket "$TF_STATE_BUCKET" --key "$drill_key" \
  --expected-bucket-owner "$EXPECTED_ACCOUNT" \
  --expected-source-bucket-owner "$EXPECTED_ACCOUNT" \
  --copy-source "$TF_STATE_BUCKET/$drill_key?versionId=$encoded_version" \
  --server-side-encryption AES256
test "$(terraform -chdir="$drill_dir" output -raw value)" = first
terraform -chdir="$drill_dir" plan -var=value=first -detailed-exitcode
```

Record the lock result, recovery version ID and no-change plan result in the operator log. Leave the drill state and versions for audit or clean up the drill key under the site's retention policy.

For live recovery, stop all Terraform writers, verify bucket ownership and the exact key, and inspect its current and historical version IDs. Download both current and candidate versions to private files where available. Compare lineage, serial and resources, and reconcile intervening infrastructure changes before authorizing a restore. Restoring an old object changes Terraform's record of ownership and cannot undo an infrastructure change. Use a refresh-only plan after recovery and review the normal plan before applying. Keep the bootstrap bucket and its versions during deployment teardown.
