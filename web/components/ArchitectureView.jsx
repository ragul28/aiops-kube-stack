'use client';

import { useState } from 'react';
import {
  ArrowRight,
  Cpu,
  Database,
  DollarSign,
  GitBranch,
  Layers,
  Lock,
  Network,
  Search,
  Shield,
  Terminal,
} from 'lucide-react';

const ARCH_LAYERS = [
  {
    id: 'operator',
    title: 'Private Loopback Console',
    short: '127.0.0.1:8787',
    tag: 'Zero Public Ingress',
    icon: Terminal,
    summary:
      'Operators access the Next.js 16 Cloud OS console exclusively over an encrypted kubectl port-forward tunnel (scripts/review.sh) through the CIDR-restricted EKS API endpoint. No public ALB, NLB, or Ingress exists.',
    specs: [
      ['Entry URL', 'http://127.0.0.1:8787/ -> svc/sentinel:80 -> pod:8080'],
      ['Frontend Stack', 'Next.js 16 static export served same-origin by FastAPI'],
      ['Access Boundary', 'AWS SSO profile + EKS API restricted to operator /32 CIDR'],
    ],
  },
  {
    id: 'gitops',
    title: 'CI/CD & Flux GitOps',
    short: 'OIDC -> ECR -> Flux',
    tag: 'Immutable Digests',
    icon: GitBranch,
    summary:
      'GitHub Actions authenticates to AWS with branch-scoped OIDC (no static AWS keys), runs unit/Helm/kustomize/Docker checks, pushes an immutable @sha256 digest to private ECR, and commits the digest to gitops/sentinel/api.yaml. Flux v2 reconciles the cluster automatically.',
    specs: [
      ['IaC Roots', 'Terraform infra/cluster, infra/delivery, infra/gitops (12 tests)'],
      ['Registry', 'Private Amazon ECR with immutable @sha256 digest promotion'],
      ['Reconciler', 'Flux v2 (source-controller + kustomize-controller) in flux-system'],
    ],
  },
  {
    id: 'orchestrator',
    title: 'FastAPI Orchestrator & AWS Collector',
    short: 'CPU Node (t3.large)',
    tag: 'Read-Only Pod Identity',
    icon: Layers,
    summary:
      'Runs on the On-Demand CPU nodegroup with a dedicated EKS Pod Identity role and EC2 IMDS disabled. Coordinates Simulation drills, Live AWS CloudWatch/EC2/EKS/EBS/ECR/CloudTrail discovery, namespace-scoped K8s pod log reading, RAG retrieval, Wasmtime execution, and grounding validation.',
    specs: [
      ['Pod Security', 'runAsNonRoot, readOnlyRootFilesystem, capabilities drop ALL'],
      ['Concurrency', 'Bounded 2-worker executor (HTTP 429 on saturation)'],
      ['Live Telemetry', 'CloudWatch metrics, Spot price history, CloudTrail, K8s pod logs'],
    ],
  },
  {
    id: 'rag',
    title: 'Offline BGE Embeddings + S3 Vectors RAG',
    short: '384-dim Cosine Index',
    tag: 'Zero External Calls',
    icon: Search,
    summary:
      'FastEmbed BAAI/bge-small-en-v1.5 is baked into the container image (HF_HUB_OFFLINE=1). At startup, operational runbooks are embedded and upserted into Amazon S3 Vectors. Every investigation embeds scenario + evidence and retrieves top-K runbooks by cosine similarity.',
    specs: [
      ['Embedding Model', 'BAAI/bge-small-en-v1.5 (384 float32 dimensions, local offline)'],
      ['Vector Store', 'Amazon S3 Vectors bucket + cosine index (runbooks)'],
      ['Grounding Check', 'Every model citation_id must match S3 Vectors query output'],
    ],
  },
  {
    id: 'gpu',
    title: 'Nemotron 3.5 Lightning on Spot L40S GPU',
    short: 'vLLM :8000 (g6e.xlarge)',
    tag: 'Private ClusterIP',
    icon: Cpu,
    summary:
      'Dedicated Spot g6e.xlarge worker (48 GB NVIDIA L40S) runs vLLM v0.27.1 serving NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4 at a pinned Hugging Face revision with native tool calling (--enable-auto-tool-choice) over private ClusterIP http://nemotron:8000/v1.',
    specs: [
      ['Model', 'nvidia/NVIDIA-Nemotron-3.5-Lightning-30B-A3B-NVFP4 (pinned SHA)'],
      ['Serving Flags', 'max-model-len 8192, max-num-seqs 2, marlin MoE, tool calling'],
      ['Spot Economics', 'Live Spot quote saves ~35–40% vs On-Demand g6e.xlarge'],
    ],
  },
  {
    id: 'wasm',
    title: 'Wasmtime Zero-Import Tool Sandbox',
    short: '64 KiB · 0 Imports',
    tag: 'Deterministic Math',
    icon: Lock,
    summary:
      'When Nemotron invokes analyze_series, the backend runs an embedded WebAssembly (WAT) kernel in a fresh Wasmtime instance per call with a 64 KiB fixed memory cap, strict fuel budget, and zero host imports—no WASI, no filesystem, no network, and no AWS credentials.',
    specs: [
      ['Isolation', 'Fresh Store + Instance per tool call; zero host imports or WASI'],
      ['Resource Caps', '1 linear memory page (64 KiB) + bounded instruction fuel'],
      ['Verification', '23 dedicated unit tests verify overflow, NaN/Inf, fuel & isolation'],
    ],
  },
  {
    id: 'storage',
    title: 'S3 Immutable Evidence Archive & DynamoDB',
    short: 'Audit & History',
    tag: 'AES256 + Private',
    icon: Database,
    summary:
      'Completed investigations are archived as full self-contained JSON records (scenario snapshot, telemetry series, observations, runbook citations, Wasmtime output, and validated grounding IDs) in private AES256 S3 before publishing complete status in DynamoDB.',
    specs: [
      ['Evidence Archive', 's3://sentinelops-*-reports/reports/{id}.json (Public Access Blocked)'],
      ['State & History', 'DynamoDB PAY_PER_REQUEST with consistent reads'],
      ['Auditability', 'Full chain of custody paired with live AWS CloudTrail events'],
    ],
  },
];

