# 008 — Karpenter Mixed GPU & CPU Node Autoscaling

Replace Kubernetes Cluster Autoscaler with **Karpenter v1.16** on the live Amazon EKS 1.36 `sentinelops` cluster without replacing the cluster.

## Outcomes

1. **Weighted Spot-first GPU provisioning with On-Demand fallback**:
   - `NodePool/gpu-spot` (weight `100`) provisions Spot `g6e.xlarge` / `g6e.2xlarge` (NVIDIA L40S 48 GB) nodes labeled `workload=gpu` with taint `nvidia.com/gpu:NoSchedule`, capped at `2` GPUs / `8` vCPUs.
   - `NodePool/gpu-ondemand` (weight `10`) provisions On-Demand `g6e.xlarge` / `g6e.2xlarge` fallback whenever Spot capacity is unavailable (activated automatically as soon as the AWS account's `Running On-Demand G and VT instances` quota `L-DB2E81BA` is raised above `0`).
2. **Mixed Spot/On-Demand CPU workload autoscaling**:
   - Keep `cpu-secure` EKS Managed Node Group (`min=1`, On-Demand `t3.large`) exclusively for system controllers (CoreDNS, Flux, Metrics Server, Karpenter controller).
   - `NodePool/cpu-workloads` (weight `50`) scales burst API workloads (`sentinel` HPA `2–6`) across `t3`/`m6i`/`m7i`/`c6i`/`c7i` (`large`/`xlarge`, Spot or On-Demand) with `WhenEmptyOrUnderutilized` consolidation.
3. **Native AWS Spot interruption handling**:
   - Encrypted SQS interruption queue (`sentinelops-karpenter-interruption`) fed by EventBridge rules for EC2 Spot Interruption Warning, Rebalance Recommendation, Instance State Change, and AWS Health Scheduled Change.
4. **Hardened node configuration parity**:
   - Both `EC2NodeClass/sentinel-gpu` (`160Gi` gp3) and `EC2NodeClass/sentinel-cpu` (`40Gi` gp3) enforce encrypted EBS, IMDSv2 (`httpTokens: required`, `hopLimit: 1`), `al2023@latest`, and cluster tags (`eks:cluster-name`, `Project`).
   - NVIDIA device plugin selects `workload=gpu` rather than hardcoding `g6e.xlarge`.
5. **Zero-downtime verification & safe rollback**:
   - Live Karpenter provisions a GPU node for `nemotron`, serves healthy inference, retires `gpu-secure` to `0`, passes `scripts/test-sentinel.py` and `8/8 PASS` security checks, and returns cleanly to `1` GPU normally.
   - Rollback switches `karpenter_enabled=false` and `autoscaling_enabled=true` in Terraform.
