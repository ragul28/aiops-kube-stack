# SentinelOps Architecture and UI Design

SentinelOps is a private, Terraform-provisioned MLOps incident investigation platform running on Amazon EKS (`us-west-2`). It supports both **Simulation** (five deterministic synthetic incidents) and **Live AWS** (read-only telemetry from the live EKS cluster and AWS sandbox account) through the same GPU inference, vector retrieval, isolated WebAssembly analysis, and evidence archival pipeline.

## System Architecture

```mermaid
flowchart TB
    subgraph Operator["Operator Workstation (Private Loopback)"]
        Browser["Browser\nhttp://127.0.0.1:8787"]
        Review["scripts/review.sh\nkubectl port-forward 127.0.0.1:8787 -> svc/sentinel:80"]
        Browser --> Review
    end

    subgraph Delivery["GitHub Actions + GitOps"]
        Git["GitHub Repo (main)\nweb/ + sentinel/ + gitops/ + infra/"]
        CI["GitHub Actions (OIDC)\nverify -> build -> publish ECR -> promote digest"]
        ECR["Private Amazon ECR\nsentinelops@sha256:..."]
        Git --> CI
        CI -->|Push immutable digest| ECR
        CI -->|Commit digest to gitops/sentinel/api.yaml| Git
    end

    subgraph AWS["AWS Sandbox Account (us-west-2, Terraform IaC)"]
        subgraph VPC["Dedicated VPC (3 Public Subnets, Restricted EKS API CIDR)"]
            subgraph EKS["Amazon EKS 1.36 (sentinelops)"]
                subgraph FluxNS["Namespace: flux-system"]
                    Flux["Flux v2 Controllers\nGitRepository + Kustomization"]
                end

                subgraph CPUNode["On-Demand cpu-secure (t3.large) + Karpenter cpu-workloads (Spot/OD)"]
                    API["sentinel Deployment (2–6 HPA · 0-CVE Wolfi FastAPI + Next.js)\nReviewer Basic Auth · Agentic Chat Space · Trusted Python Baseline"]
                    Broker["sentinel-broker Deployment (Scoped RBAC -> sentinel-sandbox)\nOne-shot Job dispatcher · Concurrency cap (2) · Orphan sweeper"]
                    Karp["Karpenter v1.16 Controller\nSQS + EventBridge Spot Interruption Handler"]
                    BGE["FastEmbed BAAI/bge-small-en-v1.5\n(Offline 384-dim embeddings)"]
                    API --> BGE
                    API -->|Bearer auth :8090| Broker
                end

                subgraph SandboxNode["Karpenter sandbox-gvisor (min=0, $0/hr idle) · AL2023 + runsc"]
                    GVisor["sentinel-sandbox Namespace (restricted PSA · deny-all eBPF · VAP)\nOne-shot 0-CVE Wolfi Runner · 4.19.0-gvisor · network=none · 0 creds"]
                end

                Broker -->|Immutable Secret + Job| GVisor

                subgraph GPUNode["Karpenter gpu-spot (w=100) + gpu-ondemand (w=10) · 1–2 × L40S 48 GB"]
                    DevicePlugin["NVIDIA Device Plugin (workload=gpu)"]
                    VLLM["nemotron Deployment (1–2 HPA · vLLM v0.27.1)\nNemotron-3.5-Lightning-30B-A3B-NVFP4\nCUDA Graphs + max-seqs=32 + async (805–1,920 tok/s)"]
                end

                API <-->|Private ClusterIP\nhttp://nemotron:8000/v1| VLLM
                Flux -->|Reconcile manifests| API
                Flux -->|Reconcile manifests| VLLM
            end
        end

        S3Vec["Amazon S3 Vectors\nsentinelops-*-vectors / runbooks\n(384-dim cosine index)"]
        S3Rep["Amazon S3 Bucket\nsentinelops-*-reports\n(reports/{id}.json, AES256, private)"]
        DDB["Amazon DynamoDB\nsentinelops-investigations\n(PAY_PER_REQUEST, PITR, History+Queue GSIs, 60s leases)"]
        SQS["Amazon SQS + EventBridge\nsentinelops-karpenter-interruption\n(Encrypted Spot interruption queue)"]
        CW["AWS CloudWatch + EC2 + EKS + DynamoDB + CloudTrail\n(Read-only live sandbox telemetry)"]

        API -->|PutVectors / QueryVectors| S3Vec
        API -->|PutObject evidence archive| S3Rep
        API -->|PutItem / GetItem / UpdateItem / Query| DDB
        API -->|GetMetricData / Describe* / LookupEvents| CW
        Karp -->|ReceiveMessage / DeleteMessage| SQS
    end

    Review -->|Private EKS tunnel| API
    Flux -->|Watch main| Git
    API -.->|Pull image| ECR
```

