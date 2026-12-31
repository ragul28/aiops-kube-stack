# SentinelOps scaling

Terraform installs **Karpenter v1.16** and **Metrics Server** in `kube-system`, replacing legacy Cluster Autoscaler (`karpenter_enabled = true`, `autoscaling_enabled = false`). Apply `infra/cluster` first so the EKS Pod Identity association (`kube-system/karpenter`), Terraform-managed EC2 instance profile, subnet/security-group `karpenter.sh/discovery` tags, encrypted SQS interruption queue (`sentinelops-karpenter-interruption`), and four EventBridge interruption rules are ready before `infra/gitops` deploys Karpenter and its `karpenter-pools` Helm chart.

## Node pools and weights

- **`cpu-secure` (EKS Managed Node Group, On-Demand `t3.large`, `min=1, max=2`)**: Hosts cluster-critical controllers (`coredns`, Flux v2, Metrics Server, and the Karpenter controller itself, pinned off `karpenter.sh/nodepool`) plus baseline Sentinel API capacity.
- **`NodePool/gpu-spot` (`weight: 100`, `EC2NodeClass/sentinel-gpu`)**: Primary GPU pool for `nemotron`. Provisions Spot `g6e.xlarge` or `g6e.2xlarge` (NVIDIA L40S 48 GB VRAM, AL2023 NVIDIA AMI, `160Gi` encrypted `gp3`, IMDSv2 enforced), labeled `workload=gpu`, tainted `nvidia.com/gpu:NoSchedule`, capped at `2` GPUs / `16` vCPUs, consolidating `WhenEmpty` after `5m`.
- **`NodePool/gpu-ondemand` (`weight: 10`, `EC2NodeClass/sentinel-gpu`)**: Automatic On-Demand fallback (`g6e.xlarge`/`g6e.2xlarge`, `2` GPUs / `16` vCPUs) used whenever Spot capacity hits `UnfulfillableCapacity`, enabling a mixed Spot + On-Demand GPU fleet. Requires non-zero AWS EC2 Service Quota `L-DB2E81BA` (*Running On-Demand G and VT instances*) in the deployment region (`aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-DB2E81BA --desired-value 8`).
- **`NodePool/cpu-workloads` (`weight: 50`, `EC2NodeClass/sentinel-cpu`)**: Scales burst CPU workloads (`sentinel` HPA `2–6`) across Spot/On-Demand `t3`/`m6i`/`m7i`/`c6i`/`c7i` (`large`/`xlarge`, `40Gi` encrypted `gp3`, IMDSv2), consolidating `WhenEmptyOrUnderutilized` after `2m`, capped at `12` vCPUs.
- **Managed `gpu-secure` (`min=0, max=1`)**: Retained at `desired=0` after cutover for instant rollback without cluster replacement.

## Pod autoscaling (HPAs)

Kubernetes retains `2–6` Sentinel API replicas targeting `70%` of the `api` container's CPU request, and `1–2` Nemotron replicas targeting `38%` (`760m` of the `2` CPU request) of the `vllm` container's CPU request. Because vLLM runs with CUDA Graphs (`PIECEWISE`, capture sizes `1,2,4,8,16,32`), `--max-num-seqs 32`, and `--async-scheduling`, host CPU idles near `17m` (`<1%`) and saturates near `770m–834m` (`38%–43%`) under heavy concurrent inference. Setting `averageUtilization: 38` together with `scaleUp.stabilizationWindowSeconds: 180` (`+1` pod per `180s`) prevents short interactive Assistant bursts from spinning up a second GPU, while `scaleDown.stabilizationWindowSeconds: 600` retains capacity for at least ten minutes before scaling down.

## Spot interruption handling

EventBridge forwards EC2 Spot Instance Interruption Warnings, Instance Rebalance Recommendations, Instance State Changes, and AWS Health Scheduled Changes to the encrypted SQS queue `sentinelops-karpenter-interruption`. Karpenter cordons and drains affected Spot nodes immediately and launches a replacement node (preferring `gpu-spot` and falling back to `gpu-ondemand` if Spot capacity is unavailable and On-Demand quota permits). Meanwhile, the Sentinel API stays online on On-Demand `cpu-secure`, and DynamoDB `60s` conditional leases automatically fence stale workers and recover any interrupted investigations once inference returns.

## Verify a rollout

```bash
kubectl -n kube-system rollout status deployment/karpenter
kubectl -n kube-system rollout status deployment/metrics-server
kubectl get apiservice v1beta1.metrics.k8s.io
kubectl get ec2nodeclasses,nodepools,nodeclaims -o wide
kubectl get nodes -L workload,karpenter.sh/nodepool,karpenter.sh/capacity-type,node.kubernetes.io/instance-type
kubectl top pods -n sentinel
kubectl -n sentinel get hpa
```

Confirm both `EC2NodeClass` resources (`sentinel-cpu`, `sentinel-gpu`) and all three `NodePool`s (`gpu-spot`, `gpu-ondemand`, `cpu-workloads`) report `Ready=True`, and both HPAs report measured CPU targets. To test load-driven scaling, send sustained traffic above `70%` CPU on `sentinel` or `38%` CPU for `3m+` on `nemotron`, verify Karpenter creates `NodeClaim`s and joins ready nodes, and confirm empty nodes consolidate back to `1` GPU when load stops.

Metrics Server uses a Helm-generated certificate verified by the Kubernetes API aggregator against the chart's CA bundle. Rotate before its one-year expiry by planning a chart upgrade with `tls.helm.lookup = false`, then restoring the default lookup behavior.

## Roll back

To fall back to legacy Cluster Autoscaler without replacing the cluster:
1. Scale `gpu-secure` managed node group back to `1` and verify `nemotron` is serving on `gpu-secure`.
2. Apply `infra/gitops` with `-var=karpenter_enabled=false -var=autoscaling_enabled=true` to remove `karpenter-pools` and `karpenter` and restore `cluster-autoscaler`.
3. Apply `infra/cluster` with `-var=karpenter_enabled=false -var=autoscaling_enabled=true` to remove Karpenter's IAM role, SQS queue, and EventBridge rules and restore the Cluster Autoscaler Pod Identity role.