const PIPELINE_STEPS = [
  { n: '01', title: 'Select Mode & Trigger', detail: 'Choose a Simulation incident or Live AWS resource telemetry stream and click Run investigation.' },
  { n: '02', title: 'Accept & Persist Running State', detail: 'FastAPI writes an initial running record to DynamoDB and returns HTTP 202 with a UUID.' },
  { n: '03', title: 'Collect Observations', detail: 'Loads either bundled synthetic observations or fresh live AWS CloudWatch, EC2, EKS, Spot, and DynamoDB snapshots.' },
  { n: '04', title: 'S3 Vectors RAG Retrieval', detail: 'FastEmbed embeds scenario + observations offline (384-dim) and queries S3 Vectors for top-K operational runbooks.' },
  { n: '05', title: 'Nemotron Native Tool Call', detail: 'vLLM on the Spot L40S GPU inspects the context and emits a structured native analyze_series function call.' },
  { n: '06', title: 'Wasmtime Isolated Execution', detail: 'A fresh zero-import WebAssembly instance computes exact peak, mean, and threshold breach counts.' },
  { n: '07', title: 'Grounded Synthesis & Validation', detail: 'Nemotron generates a JSON conclusion + advisory actions citing supplied evidence_ids and citation_ids; unknown IDs fail the run.' },
  { n: '08', title: 'S3 Evidence Archive & History', detail: 'Archives the complete snapshot + grounding metadata to S3 reports/{id}.json, then commits complete status to DynamoDB.' },
];

