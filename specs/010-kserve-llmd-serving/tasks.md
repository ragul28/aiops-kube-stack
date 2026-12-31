# 010 — Verification Checklist

All Stages 1–4 implemented, verified locally, rolled out live on EKS `1.36` (`sentinelops`, `us-west-2`), and reconciled via Flux (`main@sha1:cab96ca` + `healthCheckExprs`).

## Stage 1 — VPC Gateway Endpoints, S3 Model Mirror & API Headroom
- [x] Added `$0/mo` S3 (`vpce-0cf5753452ce7a374`) and DynamoDB (`vpce-09d463119bcfe8d91`) VPC Gateway Endpoints in `infra/cluster/main.tf` and asserted in `infra/cluster/serving.tftest.hcl`.
- [x] Added private encrypted `aws_s3_bucket.models` (`sentinelops-605441705916-models`), read-only `aws_iam_role.nemotron`, `aws_eks_pod_identity_association.nemotron` (`sentinel/nemotron`), and `output "model_bucket"` in `infra/cluster/storage.tf`.
- [x] Propagated `model_bucket` through `scripts/sentinel-env.sh` and `infra/gitops/main.tf` into Flux substitution settings.
- [x] Added configurable `SENTINEL_MAX_JOBS` (default `4`, bounded `1..32`) and priority objective headers (`x-gateway-inference-objective`: `sentinel-chat-high` / `sentinel-investigation-standard`) in `sentinel/server.py` with unit tests in `sentinel/test_server.py`.
- [x] Applied `infra/cluster` (`8 added, 0 changed, 0 destroyed`) and mirrored 59 pinned Nemotron NVFP4 files (`21.58 GB`) to regional S3 in `93.3s` (`231 MB/s`) over the VPC Gateway Endpoint.

## Stage 2 — KServe `LLMInferenceService` + `llm-d` + Private Envoy Gateway
- [x] Added `infra/gitops/serving.tf` (`serving_enabled = true`) deploying pinned `cert-manager` (`v1.17.0`), Envoy Gateway (`1.8.1`) + Envoy AI Gateway (`v1.1.0`, `InferencePool` `v1`), `lws` (`1.1.0`), KServe `v0.21.0` (`llmisvc-crd`, `llmisvc-resources`, `runtime-configs`), and local chart `infra/gitops/serving-gateway`.
- [x] Verified `Gateway/kserve-ingress-gateway` `Programmed=True` on internal `ClusterIP` `sentinel-inference-gateway` (`0` AWS LoadBalancers).
- [x] Updated `Role/reconcile-sentinel` and `healthCheckExprs` in `infra/gitops/bootstrap/templates/sync.yaml`; Flux `Kustomization/sentinel` reports `Ready=True`.
- [x] Replaced raw `Deployment/nemotron` + `Service/nemotron` in `gitops/sentinel/model.yaml` with `ServiceAccount/nemotron`, `LLMInferenceService/nemotron` (vLLM `v0.27.1`, `--load-format runai_streamer` from S3, CUDA Graphs, `startupProbe`, `llm-d` EPP `v0.10.0`), and `PodDisruptionBudget/nemotron`.
- [x] Pointed `MODEL_URL` in `gitops/sentinel/api.yaml` to `http://sentinel-inference-gateway.envoy-gateway-system.svc.cluster.local/sentinel/nemotron/v1` with `SENTINEL_MAX_JOBS: "4"`.

## Stage 3 — Prometheus + KEDA LLM-Metric Autoscaling
- [x] Deployed minimal `kube-prometheus-stack` (`83.4.0`, Prometheus + monitors only) and `keda` (`2.20.2`) in `infra/gitops/serving.tf`.
- [x] Configured native `LLMInferenceService.spec.scaling.keda` (`minReplicas: 1`, `maxReplicas: 2`, `cooldownPeriod: 600`, `fallback.replicas: 1`) triggering on `vllm:num_requests_waiting >= 4` and `vllm:kv_cache_usage_perc >= 0.75`.
- [x] Removed legacy `nemotron` CPU-proxy HPA from `gitops/sentinel/hpa.yaml` while retaining `sentinel` API HPA (`2–6`).
- [x] Verified live Prometheus scraping of `vllm:num_requests_waiting` & `vllm:kv_cache_usage_perc` and `ScaledObject/nemotron-kserve-keda` `Ready=True` (`keda-hpa-nemotron-kserve-keda` showing `0/4 (avg), 0/750m (avg)`).

## Stage 4 — Governance, Priority Flow Control, Canary & P/D Disaggregation
- [x] Enabled `llm-d` EPP `featureGates: ["flowControl"]` with `InferenceObjective/sentinel-chat-high` (`priority: 100`) and `InferenceObjective/sentinel-investigation-standard` (`priority: 0`); verified live `200 OK` on both objectives through Envoy + EPP.
- [x] Deployed Envoy Gateway `BackendTrafficPolicy/nemotron-overload` circuit breaker (`maxConnections: 128`, `maxPendingRequests: 64`, `maxParallelRequests: 64`).
- [x] Deployed `InferenceModelRewrite/nemotron-canary` (`llm-d.ai/v1alpha2`); verified live `model: "nemotron-canary"` request transparently rewritten to `nemotron` (`200 CANARY`).
- [x] Deployed `LLMInferenceServiceConfig/kserve-config-sentinel-pd` (`Ready=True` in `kserve` namespace) for declarative `NixlConnector` Prefill/Decode disaggregation.

## Automated & Live Verification
- [x] Passed Python unit tests (`55/55` sentinel + `4/4` launcher + `1/1` regions), strict Helm lint (`bootstrap`, `karpenter-pools`, `serving-gateway`), Kustomize build, and `make check-infra` (`19/19` Terraform tests across all roots).
- [x] Verified live `5/5` synthetic investigations (`batch`, `api`, `latency`, `infra`, `cost`) completing end-to-end (`status: "complete"`, `2` citations, `5` actions, S3 archived) through `sentinel` → Envoy Gateway → `llm-d` EPP → KServe `nemotron-kserve`.
- [x] Confirmed `1` L40S Spot GPU node at idle (`ip-10-82-1-141`), `0` public LoadBalancers, and `0` sandbox nodes at idle.
- [x] Updated `docs/scaling.md`, `docs/architecture.md`, `docs/sentinelops.md`, and `SESSION.local.md`.
