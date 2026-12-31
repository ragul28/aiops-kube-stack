# Oregon sandbox verification

On 31 December 2026 the [image build](https://github.com/ragul28/aiops-kube-stack/actions/runs/52919408851) at `ea99535` passed Docker and kind tests. The downloaded archive matched the Actions checksum. ECR and the running pod reported digest `sha256:b2a01346154ddc6f1ff7047e391c15cf54e81f4e99e190c9b8e25c1a5d73cca4`. The [Terraform change](https://github.com/ragul28/aiops-kube-stack/actions/runs/52921031628) passed both Actions jobs. It left the Docker build inputs and application chart unchanged.

| Check | Observed result |
| --- | --- |
| AWS plan | 22 additions and no changes or deletions |
| EKS 1.36 | On-Demand t3.medium and Spot g4dn.xlarge ready in separate zones |
| Terraform releases | API and NVIDIA plugin installed, subsequent plan showed no drift |
| Service DNS | 100 requests per second returned 7 workers and model 164e65e703a5d114 |
| Spot GPU | CUDA vector addition passed for 50,000 elements |
| Loss of GPU capacity | After scaling Spot to zero, the GPU node became unavailable. The CPU pod stayed ready with zero restarts and repeated the same prediction. |
| Release teardown | Terraform destroyed both Helm releases. The test image and repository were deleted. |

The live test used eksctl and CloudFormation for the temporary cluster and AWS CLI for the repository. Terraform managed the two Helm releases. The AWS Terraform root was validated and planned against AWS. Its complete apply and destroy cycle remains untested.

The CUDA job finished before eksctl installed an additional NVIDIA plugin automatically. That duplicate later restarted during scale-down. Use one plugin owner. If testing with eksctl and the releases root, pass `--install-nvidia-plugin=false`. The [Terraform procedure](terraform.md) does not invoke eksctl.

The CPU model does not use CUDA. The GPU test verifies scheduling and computation. Scaling the node group down tests loss of capacity, without simulating an AWS interruption notice.

## SentinelOps EKS verification

On 31 December 2026 Terraform provisioned the full SentinelOps environment in `us-west-2` across `infra/cluster`, `infra/delivery` and `infra/gitops`. GitHub Actions [run 52929544972](https://github.com/ragul28/aiops-kube-stack/actions/runs/52929544972) built the multi-stage Next.js console and FastAPI container at `9ae0711`, published `sha256:1d4035f207118aec82c9a56682330ec2acd2dc57a42a38abd9a2b8c6115a757c` to ECR via branch-scoped OIDC, and promoted commit `2af2afb`.

| Check | Observed result |
| --- | --- |
| Terraform roots | `infra/cluster`, `infra/delivery`, `infra/gitops` applied cleanly; 12 Terraform tests passed across all four roots |
| EKS compute | On-Demand CPU worker and Spot `g6e.xlarge` (L40S) GPU worker ready in `us-west-2` |
| Flux GitOps | `GitRepository/sentinel` and `Kustomization/sentinel` Ready on `main@sha1:2af2afb` |
| Nemotron GPU serving | `deployment/nemotron` ready on Spot `g6e.xlarge` serving `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4` with native tool calls |
| Five-scenario smoke test | `python3 scripts/test-sentinel.py --url http://127.0.0.1:8787` passed for `batch`, `api`, `latency`, `infra` and `cost` with zero errors |
| S3 Vectors and grounding | All five scenarios retrieved their matching runbook at rank 1 (cosine similarity `0.856`–`0.907`) and passed evidence/citation grounding checks |
| Wasmtime and storage | All five reports executed `analyze_series` in isolated WebAssembly, persisted history in DynamoDB, and matched their S3 `reports/{id}.json` archives |
| Private Next.js console | Verified at `http://127.0.0.1:8787/` with zero console errors and zero failed requests across Investigations, History and Runbooks views |

### Live AWS telemetry mode verification (`863de5f`)

GitHub Actions [run 52932963837](https://github.com/ragul28/aiops-kube-stack/actions/runs/52932963837) published digest `sha256:992ff272247f1c4f40c27fa8771df4aabf8a86b22ce23f33c1e594fdf78d40a5` and Flux rolled out `863de5f` after Terraform added the read-only `sentinel-telemetry-readonly` IAM policy.

| Check | Observed result |
| --- | --- |
| Live AWS discovery | `GET /api/scenarios?mode=live` returned `live-gpu-ingress`, `live-gpu-cpu`, `live-cpu-node` and `live-dynamodb` directly from the EKS pod identity |
| Live GPU investigation | `live-gpu-ingress` (`887003b9-de40-455f-bd0f-e17105a62ea6`) analyzed real CloudWatch `NetworkIn` (peak `17239.52 MB/min`, 3 breaches) in Wasmtime, cited `live-gpu` (`0.861`), and archived grounded evidence to S3 |
| Live DynamoDB investigation | `live-dynamodb` (`f6408384-41bc-4e29-93dc-1fd36796834e`) analyzed real CloudWatch `ConsumedReadCapacityUnits` (peak `26.0 RCU`, 2 breaches) in Wasmtime, cited `live-eks-storage` (`0.845`), and archived grounded evidence to S3 |
| Regression smoke test | `python3 scripts/test-sentinel.py --url http://127.0.0.1:8787 --scenario latency` passed after the dual-mode rollout |

### Holistic Cloud OS & Dark Theme verification (`0c05564`)

GitHub Actions [run 52947717174](https://github.com/ragul28/aiops-kube-stack/actions/runs/52947717174) published digest `sha256:f48a809c840c5ee0824e7e27033da3d7f9dfa63d2c2ba1e02f3d64408833ba24` and Flux rolled out `0c05564` with read-only AWS Cloud OS IAM and namespace-scoped Kubernetes pod-log RBAC.

| Check | Observed result |
| --- | --- |
| Live Topology & Cost (`GET /api/cloud/overview`) | Mapped 8 live AWS resources, `$1.5667/hr` (`$1,143.72/mo` est.), `39.3%` Spot savings across 4 `us-west-2` AZ quotes, and 2 active FinOps signals |
| Live Security & Audit (`GET /api/cloud/security`) | `6/8` passing (`75%`), `0` failures, `2` authentic warnings (unencrypted EBS root volumes, ECR `scanOnPush=False`), and `40` live CloudTrail audit events |
| Live EKS Pod Logs (`GET /api/cloud/logs`) | Streamed `33` live pod log lines from `nemotron` and `sentinel` plus `20` Kubernetes events directly via in-cluster read-only RBAC |
| Dark-Theme Chrome Check | All 6 tabs (`Investigations`, `Topology & Cost`, `Security & Audit`, `History`, `Runbooks`, `Architecture`) verified on `http://127.0.0.1:8787/` with obsidian dark background (`rgb(9, 9, 11)`), zero console errors, and zero failed HTTP requests |