const PILLARS = [
  {
    icon: Cpu,
    title: 'AIOps & Incident Response',
    points: [
      '5 deterministic Simulation drills (batch, API 5xx, checkout latency, node OOM, egress burn)',
      '5 Live AWS telemetry streams (GPU ingress, GPU CPU, CPU worker, DynamoDB RCU, Spot cost run-rate)',
      'Correlating CloudWatch metrics + live EKS pod logs & K8s events per resource',
    ],
  },
  {
    icon: DollarSign,
    title: 'FinOps & Cost Anomaly',
    points: [
      'Full live AWS resource-to-cost map across EKS, Spot GPU, On-Demand CPU, EBS, ECR, and S3',
      'Real-time cross-AZ Spot price comparison via free ec2:DescribeSpotPriceHistory API',
      'One-click AI investigation of live hourly run-rate and Spot spread anomalies',
    ],
  },
  {
    icon: Shield,
    title: 'Security, Compliance & Audit',
    points: [
      '8 automated live controls mapped to CIS AWS, CIS EKS, SOC2, SLSA, and OWASP LLM',
      'Surfaces authentic live findings (e.g. unencrypted EBS root volumes, ECR tag mutability)',
      'Real-time AWS CloudTrail audit feed (read vs mutating API calls) + immutable S3 report archives',
    ],
  },
  {
    icon: Network,
    title: 'Zero-Trust Port & Network Chain',
    points: [
      'Browser -> 127.0.0.1:8787 (scripts/review.sh) -> CIDR-locked EKS API -> svc/sentinel:80 -> pod:8080',
      'FastAPI -> private ClusterIP http://nemotron:8000/v1 (GPU node never exposed externally)',
      'FastAPI -> AWS regional HTTPS :443 via EKS Pod Identity (IMDS disabled, zero static keys)',
    ],
  },
];

