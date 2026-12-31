# 010 — Verification Checklist

## Stage 1 — VPC Gateway Endpoints, S3 Model Mirror & API Headroom
- [ ] Add `$0/mo` S3 and DynamoDB VPC Gateway Endpoints in `infra/cluster/main.tf` and assert in Terraform tests.
- [ ] Add private encrypted `aws_s3_bucket.models`, read-only `aws_iam_role.nemotron`, `aws_eks_pod_identity_association.nemotron` (`sentinel/nemotron`), and `output "model_bucket"` in `infra/cluster/storage.tf`.
- [ ] Propagate `model_bucket` through `scripts/sentinel-env.sh` and `infra/gitops/main.tf` into Flux substitution settings.
- [ ] Add configurable `SENTINEL_MAX_JOBS` (default `4`, bounded `1..32`) and priority objective header (`x-gateway-inference-objective`) to `sentinel/server.py` with unit tests in `sentinel/test_server.py`.
- [ ] Apply `infra/cluster` and mirror pinned Nemotron NVFP4 weights (`bee7596271d1495f6992ae224aefde4410e816b8`) to regional S3 over the VPC Gateway Endpoint.

## Stage 2 — KServe `LLMInferenceService` + `llm-d` + Private Envoy Gateway
- [ ] Add `infra/gitops/serving.tf` (`serving_enabled = true`) deploying pinned `cert-manager`, Envoy Gateway + Envoy AI Gateway (`InferencePool` `v1`), `lws`, KServe `v0.21.0` (`llmisvc-crd`, `llmisvc-resources`, `runtime-configs`), and local chart `infra/gitops/serving-gateway`.
- [ ] Verify `EnvoyProxy/sentinel-internal-proxy` sets `envoyService.type: ClusterIP` and deterministic service `sentinel-inference-gateway` (zero AWS NLB/ALB).
- [ ] Update `Role/reconcile-sentinel` in `infra/gitops/bootstrap/templates/sync.yaml` for `serving.kserve.io`, `llm-d.ai`, `gateway.networking.k8s.io`, `gateway.envoyproxy.io`, `keda.sh`, and `policy`.
- [ ] Replace raw `Deployment/nemotron` + `Service/nemotron` in `gitops/sentinel/model.yaml` with `ServiceAccount/nemotron`, `LLMInferenceService/nemotron` (vLLM `v0.27.1`, S3 weights, CUDA Graphs, `startupProbe`, `llm-d` EPP), and `PodDisruptionBudget/nemotron`.
- [ ] Point `MODEL_URL` in `gitops/sentinel/api.yaml` to the internal Envoy Gateway `ClusterIP` endpoint.

## Stage 3 — Prometheus + KEDA LLM-Metric Autoscaling
- [ ] Deploy minimal `kube-prometheus-stack` (`83.4.0`, Prometheus + monitors only) and `keda` (`2.20.2`) in `infra/gitops/serving.tf`.
- [ ] Configure `LLMInferenceService.spec.scaling.keda` (`minReplicas: 1`, `maxReplicas: 2`, `cooldownPeriod: 600`, `fallback.replicas: 1`) triggering on `vllm:num_requests_waiting` and `vllm:kv_cache_usage_perc`.
- [ ] Remove legacy `nemotron` CPU-proxy HPA from `gitops/sentinel/hpa.yaml` while retaining `sentinel` API HPA (`2–6`).
- [ ] Verify Prometheus scrapes `vllm:*` and EPP metrics and KEDA `ScaledObject` reports `Ready=True`.

## Stage 4 — Governance, Priority Flow Control, Canary & P/D Disaggregation
- [ ] Enable `llm-d` EPP `featureGates: ["flowControl"]` with `InferenceObjective/sentinel-chat-high` (`priority: 100`) and `InferenceObjective/sentinel-investigation-standard` (`priority: 0`).
- [ ] Deploy Envoy Gateway `BackendTrafficPolicy` local rate limit / overload protection for internal inference traffic.
- [ ] Deploy `InferenceModelRewrite/nemotron-alias` (`llm-d.ai/v1alpha2`) for zero-downtime weighted canary routing.
- [ ] Deploy `LLMInferenceServiceConfig/kserve-config-sentinel-pd` (`NixlConnector` prefill/decode preset) in `kserve` namespace.

## Automated & Live Verification
- [ ] Run `make check` and `make check-infra` (including new Terraform tests in `infra/cluster/` and `infra/gitops/serving.tftest.hcl`, plus strict `helm lint` on `serving-gateway`).
- [ ] Deploy `infra/gitops`, reconcile via Flux, verify `LLMInferenceService/nemotron` `Ready=True`, zero public LoadBalancers, `1` L40S GPU at idle, and Prometheus/KEDA active.
- [ ] Run `scripts/test-sentinel.py` (5/5 scenarios), live chat high-priority path, and `scripts/sandbox-harness.py` to confirm full end-to-end parity.
- [ ] Update `docs/scaling.md`, `docs/architecture.md`, `docs/sentinelops.md`, and `SESSION.local.md`.
