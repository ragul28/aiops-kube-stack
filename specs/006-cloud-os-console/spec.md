# Holistic Cloud OS Console (Dark Theme, Correlating Metrics & Logs, Cost Map, Security & Audit, Architecture Explainer)

Upgrade SentinelOps into a dark-themed Cloud OS operations console covering Operations, Cost & Anomaly Detection, Security & Compliance, Audit Trail, and an interactive A-to-Z Architecture walkthrough.

## Measurable Outcomes

1. **Correlating metrics & live logs**: Live AWS scenarios include correlating CloudWatch metrics (`CPUUtilization`, `NetworkIn`, `NetworkOut`, `EBSReadBytes`, `EBSWriteBytes`, DynamoDB read/write/latency) plus real AWS CloudTrail audit events and live read-only Kubernetes pod logs/events (`sentinel`, `nemotron`).
2. **AWS Resource & Cost Map + Cost Anomaly**: `GET /api/cloud/overview` returns real live AWS resource topology (VPC, subnets, EKS, nodegroups, EC2 instances, EBS volumes, ECR, S3, S3 Vectors, DynamoDB) with live hourly/monthly run-rate estimates driven by real AWS Spot price history (`ec2:DescribeSpotPriceHistory`), plus a live `live-cost-runrate` scenario that feeds cost anomalies directly into Nemotron + Wasmtime + S3 Vectors.
3. **Security, Compliance & Audit**: `GET /api/cloud/security` evaluates real live security checks (S3 Public Access Block, S3 encryption, EKS API CIDR restriction, EBS volume encryption, VPC security group ingress, ECR posture, Pod Identity & Wasmtime isolation) and returns live AWS CloudTrail audit events alongside SentinelOps investigation archives.
4. **Interactive A-to-Z Architecture Page**: Built-in **Architecture** view explains every component, data flow, port mapping, RAG pipeline, Wasmtime sandbox, and security boundary so operators can present the platform end to end.
5. **Modern Dark UI/UX**: Full dark theme across all views (`Investigations`, `Topology & Cost`, `Security & Audit`, `History`, `Runbooks`, `Architecture`) with zero console errors, zero horizontal overflow, and full backward compatibility with `scripts/test-sentinel.py`.