export default function ArchitectureView({ status, overview, security, onNavigate }) {
  const [selectedLayerId, setSelectedLayerId] = useState('gpu');
  const activeLayer = ARCH_LAYERS.find((l) => l.id === selectedLayerId) || ARCH_LAYERS[0];
  const ActiveIcon = activeLayer.icon;

  return (
    <div className="cloud-stack">
      {/* Executive Hero */}
      <section className="surface-panel">
        <div className="panel-head">
          <div>
            <div className="panel-kicker">
              <span className="source-badge source-badge--live">A-to-Z Platform Guide</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span className="mono">{status?.region || 'us-west-2'}</span>
              <span className="dot-sep" aria-hidden="true">·</span>
              <span className="mono">{status?.model || 'nemotron'}</span>
            </div>
            <h1 className="panel-title">SentinelOps Cloud OS — End-to-End Architecture &amp; Features</h1>
            <p className="panel-sub">
              A sovereign, private-by-default AI Cloud Operations platform running on Amazon EKS with hybrid CPU + Spot L40S GPU compute, S3 Vectors RAG, zero-import WebAssembly tool execution, Terraform IaC, and Flux GitOps.
            </p>
          </div>
          <div className="panel-actions">
            <button type="button" className="btn btn-secondary btn-sm" onClick={() => onNavigate('topology')}>
              <span>Open Topology &amp; Cost</span>
            </button>
            <button type="button" className="btn btn-primary btn-sm" onClick={() => onNavigate('investigations')}>
              <span>Run live investigation</span>
            </button>
          </div>
        </div>

        <div className="kpi-grid kpi-grid--4">
          <div className="kpi-card">
            <span className="kpi-label">Live LLM Engine</span>
            <span className="mono kpi-value">Nemotron 3.5</span>
            <span className="kpi-sub">30B-A3B NVFP4 · vLLM on Spot L40S</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">RAG Vector Store</span>
            <span className="mono kpi-value">S3 Vectors</span>
            <span className="kpi-sub">Offline BGE 384-dim cosine · 8 runbooks</span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Live Run-Rate</span>
            <span className="mono kpi-value">
              {overview?.summary?.hourly_usd ? `$${overview.summary.hourly_usd.toFixed(3)}/hr` : '~$1.57/hr'}
            </span>
            <span className="kpi-sub">
              {overview?.summary?.spot_savings_pct
                ? `${overview.summary.spot_savings_pct}% Spot GPU savings`
                : 'Spot g6e.xlarge vs On-Demand'}
            </span>
          </div>
          <div className="kpi-card">
            <span className="kpi-label">Live Compliance</span>
            <span className="mono kpi-value text-ready">
              {security?.summary ? `${security.summary.passed}/${security.summary.total} Pass` : '8 Controls'}
            </span>
            <span className="kpi-sub">Read-only AWS + Wasmtime zero-import</span>
          </div>
        </div>
      </section>

      {/* Interactive System Diagram + Drill-Down */}
      <section className="surface-panel" aria-label="Interactive system architecture">
        <div className="section-bar">
          <h2 className="section-bar-title">Interactive System Architecture (Click any layer to drill down)</h2>
          <span className="mono text-muted">7 core layers</span>
        </div>

        <div className="arch-diagram-wrap">
          <div className="arch-nodes-grid">
            {ARCH_LAYERS.map((layer, idx) => {
              const Icon = layer.icon;
              const isActive = layer.id === activeLayer.id;
              return (
                <button
                  key={layer.id}
                  type="button"
                  className={`arch-node ${isActive ? 'arch-node--active' : ''}`}
                  onClick={() => setSelectedLayerId(layer.id)}
                >
                  <div className="arch-node-top">
                    <span className="mono arch-step-num">0{idx + 1}</span>
                    <span className="pill pill--neutral">{layer.tag}</span>
                  </div>
                  <div className="arch-node-title">
                    <Icon size={15} className={isActive ? 'text-accent' : 'text-secondary'} />
                    <span>{layer.title}</span>
                  </div>
                  <div className="mono arch-node-short">{layer.short}</div>
                </button>
              );
            })}
          </div>

          <div className="arch-inspector">
            <div className="arch-inspector-head">
              <div className="arch-inspector-title">
                <ActiveIcon size={17} className="text-accent" />
                <h3>{activeLayer.title}</h3>
                <span className="pill pill--pass">{activeLayer.tag}</span>
              </div>
              <span className="mono text-muted">{activeLayer.short}</span>
            </div>
            <p className="arch-inspector-summary">{activeLayer.summary}</p>
            <div className="arch-specs">
              {activeLayer.specs.map(([k, v]) => (
                <div key={k} className="arch-spec-row">
                  <span className="arch-spec-key">{k}</span>
                  <span className="mono arch-spec-val">{v}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      </section>

      {/* A-to-Z Request Lifecycle */}
      <section className="surface-panel" aria-label="End-to-end investigation lifecycle">
        <div className="section-bar">
          <h2 className="section-bar-title">A-to-Z Investigation Lifecycle (Steps 01 → 08)</h2>
          <span className="text-muted section-bar-sub">Identical verified path for Simulation &amp; Live AWS</span>
        </div>
        <div className="lifecycle-grid">
          {PIPELINE_STEPS.map((step) => (
            <div key={step.n} className="lifecycle-card">
              <div className="lifecycle-head">
                <span className="mono lifecycle-num">{step.n}</span>
                <ArrowRight size={12} className="text-muted" />
                <span className="lifecycle-title">{step.title}</span>
              </div>
              <p className="lifecycle-detail">{step.detail}</p>
            </div>
          ))}
        </div>
      </section>

      {/* Holistic Cloud OS Pillars */}
      <section className="surface-panel" aria-label="Holistic Cloud OS capability matrix">
        <div className="section-bar">
          <h2 className="section-bar-title">Holistic Cloud OS Capabilities</h2>
          <span className="text-muted section-bar-sub">Ops · Cost · Security &amp; Compliance · Audit</span>
        </div>
        <div className="pillars-grid">
          {PILLARS.map((pillar) => {
            const Icon = pillar.icon;
            return (
              <div key={pillar.title} className="pillar-card">
                <div className="pillar-head">
                  <Icon size={16} className="text-accent" />
                  <h3>{pillar.title}</h3>
                </div>
                <ul className="pillar-list">
                  {pillar.points.map((pt) => (
                    <li key={pt}>{pt}</li>
                  ))}
                </ul>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}
