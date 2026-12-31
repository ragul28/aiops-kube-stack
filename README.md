# SentinelOps AI

Investigate five simulated incidents using a private dashboard on EKS. Nemotron 3.5 Lightning requests a WebAssembly tool, evaluates the result against telemetry and runbooks retrieved from S3 Vectors, and recommends actions. The demo never changes the systems described in the incidents.

- [Architecture and UI design](docs/architecture.md)
- [Deploy, review and remove SentinelOps](docs/sentinelops.md)
- [Investigation API](docs/sentinel-api.md)
- [Spec and checks](specs/004-sentinelops/spec.md) and [Live AWS telemetry spec](specs/005-live-aws-telemetry/spec.md)

## Earlier infrastructure exercise

The original [CPU demand estimator](docs/start.md) and [CUDA smoke test](docs/verification.md) remain independent examples. Their [Terraform walkthrough](docs/terraform.md) uses a separate deployment path. Keep their state separate from SentinelOps.
