# SentinelOps scaling

Terraform installs **Karpenter v1.16** and **Metrics Server** in `kube-system`, replacing legacy Cluster Autoscaler (`karpenter_enabled = true`, `autoscaling_enabled = false`). Apply `infra/cluster` first so the EKS Pod Identity associations (`kube-system/karpenter`, `sentinel/nemotron`), Terraform-managed EC2 instance profile, subnet/security-group `karpenter.sh/discovery` tags, `$0/mo` **S3 and DynamoDB VPC Gateway Endpoints**, private regional S3 models bucket (`sentinelops-*-models`), encrypted SQS interruption queue (`sentinelops-karpenter-interruption`), and four EventBridge interruption rules are ready before `infra/gitops` deploys Karpenter, `karpenter-pools`, and the KServe + `llm-d` serving plane.

## Private storage fabric & S3 weight streaming (Stage 1)

- **VPC Gateway Endpoints (`infra/cluster/main.tf`)**: `$0/mo` AWS VPC Gateway Endpoints for **S3** and **DynamoDB** attached to the cluster route table keep DynamoDB state, evidence archival, and model weight downloads inside the AWS regional backbone with zero NAT or public egress charges.
- **Regional S3 model mirror (`infra/cluster/storage.tf`)**: Private, AES256-encrypted `sentinelops-*-models` bucket (all public access blocked) with a dedicated read-only EKS Pod Identity (`sentinel/nemotron`, `s3:GetObject` + `s3:ListBucket` scoped strictly to the models bucket).
- **Direct VRAM weight streaming**: All 59 pinned `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4` (`bee7596271d1495f6992ae224aefde4410e816b8`) files (`21.58 GB`, mirrored into S3 at `231 MB/s`) stream directly from S3 into GPU VRAM via vLLM `--load-format runai_streamer` (`storageInitializer.enabled: false`), eliminating runtime Hugging Face Hub dependencies.

## Node pools and weights

- **`cpu-secure` (EKS Managed Node Group, On-Demand `t3.large`, `min=1, max=2`)**: Hosts cluster-critical controllers (`coredns`, Flux v2, Metrics Server, and the Karpenter controller itself, pinned off `karpenter.sh/nodepool`) plus baseline Sentinel API capacity.
- **`NodePool/gpu-spot` (`weight: 100`, `EC2NodeClass/sentinel-gpu`)**: Primary GPU pool for `nemotron`. Provisions Spot `g6e.xlarge` or `g6e.2xlarge` (NVIDIA L40S 48 GB VRAM, AL2023 NVIDIA AMI, `160Gi` encrypted `gp3`, IMDSv2 enforced), labeled `workload=gpu`, tainted `nvidia.com/gpu:NoSchedule`, capped at `2` GPUs / `16` vCPUs, consolidating `WhenEmpty` after `5m`.
- **`NodePool/gpu-ondemand` (`weight: 10`, `EC2NodeClass/sentinel-gpu`)**: Automatic On-Demand fallback (`g6e.xlarge`/`g6e.2xlarge`, `2` GPUs / `16` vCPUs) used whenever Spot capacity hits `UnfulfillableCapacity`, enabling a mixed Spot + On-Demand GPU fleet. Requires non-zero AWS EC2 Service Quota `L-DB2E81BA` (*Running On-Demand G and VT instances*) in the deployment region (`aws service-quotas request-service-quota-increase --service-code ec2 --quota-code L-DB2E81BA --desired-value 8`).
- **`NodePool/cpu-workloads` (`weight: 50`, `EC2NodeClass/sentinel-cpu`)**: Scales burst CPU workloads (`sentinel` HPA `2–6` and serving control-plane pods pinned to `workload: cpu`) across Spot/On-Demand `t3`/`m6i`/`m7i`/`c6i`/`c7i` (`large`/`xlarge`, `40Gi` encrypted `gp3`, IMDSv2), consolidating `WhenEmptyOrUnderutilized` after `2m`, capped at `12` vCPUs.
- **Managed `gpu-secure` (`min=0, max=1`)**: Retained at `desired=0` after cutover for instant rollback without cluster replacement.

## Serving plane & L7 routing (Stage 2)

