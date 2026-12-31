# Deploy the hybrid sandbox

Run commands from the repository root in Bash with Terraform 1.14.4, AWS CLI v2, GitHub CLI, kubectl, Skopeo and Helm. The two Terraform roots manage the AWS infrastructure and Kubernetes releases separately. No eksctl installation is needed. GitHub Actions builds the image and runs mocked Terraform plans without cloud credentials. Only the operator applies changes.

Use a clean checkout of the successful main commit. Protect both local state files and saved plans as secrets. Run from one private, encrypted, unsynced workspace and retain state until cleanup completes. For shared use, migrate both local backends to separate encrypted, versioned S3 keys with locking before collaborating. Never commit state, plans, access tokens or kubeconfig.

## 1. Review the AWS plan

Confirm the account number independently. Substitute your public IPv4 address and expected account. Authenticate the sandbox-admin SSO session first. Use the same role throughout because EKS grants the creator cluster administration. The operator needs VPC, EKS, IAM role creation and passing, and ECR permissions.

```bash
set -euo pipefail
umask 077
unset AWS_ACCESS_KEY_ID AWS_SECRET_ACCESS_KEY AWS_SESSION_TOKEN
export AWS_PROFILE=sandbox-admin DEPLOY_PROFILE=sandbox-admin
export AWS_REGION=us-west-2 TF_VAR_region=us-west-2
export EXPECTED_ACCOUNT=123456789012 TF_VAR_operator_cidr=192.0.2.1/32
export TF_VAR_account="$EXPECTED_ACCOUNT" TF_VAR_gpu=true
test "$(aws sts get-caller-identity --query Account --output text)" = "$EXPECTED_ACCOUNT"
make check check-infra
terraform -chdir=infra/cluster init
terraform -chdir=infra/cluster plan -out=cluster.tfplan
```

Review the three subnets, internet gateway, routes, IAM roles, EKS 1.36 cluster and add-ons, managed nodes and immutable ECR repository. Nodes have public IPv4 addresses for outbound access. No SSH access or external load balancer is configured. The API allows the operator /32 and private access. The CPU node is a t3.medium. The GPU node uses an accelerated AL2023 image and Spot with g4dn.xlarge, g6.xlarge or g5.xlarge. Each requires four G/VT Spot vCPUs. Confirm offerings, quota and current usage in your region. Ohio is an alternative to Oregon. Never change regions in an existing state to perform failover.

EKS, EC2, disks, IPv4 addresses, data transfer and image storage can incur charges. Set TF_VAR_gpu=false before planning to omit Spot. If capacity fails, review a new plan with that setting in both roots and apply it to remove the failed group. The CPU group remains independent.

## 2. Provision and publish

After approving the saved plan, select a successful Actions run for the exact local commit. Check the image artifact has not expired. Publication uses a unique tag per run. Save the returned digest for repeat deployments and rollback.

```bash
terraform -chdir=infra/cluster apply cluster.tfplan
export EKS_CLUSTER="$(terraform -chdir=infra/cluster output -raw cluster)"
export REPOSITORY="$(terraform -chdir=infra/cluster output -raw repository)"
export EXPECTED_CONTEXT="$(terraform -chdir=infra/cluster output -raw context)"
export TF_VAR_context="$EXPECTED_CONTEXT"
export KUBECONFIG="$(mktemp -d)/config"
export TF_VAR_kubeconfig="$KUBECONFIG"
aws eks update-kubeconfig --name "$EKS_CLUSTER" --kubeconfig "$KUBECONFIG"
test "$(kubectl config current-context)" = "$EXPECTED_CONTEXT"
kubectl get nodes -L eks.amazonaws.com/capacityType,node.kubernetes.io/instance-type
export GH_REPO=ragul28/aiops-kube-stack
gh run list --branch main --commit "$(git rev-parse HEAD)" --workflow check.yml
export RUN_ID=123456789
IMAGE=$(bash scripts/publish.sh)
export TF_VAR_image="$IMAGE"
printf '%s\n' "$IMAGE"
```

## 3. Install and verify

```bash
terraform -chdir=infra/releases init
terraform -chdir=infra/releases plan -out=releases.tfplan
terraform -chdir=infra/releases apply releases.tfplan
bash scripts/verify.sh
if [[ "$TF_VAR_gpu" == true ]]; then bash scripts/gpu-check.sh; fi
```

The ClusterIP API must predict seven workers at 100 requests per second and return the health model ID. The API runs on CPU. The GPU check schedules a separate CUDA vector addition Job on a tainted Spot node and requires Test PASSED. It expires automatically. If the Job is pending, inspect node GPU allocations and NVIDIA plugin logs. Keep the plugin and application under Terraform ownership. To roll back, set TF_VAR_image to the previous digest and repeat the releases plan, apply and verification steps.

## 4. Tear down

Keep the same variables, profile and kubeconfig until teardown completes. Recreate kubeconfig if needed. Review both destroy plans interactively. ECR refuses deletion while images remain. Only remove exact demo digests that are no longer needed for rollback.

```bash
terraform -chdir=infra/releases destroy
aws ecr describe-images --repository-name "$REPOSITORY"
aws ecr batch-delete-image --repository-name "$REPOSITORY" --image-ids "imageDigest=${TF_VAR_image##*@}"
terraform -chdir=infra/cluster destroy
aws eks list-clusters
aws ecr describe-repositories --query 'repositories[].repositoryName'
```

Check that the two state lists are empty and no tagged compute or disks remain. If a run stops midway, keep state, inspect the failure, and retry from the same root. Never delete local state to solve a failed apply.
