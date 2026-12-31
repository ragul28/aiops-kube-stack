# 008 — Karpenter Tasks & Verification Checks

- [x] Add `karpenter.tf` and `karpenter.tftest.hcl` to `infra/cluster` (discovery tags, instance profile, encrypted SQS interruption queue, 4 EventBridge rules, least-privilege Pod Identity role) and adjust `secure.tf` / `autoscaler.tf`.
- [x] Add `karpenter.tf`, `karpenter.tftest.hcl`, and `karpenter-pools` Helm chart (`EC2NodeClass` + weighted `gpu-spot`, `gpu-ondemand`, `cpu-workloads` `NodePool`s) to `infra/gitops`, and update `nvidia` device plugin selector to `workload=gpu`.
- [x] Update `scripts/sentinel-env.sh`, `Makefile`, and `sentinel/live_aws.py` for Karpenter node discovery and `check-infra` / `check-sentinel`.
- [x] Run `make check check-infra` locally (`41/41` SentinelOps tests, `1/1` regional test, `15/15` Terraform mock tests, strict Helm lint on `bootstrap` and `karpenter-pools`).
- [x] Apply `infra/cluster` and `infra/gitops` to live `sentinelops` cluster; verified Karpenter v1.16.0 controller Ready, both `EC2NodeClass`es Ready (`ami-06d5b6b5dc8833607` AL2023 NVIDIA 1.36 resolved), and all 3 `NodePool`s Ready.
- [x] Live-verified `cpu-workloads` provisioning + consolidation (`t3.large` Spot `cpu-workloads-v55z7` ready in `44s`, auto-consolidated after empty) and live-verified weighted GPU Spot (`gpu-spot-psqts`) → On-Demand (`gpu-ondemand-rzxnv`) fallback in `8s` (On-Demand launch blocked solely by account quota `L-DB2E81BA = 0`; `gpu-secure` retained at `1` GPU with zero downtime until `L-DB2E81BA` is increased or regional Spot stock opens for cutover).
- [x] Document Karpenter architecture, Spot/On-Demand weights, quota prerequisite (`L-DB2E81BA`), verification, and rollback in `docs/scaling.md`, `docs/architecture.md`, `docs/sentinelops.md`, and `docs/sentinelops-stack-explainer.html`.