## End-to-End Investigation Flow

```mermaid
sequenceDiagram
    participant U as Operator (Next.js Console)
    participant A as FastAPI API (sentinel)
    participant AWS as AWS Read-Only APIs (Live mode only)
    participant V as S3 Vectors (runbooks)
    participant N as Nemotron 3.5 Lightning (vLLM on L40S)
    participant W as Wasmtime Sandbox (0 host imports)
    participant S as S3 Reports + DynamoDB

    U->>A: POST /api/investigations {scenario}
    A->>S: Save initial status=running (DynamoDB)
    A-->>U: 202 Accepted {id}

    alt Live AWS mode
        A->>AWS: Read CloudWatch metrics + EC2/EKS/DynamoDB metadata
        AWS-->>A: Real telemetry series + resource observations
    else Simulation mode
        A->>A: Load bundled synthetic series + observations
    end

    A->>V: Embed scenario + evidence (BGE) -> QueryVectors(topK=2)
    V-->>A: Ranked runbook citations + cosine scores
    A->>N: Chat completion with analyze_series tool definition
    N-->>A: Native tool call: analyze_series(scenario)
    A->>W: Execute embedded WAT kernel (series, threshold)
    W-->>A: {peak, mean, breaches} (exact deterministic math)
    A->>N: Request structured JSON report grounded in IDs
    N-->>A: {conclusion, actions, evidence_ids, citation_ids}
    A->>A: Validate every evidence_id & citation_id against supplied inputs
    A->>S: PutObject reports/{id}.json (S3) -> PutItem status=complete (DynamoDB)
    U->>A: Poll GET /api/investigations/{id}
    A-->>U: Complete grounded report
```

## Security and Isolation Boundaries

| Boundary | Enforcement |
| --- | --- |
| Network exposure & auth | No public ALB/NLB or Ingress; private `ClusterIP` accessed only via loopback `127.0.0.1:8787` port-forward, CIDR-restricted EKS API endpoint, and Reviewer HTTP Basic Auth (`scripts/reviewer.sh`) |
| Container & node hardening | Multi-stage **Chainguard Wolfi** runtime (`0` ECR scan findings across all severities), non-root `65532`, read-only rootfs, IMDSv2 enforced (`hopLimit=1`), and encrypted `gp3` EBS volumes on all CPU/GPU nodes |
| Durable queue & failover | DynamoDB `investigation-history` + `investigation-queue` GSIs with PITR, conditional `60s` leases (`15s` heartbeat), stale-worker fencing, and Karpenter SQS Spot interruption handling |
| Agent tool & sandbox isolation | Baseline peak/mean/breaches run in trusted Python (exact Wasmtime parity, 0 sandbox pods). Optional extended diagnostics & Agentic Chat (`POST /api/chat`) dispatch Nemotron-proposed Python through `sentinel-broker` into one-shot **gVisor (`4.19.0-gvisor`, `runsc network=none`)** pods in `sentinel-sandbox` enforced by `ValidatingAdmissionPolicy` (8 CEL rules), `restricted` PSA, eBPF `NetworkPolicy/deny-all`, `ResourceQuota(pods=2)`, AST static guards, independent trusted verification, and redacted audit records |
| Cloud permissions | EKS Pod Identity scopes writes strictly to `s3vectors` index, `reports/*` prefix in S3, and `sentinelops-investigations` in DynamoDB; live telemetry uses read-only calls with strict redaction of account IDs, secrets, and operator IPs |
| Hallucination guard | Every model report must return valid JSON referencing only supplied `evidence_ids` and retrieved `citation_ids`; invalid references fail the investigation without archiving |
| CI/CD & state supply chain | GitHub Actions authenticates via branch-scoped OIDC (`main` + immutable repo ID prefix), pushes immutable ECR digests, Flux reconciles pinned digests, and Terraform uses versioned encrypted S3 remote state with native lockfiles |

