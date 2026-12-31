# Verification checklist

All implementation, isolation canary, and live verification tasks completed (`scripts/sandbox-harness.py --mode all --all-scenarios`: **10/10 PASS**).

- [x] Review supported questions (`sustained_breach`, `event_counts`, plus exploratory `explore_metrics` in Agentic Chat), limits (`8 KiB` source, `64 KiB` snapshot, `2 KiB` result, `15s` execution, `120s` E2E, `max 2` concurrent), data projection, and `$0/hr` idle cost via Karpenter `NodePool/sandbox-gvisor` (`WhenEmpty`, `consolidateAfter: 2m`).
- [x] Add golden, boundary, and extreme-value parity tests (`11` series including all 5 simulations, `1e16+1-1e16`, `1e308`, `1e-308`, and `8,188` length matched Wasmtime within `1e-12`). Verified zero sandbox launches for baseline requests.
- [x] Test schema rejection, sensitive-field exclusion, malformed proposals (`missing_diagnose_fn`, disallowed AST imports/calls/dunder), forged evidence/counts, extra fields, and grounded summary validation.
- [x] Pin runtime components on live EKS 1.36 AL2023 + containerd 2.3.7 (`RuntimeClass/gvisor`, `runsc` with `network="none"`, one-shot `batch/v1 Job` with `backoffLimit: 0`, immutable owner-linked Secret, `/dev/termination-log` JSON, cleanup `< 3s`).
- [x] Review and apply Terraform plans (`infra/cluster`: VPC-CNI `enableNetworkPolicy="true"`, zero GPU changes, zero replacements; `infra/gitops`: `EC2NodeClass/sentinel-sandbox`, `NodePool/sandbox-gvisor`, `RuntimeClass/gvisor`, `sentinel-sandbox` namespace + policies).
- [x] Build and scan the pinned Chainguard Wolfi `sandbox-runner` image through GitHub Actions OIDC (`0` ECR CVEs across all severities). Validated Flux manifests, `sentinel-broker` bearer auth + RBAC, `ResourceQuota(pods=2)`, and `ValidatingAdmissionPolicy/sentinel-sandbox-hardening` (8 CEL rules).
- [x] Verify live runtime identity (`Linux ... 4.19.0-gvisor`), API admission rejection of non-gVisor pods, `0/4` blocked network paths (`1.1.1.1:443`, IMDS `169.254.169.254:80`, K8s API, CoreDNS), `0` SA/AWS credentials, read-only rootfs, and clean scratch.
- [x] Exercise concurrency (`429`), cancellation, timeouts (`execution_timeout`), stale lease fencing, duplicate delivery idempotency, orphan sweeper, and cleanup-failure dispatch halt.
- [x] Verify audit completeness and redaction using synthetic markers (`0` secret/source/stderr leaks). Added Next.js diagnostic UI (`ReportView`, `Dashboard`) and Agentic Exploration Chat Space (`ChatView`, `POST /api/chat`).
- [x] Update API, architecture, explainer, and rollback documentation. Ran `make check` (`52/52` SentinelOps + `4/4` launcher + `1/1` regional + strict Helm lint + `kustomize`) and `make check-infra` (`15/15` Terraform tests).
- [x] Validated all 5 simulations (`batch`, `api`, `latency`, `infra`, `cost`), both live CPU scenarios (`live-cpu-node`, `live-gpu-cpu`), and live Agentic Chat `explore_metrics` inside gVisor (`209–316ms` exec, `2.1–2.9s` overhead, `9.5–14.3s` E2E wall, `0` residual sandbox Jobs/Secrets).
- [x] Verified feature toggle / rollback path (`DIAGNOSTIC_SANDBOX_ENABLED=false` records `status=skipped` while preserving baseline investigations and zero sandbox pods).