`infra/gitops/serving.tf` (`serving_enabled = true`) deploys the KServe + `llm-d` control plane on `workload: cpu` nodes:

- **Core operators**: `cert-manager` (`v1.17.0`), **Envoy Gateway** (`1.8.1`), **Envoy AI Gateway** (`v1.1.0`, `InferencePool` `v1` extension manager), **LeaderWorkerSet** (`1.1.0`), and **KServe** `v0.21.0` (`kserve-llmisvc-crd`, `kserve-llmisvc-resources`, `kserve-runtime-configs`).
- **Private `ClusterIP`-only ingress**: `infra/gitops/serving-gateway` provisions `GatewayClass/envoy`, `EnvoyProxy/sentinel-internal-proxy` (`envoyService.type: ClusterIP`, deterministic service `sentinel-inference-gateway.envoy-gateway-system.svc.cluster.local`), and `Gateway/kserve-ingress-gateway` in `kserve` — **zero public LoadBalancers** are created.
- **`LLMInferenceService/nemotron` (`serving.kserve.io/v1alpha2`)**: Replaces the raw `Deployment`/`Service` in `gitops/sentinel/model.yaml`, preserving vLLM `v0.27.1`, `PIECEWISE` CUDA Graphs (`[1,2,4,8,16,32]`), `--max-num-seqs 32`, `--async-scheduling`, Marlin MoE, `startupProbe`, and `terminationGracePeriodSeconds: 90`.
- **`llm-d` Endpoint Picker (EPP `v0.10.0`)**: Routes requests across `nemotron` replicas using prefix-cache affinity (`approx-prefix-cache-producer`, `prefix-cache-affinity-filter`) and queue/KV/token load scoring (`token-load-scorer`, `queue-scorer`, `kv-cache-utilization-scorer`), eliminating HTTP/1.1 keep-alive pinning.

## Pod autoscaling: KEDA + Prometheus & API HPA (Stage 3)

- **Nemotron LLM-metric KEDA autoscaling**: Minimal Prometheus (`kube-prometheus-stack` `83.4.0`, Grafana/Alertmanager/nodeExporter/kubeStateMetrics disabled) scrapes vLLM `/metrics` (`8000`) and EPP `/metrics` (`9090`). **KEDA** (`2.20.2`) replaces the legacy `38%` CPU-proxy HPA on `nemotron`, configured natively via `LLMInferenceService.spec.scaling.keda` (`minReplicas: 1`, `maxReplicas: 2`, `pollingInterval: 15`, `initialCooldownPeriod: 120`, `cooldownPeriod: 600s`, `fallback.replicas: 1` after `3` failures) with two Prometheus triggers:
  - `sum(vllm:num_requests_waiting{namespace="sentinel"}) >= 4`
  - `avg(vllm:kv_cache_usage_perc{namespace="sentinel"}) >= 0.75`
- **Sentinel API HPA & concurrency**: `gitops/sentinel/hpa.yaml` retains `2–6` `sentinel` API replicas targeting `70%` of the `api` container's CPU request, with `SENTINEL_MAX_JOBS=4` per pod (`gitops/sentinel/api.yaml`).

## Governance, flow control, canary & P/D readiness (Stage 4)

`gitops/sentinel/governance.yaml` and `infra/gitops/serving-gateway` enforce production serving guardrails:

- **Priority flow control**: `llm-d` EPP enables `featureGates: ["flowControl"]` (`round-robin-fairness-policy` + `edf-ordering-policy`). The Sentinel API sends `x-gateway-inference-objective` headers mapping interactive Assistant chat to `InferenceObjective/sentinel-chat-high` (`priority: 100`) and background investigations to `InferenceObjective/sentinel-investigation-standard` (`priority: 0`).
- **Overload protection**: `BackendTrafficPolicy/nemotron-overload` attaches an Envoy circuit breaker (`maxConnections: 128`, `maxPendingRequests: 64`, `maxParallelRequests: 64`) to `HTTPRoute/nemotron-kserve-route`.
- **Canary & availability**: `InferenceModelRewrite/nemotron-canary` (`llm-d.ai/v1alpha2`) provides a weighted canary routing primitive (currently `100%` to `nemotron`), and `PodDisruptionBudget/nemotron` (`maxUnavailable: 1`) protects serving continuity.
- **Declarative Prefill/Decode preset**: `LLMInferenceServiceConfig/kserve-config-sentinel-pd` in `kserve` defines an `NixlConnector` prefill (`kv_producer`) / decode (`kv_consumer`) + disaggregated EPP scheduler profile (`prefill-filter` / `decode-filter`), ready to attach via `baseRefs` when regional G/VT quota exceeds 8 vCPUs.