## Next.js Console UI Design

The console (`web/`, Next.js 16 App Router static export) uses a light neutral technical aesthetic inspired by PlanetScale and Linear: `#FAFAFA` canvas, `#FFFFFF` bordered surfaces, `#111111` primary ink and primary actions, `#2563EB` chart and active selection accent, `#DC2626` threshold breach markers, `1px` hairlines, and Geist / Geist Mono tabular numerals.

```text
+-----------------------------------------------------------------------------------+
| [■] SentinelOps / AWS sandbox / [Simulation | Live AWS]    Region us-west-2 ● Ready|
|-----------------------------------------------------------------------------------|
| Investigations    History (5)    Runbooks (5)                                     |
+-----------------------------------------------------------------------------------+
| [Mode: Simulation | Live AWS]   [Refresh telemetry (Live)]                        |
+---------------------------+-------------------------------------------------------+
| Scenarios            [5]  | ● High severity · ledger-batch-etl · Failure rate     |
|---------------------------| Settlement batch failures           [▶ Run investigation]
| ▌● Settlement batch  ~34% | Summary text explaining the incident or live resource |
|   ledger-batch-etl        |-------------------------------------------------------|
|  ● Gateway 5xx surge ~14% | Latest     | Peak       | Threshold  | Breaches       |
|   edge-api-gateway        | 34.1%      | 44.2%      | 5%         | 21 / 48        |
|  ● Slow checkout    ~1.3s |-------------------------------------------------------|
|   checkout-order-svc      | Interactive SVG Telemetry Chart (ResizeObserver)      |
|  ● Node memory      ~96%  |  - Solid blue time series + red dashed threshold      |
|   k8s-infra-nodes         |  - Breach markers + pointer/keyboard crosshair        |
|  ● Egress spend     $362  |                                                       |
+---------------------------+-------------------------------------------------------+
| Investigation Report  ● Complete                               [↓ JSON] [🖨 Print] |
| 03b11115-... · Settlement batch failures · 2026-12-31 UTC · nemotron · Source tag |
|-----------------------------------------------------------------------------------|
| Conclusion            Grounded root-cause synthesis from Nemotron                 |
| Analysis              Peak | Mean | Threshold breaches (computed in Wasmtime)     |
| Recommended actions   Advisory numbered operator checklist (+ Copy list)          |
| Timeline              Chronological step rail with UTC times and +offset          |
| Observed evidence     Source-tagged evidence records (synthetic or live AWS)      |
| Cited runbooks        S3 Vectors top-K runbooks with cosine match percentage      |
+-----------------------------------------------------------------------------------+
```

### UI Module Map (`web/`)

| File | Responsibility |
| --- | --- |
| `app/layout.jsx`, `app/globals.css` | Geist & Geist Mono variable fonts, inline SVG favicon, light neutral design tokens, responsive layout, print rules |
| `components/Dashboard.jsx` | Parallel API hydration, Simulation / Live AWS mode toggle, active polling until terminal state, report selection |
| `components/TopChrome.jsx` | Breadcrumb header, live AWS region and Nemotron readiness badge, primary tab navigation |
| `components/ScenarioList.jsx`, `Sparkline.jsx` | Keyboard-navigable scenario list with severity indicators, sparklines, and source badges |
| `components/TelemetryChart.jsx` | Responsive SVG chart with nice axis ticks, dashed threshold line, breach markers, and crosshair tooltips |
| `components/ReportView.jsx` | Grounded investigation report view with copyable ID/actions, timeline rail, evidence, citations, JSON export, and print |
| `components/HistoryView.jsx` | Searchable, filterable table across Simulation and Live AWS reports with drill-down |
| `components/RunbooksView.jsx` | Aggregated index of S3 Vectors cited runbooks linked back to citing reports |
