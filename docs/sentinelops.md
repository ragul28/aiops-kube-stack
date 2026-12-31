# SentinelOps on EKS

The private console presents five synthetic incidents in **Simulation** mode and read-only CloudWatch, EC2, EKS and DynamoDB telemetry from the live AWS sandbox cluster in **Live AWS** mode. Select a scenario, inspect the threshold and timeline, and choose **Run investigation**. The API embeds the evidence, queries S3 Vectors and asks Nemotron to call the analysis tool. A WebAssembly instance computes peak, mean and breaches with no host imports. The server validates the model response against supplied evidence and runbook identifiers. DynamoDB retains progress and S3 stores the completed evidence record. See the [architecture and UI design](architecture.md).

Use `bash scripts/review.sh` with the deployment profile and state directory to open the private port forward. Open [the console](http://127.0.0.1:8787/) while it runs. The API exposes liveness at /live and combined model and index readiness at /health. Use the reviewer account on loopback only. Run `bash scripts/reviewer.sh copy` on macOS and paste the password at the browser prompt.

## Ownership and data flow

| Owner | Resources |
| --- | --- |
| Terraform cluster root | Dedicated VPC, three public subnets, `$0/mo` S3 and DynamoDB VPC Gateway Endpoints, routes, IAM roles, EKS and add-ons, CPU and GPU pools, private ECR, S3 Vectors, models and reports buckets, DynamoDB and EKS Pod Identities (`sentinel`, `nemotron`, `karpenter`) |
| Terraform delivery root | GitHub OIDC trust for main, ECR publishing permissions scoped to one repository |
| Terraform GitOps root | NVIDIA device plugin, Flux controllers, Karpenter + pools, KServe `v0.21.0`, `cert-manager`, Envoy Gateway + AI Gateway, LeaderWorkerSet, minimal Prometheus + KEDA, namespace, restricted reconciliation role, Git source and synchronization policy |
| GitHub Actions | Build and test the application, publish the tested image with short-lived AWS access, commit its immutable digest to main |
| Flux | Reconcile the API (`SENTINEL_MAX_JOBS=4`), `LLMInferenceService/nemotron`, governance policies, service accounts and ClusterIP services from `gitops/sentinel`. Substitute deployment-specific resource names in memory. |

The GPU worker is a Karpenter-provisioned Spot `g6e.xlarge` (or `g6e.2xlarge`, with weighted On-Demand fallback once regional G/VT On-Demand quota is enabled) with one NVIDIA L40S 48 GB GPU. Inference is managed by KServe `v0.21.0` (`LLMInferenceService/nemotron`) behind a private `ClusterIP`-only Envoy Gateway (`1.8.1`, `sentinel-inference-gateway`) + Envoy AI Gateway (`v1.1.0`) and `llm-d` Endpoint Picker (`v0.10.0`) with prefix-cache/queue-aware routing and priority flow control (`sentinel-chat-high` vs `sentinel-investigation-standard`), autoscaled `1–2` by KEDA (`2.20.2`) + Prometheus (`83.4.0`) on `vllm:num_requests_waiting` and `vllm:kv_cache_usage_perc`. The model server streams pinned [Nemotron 3.5 Lightning NVFP4](https://huggingface.co/nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4) weights (`21.58 GB`) from the regional S3 models bucket over the S3 VPC Gateway Endpoint directly into GPU VRAM via `--load-format runai_streamer`, running CUDA Graphs (`PIECEWISE`), `--max-model-len 8192`, `--max-num-seqs 32`, `--gpu-memory-utilization 0.90`, and `--async-scheduling` (delivering `805 tok/s` on 1 GPU and `1,920.6 tok/s` across 2 GPUs). The CPU pool hosts the 0-CVE Chainguard Wolfi application container (`SENTINEL_MAX_JOBS=4`), retrieval, and coordination. The sandbox runs a fixed analytical kernel with 64 KiB of memory and a fuel limit. It exposes no filesystem, networking, shell or AWS credentials to model calls. The application uses a separate IAM role for its own storage. See the [API guide](sentinel-api.md).

## Hardening

Follow [remote state setup](state.md) before initialization. See [autoscaling](scaling.md) and [queue recovery](queue.md). Create the reviewer secret with `bash scripts/reviewer.sh init` immediately after the GitOps bootstrap creates the sentinel namespace. The API waits for this credential. Keep the private operator file outside the checkout. Rotate the secret and restart the API if it is disclosed. Use a secure identity proxy before allowing shared access.

## Reproduce from a clean checkout

Use Bash, Terraform 1.14.4, AWS CLI v2, gh, kubectl, Helm and jq. Authenticate the intended sandbox-admin SSO profile and repository. The region needs three standard availability zones, eight G/VT Spot vCPUs for two workers and available L40S capacity. Verify costs and quota before applying. This configuration runs continuously and incurs EKS, EC2, disk, IPv4, storage and network charges.

Keep state outside the checkout on an encrypted disk. The state directory, AWS account and operator IPv4 address below are examples. Substitute your own values and use the same directory for every apply and destroy. Run one Terraform operation at a time per root. Do not reuse a working directory initialized for the older demo.

```bash
set -euo pipefail
export EXPECTED_ACCOUNT=123456789012 OPERATOR_CIDR=192.0.2.1/32
export AWS_REGION=us-west-2 DEPLOY_PROFILE=sandbox-admin
source scripts/sentinel-env.sh
sentinel_init --new
make check check-infra
terraform -chdir=infra/cluster plan -out="$STATE_DIR/infra.tfplan"
terraform -chdir=infra/cluster apply "$STATE_DIR/infra.tfplan"
sentinel_connect
sentinel_delivery_identity
terraform -chdir=infra/delivery plan -out="$STATE_DIR/publish.tfplan"
terraform -chdir=infra/delivery apply "$STATE_DIR/publish.tfplan"
sentinel_publish_setup
gh workflow run sentinel.yml --ref main
gh run list --workflow sentinel.yml --limit 3
```

Read each saved plan before applying. If GitHub OIDC already exists in the account, set TF_VAR_existing_provider=true before planning delivery. The workflow uses the repository variables SENTINEL_ROLE, SENTINEL_REGION and SENTINEL_REPOSITORY. It needs permission to push digest commits to main. Protect main and review workflow changes. Never paste AWS keys into GitHub. A fork must explicitly set TF_VAR_repository to its own owner/repository slug.

Confirm that verification, publication and promotion succeeded. Then run the following commands.

```bash
git pull --ff-only
terraform -chdir=infra/gitops plan -out="$STATE_DIR/sync.tfplan"
terraform -chdir=infra/gitops apply "$STATE_DIR/sync.tfplan"
bash scripts/reviewer.sh init
kubectl -n flux-system get gitrepositories,kustomizations
kubectl -n sentinel get llminferenceservice,deployments,pods,services
kubectl -n sentinel wait --for=condition=Ready llminferenceservice/nemotron --timeout=30m
bash scripts/review.sh
```

In another terminal run `python3 scripts/test-sentinel.py --url http://127.0.0.1:8787`. This creates five reports. Test one flow with `--scenario latency`. Check the returned analysis, citations and history. Reconnect after a rollout with the review script. If your public IP changes, update the operator CIDR in Terraform and review the cluster plan.

## Failures and rollback

- Inspect `kubectl -n flux-system describe kustomization sentinel` when Git reconciliation stalls. Check the image commit and ECR digest before changing the deployment.
- Inspect Kubernetes events and model logs for Spot delays, image pulls, memory pressure or failed weight downloads. Loss of Spot pauses new investigations. The CPU dashboard can still show stored reports. No On-Demand GPU fallback is configured.
- For retrieval failures, check EKS Pod Identity, the application logs and the configured vector dimension. Model responses are validated against supplied identifiers. A failed investigation is recorded without inventing a conclusion.
- To roll back application code, revert the offending source change in Git and allow the pipeline to build and promote the revert. For a digest-only rollback, use a reviewed Git commit restoring a known ECR digest and skip the publishing workflow for that commit. Keep the old image until the new version passes smoke checks.

## Teardown

Use the original profile and state directory. Source the environment script, run sentinel_init, sentinel_connect and sentinel_delivery_identity, and stop any local port forwards. Ensure no release is running. Review every destroy plan. Reports, the runbook index and investigation history will be deleted. Copy any required evidence first.

```bash
terraform -chdir=infra/gitops destroy
gh variable delete SENTINEL_ROLE
gh variable delete SENTINEL_REGION
gh variable delete SENTINEL_REPOSITORY
terraform -chdir=infra/delivery destroy
aws ecr describe-images --repository-name "$TF_VAR_name"
```

For each reviewed demo digest use `aws ecr batch-delete-image --repository-name "$TF_VAR_name" --image-ids "imageDigest=$DIGEST"`. ECR deletion fails if images remain. Then run `terraform -chdir=infra/cluster destroy`. Check the Terraform state lists, EKS, EC2 instances, EBS volumes and ECR. The scripts keep state outside Git and do not schedule deletion.
