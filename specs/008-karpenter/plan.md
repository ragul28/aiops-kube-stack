# 008 — Karpenter Implementation Plan

## Design Decisions

1. **Single active node autoscaler**: Default `karpenter_enabled = true` and `autoscaling_enabled = false` in both `infra/cluster` and `infra/gitops` so Cluster Autoscaler and Karpenter never race on Pending pods.
2. **Least-privilege IAM via Terraform-owned Instance Profile**:
   - Reuse the existing EKS worker role (`aws_iam_role.service["node"]`, which already holds an `EC2_LINUX` EKS Access Entry) wrapped in a Terraform-managed `aws_iam_instance_profile.karpenter_node`.
   - Reference `instanceProfile` in `EC2NodeClass` so Karpenter's Pod Identity role never needs `iam:CreateInstanceProfile` / `iam:DeleteInstanceProfile`.
   - Scope `ec2:TerminateInstances` and `ec2:DeleteLaunchTemplate` strictly to Karpenter-tagged resources in the cluster's region/account; scope `iam:PassRole` to the node role ARN; scope SQS actions to the interruption queue ARN.
3. **System pool stability**:
   - Keep `cpu-secure` managed node group (`1–2` On-Demand `t3.large`) for CoreDNS, Flux, Metrics Server, and the Karpenter controller (`replicas: 1`, `nodeSelector: workload=cpu`, `affinity` excluding `karpenter.sh/nodepool`).
   - Lower `gpu-secure` `min_size` to `0` (`max_size = 1`) when `karpenter_enabled = true` so we cut over live GPU workloads to Karpenter `gpu-spot` with zero downtime before scaling `gpu-secure` to `0`.
4. **GPU family & quota alignment**:
   - Nemotron 3.5 Lightning 30B-A3B NVFP4 uses `19.43 GiB` weights/activations + `19.9 GiB` KV cache (~`40 GiB` VRAM, `18Gi` host RAM), requiring L40S 48 GB instances (`g6e.xlarge`, `g6e.2xlarge`).
   - Account `605441705916` in `us-west-2` currently has `8` vCPU Spot G/VT quota (`L-3819A6DF`) and `0` vCPU On-Demand G/VT quota (`L-DB2E81BA`). Both `gpu-spot` (weight `100`) and `gpu-ondemand` (weight `10`) are deployed so Spot works immediately (`1–2 × g6e.xlarge`) and On-Demand fallback activates automatically once quota `L-DB2E81BA` is increased.
5. **Cloud OS observability parity**:
   - Tag Karpenter EC2 instances with `eks:cluster-name` and `Project` and update `sentinel/live_aws.py` to group nodes by `eks:nodegroup-name` or `karpenter.sh/nodepool` so Topology & Cost, Security & Compliance, and Live AWS investigations continue discovering all nodes seamlessly.
