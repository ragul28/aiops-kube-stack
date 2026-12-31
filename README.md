# SentinelOps AI

Investigate five simulated incidents using a private dashboard on EKS. Nemotron 3.5 Lightning requests a WebAssembly tool, evaluates the result against telemetry and runbooks retrieved from S3 Vectors, and recommends actions. The demo never changes the systems described in the incidents.

- [Architecture and UI design](docs/architecture.md)
- [Deploy, review and remove SentinelOps](docs/sentinelops.md)
- [Investigation API](docs/sentinel-api.md)
- [Spec and checks](specs/004-sentinelops/spec.md) and [Live AWS telemetry spec](specs/005-live-aws-telemetry/spec.md)
- [Scaling and Spot replacement](docs/scaling.md)
- [Investigation queue and recovery](docs/queue.md)
- [Terraform state and recovery](docs/state.md)
