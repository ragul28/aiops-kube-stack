# 010 — Implementation Plan

## Design Decisions

1. **Private VPC Backbone First (`infra/cluster`)**:
   - Add `aws_vpc_endpoint.gateway` for `s3` and `dynamodb` (`vpc_endpoint_type = "Gateway"`) attached to `aws_route_table.public.id` (`$0/mo`, zero NAT/data charges).
   - Add private `aws_s3_bucket.models` (`${var.name}-${var.account}-models`) with `AES256`, full public access block, and dedicated EKS Pod Identity (`aws_iam_role.nemotron` + `aws_eks_pod_identity_association.nemotron` for `sentinel/nemotron`) with read-only `s3:GetObject` / `s3:ListBucket` scoped strictly to the models bucket.
   - Export `model_bucket` from `infra/cluster` and include it in Flux `settings` (`sentinel_connect` in `scripts/sentinel-env.sh` + `infra/gitops/main.tf`) so `gitops/sentinel/model.yaml` substitutes `${model_bucket}` in memory without hardcoding account IDs in Git.
   - Mirror the 21 GiB pinned Nemotron revision directly from the currently running `nemotron` pod into S3 over the new VPC Gateway Endpoint (multi-Gbps in-region upload, ~20–30s).

2. **Fast S3 Weight Loading Inside vLLM**:
   - Keep the pinned, benchmarked `docker.io/vllm/vllm-openai:v0.27.1@sha256:0a51ea5b4ae2dc5d81890e5173f54203d2a3ae0cfffe51b8fd2afd4391bfd967` image (`1,920 tok/s` verified on L40S).
   - If `runai_model_streamer_s3` is present in the image, stream safetensors directly from `s3://${model_bucket}/nemotron/${rev}` via `--load-format runai_streamer`; otherwise use a fast `boto3` concurrent S3 pre-sync into `/weights` using the same Pod Identity role (still zero HF dependency and strictly over the VPC S3 Gateway Endpoint).

3. **Modular, Feature-Flagged Serving Control Plane (`infra/gitops/serving.tf`)**:
   - Gate all Stage 2–4 Helm releases behind `var.serving_enabled` (default `true`) for clean rollback and independent Terraform unit tests (`infra/gitops/serving.tftest.hcl`).
   - Use KServe `v0.21.0`'s verified upstream version matrix:
     - `cert-manager` `v1.17.0`
     - Envoy Gateway `v1.8.1` (includes Gateway API CRDs + configured with Envoy AI Gateway `extensionManager` + `InferencePool` `v1` backend support)
     - Envoy AI Gateway `v1.1.0` (`ai-gateway-crds-helm` + `ai-gateway-helm`)
     - LeaderWorkerSet `lws` (`oci://registry.k8s.io/lws/charts/lws`, pinned version)
     - KServe `v0.21.0` GitHub release `.tgz` charts (`kserve-llmisvc-crd`, `kserve-llmisvc-resources`, `kserve-runtime-configs` with `llmisvcConfigs.enabled=true` and `servingruntime.enabled=false`)
     - Minimal `kube-prometheus-stack` `83.4.0` (Prometheus server + ServiceMonitor/PodMonitor only; `grafana`, `alertmanager`, `nodeExporter`, `kubeStateMetrics` disabled; `50m`/`256Mi` requests)
     - KEDA `2.20.2`
   - Local chart `infra/gitops/serving-gateway` provisions:
     - `GatewayClass/envoy`
     - `EnvoyProxy/sentinel-internal-proxy` (`envoyService.name: sentinel-inference-gateway`, `envoyService.type: ClusterIP`)
     - `Gateway/kserve-ingress-gateway` in `kserve` namespace
     - `LLMInferenceServiceConfig/kserve-config-sentinel-pd` (Stage 4 declarative P/D disaggregation preset)
   - Pin all control-plane workloads cleanly on `workload: cpu` (allowing Karpenter `cpu-workloads` to absorb extra ~1.5 vCPU cleanly without crowding `cpu-secure`).

4. **Zero-Downtime Migration & Cutover Sequence**:
   - **Phase A (Stage 1 infra + S3 mirror)**: Apply `infra/cluster` (adds VPC endpoints + models bucket + `nemotron` Pod Identity — zero disruption to running pods). Mirror cached `/weights` from live `nemotron` pod into S3.
   - **Phase B (Stage 2+3 platform operators)**: Apply `infra/gitops` (installs cert-manager, Envoy Gateway/AI Gateway, LWS, KServe `v0.21.0`, Prometheus, KEDA, `serving-gateway`, and updated Flux RBAC — running `nemotron` Deployment stays live and untouched).
   - **Phase C (Cutover to `LLMInferenceService` + KEDA + Stage 4 governance)**:
     - Update `gitops/sentinel/model.yaml` to `LLMInferenceService/nemotron` (`serving.kserve.io/v1alpha2`) with `spec.scaling.keda`, `llm-d` EPP flow control (`InferenceObjective` priority bands), `BackendTrafficPolicy`, `InferenceModelRewrite`, and `PodDisruptionBudget`.
     - Remove legacy `nemotron` CPU HPA from `gitops/sentinel/hpa.yaml` (keeping `sentinel` CPU HPA).
     - Update `sentinel/server.py` (`SENTINEL_MAX_JOBS` + `x-gateway-inference-objective` priority headers) and `gitops/sentinel/api.yaml` (`MODEL_URL` pointing to `http://sentinel-inference-gateway.envoy-gateway-system.svc.cluster.local/sentinel/nemotron/v1`).
     - Trigger CI build/publish via GitHub Actions (or wait for Flux reconciliation) and verify end-to-end health, KV-cache/EPP routing, KEDA `ScaledObject` active metrics, flow control headers, `test-sentinel.py`, and `sandbox-harness.py`.

5. **Rollback Procedure**:
   - **App/Serving rollback**: Revert Git commit restoring `gitops/sentinel/model.yaml` (`Deployment` + `Service`), `gitops/sentinel/hpa.yaml` (`nemotron` CPU HPA), and `gitops/sentinel/api.yaml` (`MODEL_URL: http://nemotron:8000/v1`); Flux reconciles back cleanly.
   - **Platform rollback**: Apply `infra/gitops` with `-var=serving_enabled=false` to cleanly uninstall KServe, KEDA, Prometheus, LWS, Envoy Gateway, and cert-manager while preserving Karpenter and the cluster.
   - **Storage/VPC**: Keep S3/DynamoDB VPC Gateway Endpoints (`$0/mo`, strictly beneficial) and S3 model bucket until explicit teardown.
