# Cloud OS Console Design Plan

- **Least-privilege read-only IAM (`infra/cluster/storage.tf`)**: Extend `sentinel-telemetry-readonly` with strictly read-only AWS calls (`ec2:DescribeVolumes`, `ec2:DescribeSecurityGroups`, `ec2:DescribeSubnets`, `ec2:DescribeVpcs`, `ec2:DescribeSpotPriceHistory`, `cloudtrail:LookupEvents`, scoped `s3:ListBucket`/`GetBucketEncryption`/`GetPublicAccessBlock`, scoped `ecr:DescribeRepositories`/`DescribeImages`). Zero paid Cost Explorer calls; Spot prices come free from `DescribeSpotPriceHistory`.
- **Namespace-scoped K8s log RBAC (`infra/gitops/bootstrap/templates/sync.yaml` + `gitops/sentinel/api.yaml`)**: Grant `ServiceAccount sentinel` read-only `get`/`list` on `pods`, `pods/log`, and `events` solely within namespace `sentinel` so the API reads live `nemotron` and `sentinel` pod logs over the in-cluster HTTPS API with `httpx`.
- **Backend (`sentinel/live_aws.py`, `sentinel/server.py`)**:
  - Add `live-cost-runrate` scenario charting live 24h AWS cluster hourly run-rate (real `g6e.xlarge` Spot price history + EKS control plane + `t3.large` + EBS) with a baseline anomaly threshold.
  - Enrich every live scenario with `correlating_metrics` (secondary live CloudWatch summaries) and `logs` (live pod logs + CloudTrail events filtered for that resource).
  - Add `GET /api/cloud/overview` (resource topology, hourly/monthly cost breakdown, Spot AZ price comparison, anomaly status), `GET /api/cloud/security` (real automated compliance checks + CloudTrail audit feed), and `GET /api/cloud/logs` (live pod logs, K8s events, and CloudTrail stream).
  - Add a `live-cost-security` runbook to `sentinel/scenarios.py` for S3 Vectors RAG retrieval on live Spot cost & security findings.
- **Dark Theme Next.js Console (`web/`)**:
  - Obsidian dark palette (`#09090B` canvas, `#111114` surfaces, `#18181C` elevated, `#27272A` borders, `#F4F4F5` primary ink, `#A1A1AA` secondary, `#3B82F6` telemetry accent, `#22C55E` emerald, `#F59E0B` amber, `#EF4444` danger).
  - Six clean top-level tabs: `Investigations`, `Topology & Cost`, `Security & Audit`, `History`, `Runbooks`, `Architecture`.
  - Correlating metrics strip and expandable live AWS/K8s resource logs panel directly inside `Investigations` for Live AWS scenarios.
  - Interactive clickable A-to-Z Architecture walkthrough (`ArchitectureView.jsx`) with clean SVG system diagram, step-by-step data flow, port chain, RAG explainer, and security boundary table.
