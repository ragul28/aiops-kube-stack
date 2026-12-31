# Live AWS Telemetry Design Plan

- **IAM**: Extend `aws_iam_role_policy.sentinel` in `infra/cluster/storage.tf` with a dedicated read-only telemetry statement (`cloudwatch:GetMetricData`, `ec2:DescribeInstances`, `eks:DescribeCluster`, `eks:DescribeNodegroup`, `dynamodb:DescribeTable`). Verify with Terraform plan assertions in `infra/cluster/hybrid.tftest.hcl`.
- **Collector (`sentinel/live_aws.py`)**: Query live EKS cluster metadata, nodegroups, running cluster EC2 instances (`tag:eks:cluster-name=<cluster>`), DynamoDB table status, and a 2-hour CloudWatch `GetMetricData` window (`Period=60` / `300`) to synthesize up to four live scenarios:
  - `live-gpu-ingress`: Spot GPU node `NetworkIn` (`MB/min`, threshold `500 MB`)
  - `live-gpu-cpu`: Spot GPU node `CPUUtilization` (`%`, threshold `20%`)
  - `live-cpu-node`: On-Demand CPU node `CPUUtilization` (`%`, threshold `60%`)
  - `live-dynamodb`: `sentinelops-investigations` `ConsumedReadCapacityUnits` (`RCU`, threshold `15 RCU`)
- **Runbooks**: Add two live-AWS operational runbooks (`live-gpu`, `live-eks-storage`) to `sentinel/scenarios.py` so S3 Vectors retrieval returns targeted guidance for live EKS GPU and storage investigations while preserving rank-1 precision on all five synthetic simulation scenarios.
- **API (`sentinel/server.py`)**: Keep `/api/scenarios` backward-compatible (`mode=simulation` default; `mode=live` fetches live AWS snapshots). Tag every scenario and report with `source` (`"simulation"` or `"live"`). On `POST /api/investigations` for a `live-*` scenario, capture a fresh live snapshot (series + real AWS evidence records) and run the identical investigation workflow.
- **UI (`web/`)**: Add a clean `Simulation` / `Live AWS` segmented switcher in `Dashboard.jsx` (and dynamic breadcrumb in `TopChrome.jsx`), a live-telemetry refresh button, source tags in `ReportView.jsx`, and a source filter in `HistoryView.jsx`.
