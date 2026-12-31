# Live AWS Sandbox Telemetry Mode

Add a read-only Live AWS telemetry mode alongside the existing five-scenario Simulation mode. Operators can toggle between Simulation and Live AWS in the private console to inspect real CloudWatch, EC2, EKS, and DynamoDB telemetry from the deployed AWS sandbox account and run the same Nemotron, S3 Vectors, Wasmtime, S3 archive, and DynamoDB investigation pipeline.

## Measurable Outcomes

1. `GET /api/scenarios` (default / `mode=simulation`) continues to return the five synthetic scenarios unchanged.
2. `GET /api/scenarios?mode=live` returns live read-only telemetry scenarios backed by real AWS CloudWatch metrics and EC2/EKS/DynamoDB metadata from the deployed cluster and account.
3. `POST /api/investigations` investigates any live scenario through S3 Vectors retrieval, Nemotron tool calling, isolated Wasmtime analysis, grounding validation, S3 evidence archival, and DynamoDB persistence.
4. IAM permissions added for live telemetry are strictly read-only (`cloudwatch:GetMetricData`, `ec2:DescribeInstances`, `eks:DescribeCluster`, `eks:DescribeNodegroup`, `dynamodb:DescribeTable`); no AWS mutations are allowed by the application or agent.
5. The Next.js console lets operators switch between Simulation and Live AWS modes, refresh live metrics, and filter History by source without regressions in existing tests or `scripts/test-sentinel.py`.