## Spot interruption handling

EventBridge forwards EC2 Spot Instance Interruption Warnings, Instance Rebalance Recommendations, Instance State Changes, and AWS Health Scheduled Changes to the encrypted SQS queue `sentinelops-karpenter-interruption`. Karpenter cordons and drains affected Spot nodes immediately and launches a replacement node (preferring `gpu-spot` and falling back to `gpu-ondemand` if Spot capacity is unavailable and On-Demand quota permits). Meanwhile, the Sentinel API stays online on On-Demand `cpu-secure`, and DynamoDB `60s` conditional leases automatically fence stale workers and recover any interrupted investigations once inference returns.

## Verify a rollout

```bash
kubectl -n kube-system rollout status deployment/karpenter deployment/metrics-server
kubectl get ec2nodeclasses,nodepools,nodeclaims -o wide
kubectl get nodes -L workload,karpenter.sh/nodepool,karpenter.sh/capacity-type,node.kubernetes.io/instance-type
kubectl -n envoy-gateway-system get svc sentinel-inference-gateway   # ClusterIP only (0 public LBs)
kubectl -n sentinel get llminferenceservice,inferencepool,inferenceobjective,scaledobject,hpa,pdb
kubectl -n kserve get gateway,llminferenceserviceconfig
kubectl -n monitoring get pods
```

Confirm both `EC2NodeClass` resources (`sentinel-cpu`, `sentinel-gpu`) and all `NodePool`s (`gpu-spot`, `gpu-ondemand`, `cpu-workloads`) report `Ready=True`, `LLMInferenceService/nemotron` and its KEDA `ScaledObject` report `Ready=True`, `sentinel-inference-gateway` has `TYPE=ClusterIP`, and `sentinel` HPA reports measured CPU utilization. To test load-driven scaling, send sustained concurrent traffic pushing `vllm:num_requests_waiting >= 4` or `vllm:kv_cache_usage_perc >= 0.75`, verify KEDA scales `nemotron` to `2` replicas and Karpenter provisions a second GPU `NodeClaim`, and confirm consolidation returns to `1` GPU after the `600s` cooldown and `5m` Karpenter `WhenEmpty` window.

Metrics Server uses a Helm-generated certificate verified by the Kubernetes API aggregator against the chart's CA bundle. Rotate before its one-year expiry by planning a chart upgrade with `tls.helm.lookup = false`, then restoring the default lookup behavior.

## Roll back

To roll back the KServe + `llm-d` serving plane without replacing the cluster:
1. Revert the Git commit updating `gitops/sentinel/` (`model.yaml`, `hpa.yaml`, `api.yaml`, `governance.yaml`, `kustomization.yaml`) so Flux restores the standalone `Deployment/nemotron`, `Service/nemotron`, `nemotron` CPU HPA, and `MODEL_URL=http://nemotron:8000/v1`.
2. Apply `infra/gitops` with `-var=serving_enabled=false` to cleanly uninstall KServe, KEDA, Prometheus, LeaderWorkerSet, Envoy AI Gateway, Envoy Gateway, `serving-gateway`, and `cert-manager` while preserving Karpenter and the `$0/mo` S3/DynamoDB VPC Gateway Endpoints.

To fall back from Karpenter to legacy Cluster Autoscaler:
1. Scale `gpu-secure` managed node group back to `1` and verify `nemotron` is serving on `gpu-secure`.
2. Apply `infra/gitops` with `-var=karpenter_enabled=false -var=autoscaling_enabled=true` to remove `karpenter-pools` and `karpenter` and restore `cluster-autoscaler`.
3. Apply `infra/cluster` with `-var=karpenter_enabled=false -var=autoscaling_enabled=true` to remove Karpenter's IAM role, SQS queue, and EventBridge rules and restore the Cluster Autoscaler Pod Identity role.
