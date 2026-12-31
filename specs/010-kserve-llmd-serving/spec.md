# 010 — KServe + llm-d + vLLM High-Throughput Inference Serving

Upgrade SentinelOps GPU inference from a raw Kubernetes `Deployment`/`ClusterIP` + CPU-proxy HPA to a production **KServe (`LLMInferenceService`) + `llm-d` + vLLM** serving plane on Amazon EKS `1.36`, backed by **S3 & DynamoDB VPC Gateway Endpoints**, a **regional S3 model weights mirror**, **LLM-metric KEDA autoscaling**, **priority flow control**, **canary rewrite primitives**, and **declarative Prefill/Decode disaggregation readiness**.

## Measurable Outcomes

1. **Stage 1 — Private VPC Storage Fabric, S3 Weights Mirror & API Headroom**:
   - `$0/mo` AWS VPC Gateway Endpoints for **S3** and **DynamoDB** attached to the cluster route table (`infra/cluster/main.tf`).
   - Private encrypted regional S3 model bucket (`${name}-${account}-models`, public access blocked, AES256) with least-privilege EKS Pod Identity (`sentinel/nemotron`, read-only `s3:GetObject` + `s3:ListBucket`).
   - Pinned `NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4` (`bee7596271d1495f6992ae224aefde4410e816b8`) mirrored to regional S3; GPU pods load weights from S3 over the private VPC Gateway Endpoint with zero Hugging Face runtime dependency and measurably faster cold-start weight loading.
   - Configurable API worker concurrency (`SENTINEL_MAX_JOBS`, default `4`, bounded `1..32`) and priority objective headers (`x-gateway-inference-objective`) distinguishing interactive Assistant chat (`sentinel-chat-high`) from background investigations (`sentinel-investigation-standard`).
2. **Stage 2 — KServe `LLMInferenceService` + `llm-d` + Private Envoy Gateway**:
   - Pinned platform stack deployed via `infra/gitops`: `cert-manager` (`v1.17.0`), Gateway API CRDs (`v1.5.1`), Envoy Gateway (`v1.8.1`) + Envoy AI Gateway (`v1.1.0`) with `InferencePool` `v1` support, LeaderWorkerSet (`v0.8.0`), and KServe `v0.21.0` (`kserve-llmisvc-crd`, `kserve-llmisvc-resources`, `kserve-runtime-configs`).
   - Internal **`ClusterIP`-only** Envoy Gateway (`Gateway/kserve-ingress-gateway` via `EnvoyProxy/sentinel-internal-proxy`, deterministic service `sentinel-inference-gateway.envoy-gateway-system.svc.cluster.local`) — **zero public ALB/NLB provisioned**.
   - `LLMInferenceService/nemotron` (`serving.kserve.io/v1alpha2`) replaces raw `Deployment/nemotron` + `Service/nemotron`, preserving vLLM `v0.27.1` pinned digest, CUDA Graphs (`PIECEWISE`), `--max-num-seqs 32`, `--async-scheduling`, Marlin MoE, `startupProbe`, `terminationGracePeriodSeconds: 90`, and `PodDisruptionBudget`.
   - `llm-d` Endpoint Picker (EPP `v0.10.0`) performs **KV-cache prefix-aware + queue/load-aware L7 routing**, eliminating HTTP/1.1 TCP keep-alive pinning across replicas.
   - Preserve the `1` L40S GPU idle budget (`minReplicas: 1`, `maxReplicas: 2`) while scaling to `2` GPUs under sustained load.
3. **Stage 3 — LLM-Metric Autoscaling (Prometheus + KEDA)**:
   - Minimal Prometheus (`kube-prometheus-stack` `83.4.0`, Grafana/Alertmanager/nodeExporter/kubeStateMetrics disabled) scrapes vLLM `/metrics` (`8000`) and `llm-d` EPP `/metrics` (`9090`).
   - KEDA (`2.20.2`) driven natively by `LLMInferenceService.spec.scaling.keda` replaces the `38%` CPU-proxy HPA for `nemotron`, scaling on `vllm:num_requests_waiting` (`>= 4`) and `vllm:kv_cache_usage_perc` (`>= 0.75`) with `cooldownPeriod: 600` and `fallback.replicas: 1`.
4. **Stage 4 — Holistic Governance, Priority Flow Control, Canary & P/D Disaggregation Readiness**:
   - `llm-d` EPP `flowControl` enabled with `InferenceObjective/sentinel-chat-high` (`priority: 100`) and `InferenceObjective/sentinel-investigation-standard` (`priority: 0`) using `round-robin-fairness-policy` + `edf-ordering-policy`.
   - Envoy Gateway `BackendTrafficPolicy` enforces gateway-level local rate limiting / overload protection on the internal inference route without external Redis.
   - `InferenceModelRewrite/nemotron-alias` (`llm-d.ai/v1alpha2`) configured for zero-downtime weighted model canary promotion (`100%` baseline to `nemotron`).
   - Declarative `LLMInferenceServiceConfig/kserve-config-sentinel-pd` (`NixlConnector` prefill `kv_producer` + decode `kv_consumer` + `kserve-config-llm-scheduler-eppconfig-default-pd`) installed and validated in `kserve` namespace so Prefill/Decode disaggregation is a one-line `baseRefs` toggle once AWS G/VT quota exceeds 8 vCPUs.

## Security & Operational Guardrails

- Zero public ingress or cloud LoadBalancers (`EnvoyProxy` strictly `ClusterIP`; `sentinel` console remains private loopback port-forward with Reviewer Basic Auth).
- Keep all existing `007-hardening` (`8/8 PASS`) and `009-agent-sandbox` (`10/10 PASS`) controls intact.
- Keep `1` L40S Spot GPU normally at idle, scaling to `2` under load; `sandbox-gvisor` remains at `0` when idle.
- Every Terraform root (`infra/cluster`, `infra/gitops`) supports clean rollback via `serving_enabled = false` and passes `make check` and `make check-infra`.
