"""Synthetic realistic incident scenarios, evidence, and runbooks for SentinelOps.

All metrics, observations, timestamps, and operational artifacts in this module
are self-contained simulations with no external actions or dependencies outside
the Python standard library.
"""

from __future__ import annotations

from typing import Any

SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "batch",
        "title": "Settlement batch failures",
        "service": "ledger-batch-etl",
        "severity": "high",
        "summary": "The nightly settlement job is falling behind. Retries and the dead-letter queue are growing while checkpoints stall.",
        "unit": "%",
        "metric": "Failure rate",
        "series": [
            0.3, 0.4, 0.2, 0.5, 0.4, 0.3, 0.6, 0.4,
            0.5, 0.3, 0.4, 0.7, 0.5, 0.4, 0.3, 0.6,
            0.5, 0.4, 0.6, 0.5, 0.7, 0.8, 0.6, 0.9,
            1.4, 2.3, 3.8, 6.4, 11.2, 17.8, 24.5, 31.2,
            36.8, 41.4, 44.2, 43.1, 42.6, 40.9, 39.5, 38.7,
            37.9, 38.4, 39.1, 37.6, 36.2, 35.8, 34.9, 34.1,
        ],
        "threshold": 5.0,
    },
    {
        "id": "api",
        "title": "Gateway 5xx surge",
        "service": "edge-api-gateway",
        "severity": "critical",
        "summary": "Clients are seeing more HTTP 502 and 503 responses from the edge gateway. Authentication failures rose in the same window.",
        "unit": "%",
        "metric": "5xx responses",
        "series": [
            0.12, 0.10, 0.14, 0.11, 0.15, 0.13, 0.09, 0.12,
            0.16, 0.14, 0.11, 0.18, 0.15, 0.13, 0.17, 0.14,
            0.19, 0.21, 0.18, 0.24, 0.45, 1.12, 3.40, 7.85,
            12.60, 16.40, 19.20, 21.80, 22.40, 21.90, 20.70, 19.85,
            18.90, 19.40, 20.10, 19.60, 18.75, 18.20, 17.90, 18.30,
            17.60, 16.95, 16.40, 15.80, 15.20, 14.90, 14.60, 14.10,
        ],
        "threshold": 2.0,
    },
    {
        "id": "latency",
        "title": "Slow checkout requests",
        "service": "checkout-order-svc",
        "severity": "high",
        "summary": "The slowest checkout requests now take over a second. Database wait times rose even as the order rate held steady.",
        "unit": "ms",
        "metric": "P99 latency",
        "series": [
            96.0, 104.0, 112.0, 98.0, 108.0, 115.0, 102.0, 118.0,
            121.0, 109.0, 114.0, 126.0, 119.0, 111.0, 124.0, 129.0,
            117.0, 132.0, 128.0, 135.0, 141.0, 146.0, 178.0, 234.0,
            312.0, 465.0, 690.0, 940.0, 1185.0, 1420.0, 1650.0, 1810.0,
            1840.0, 1790.0, 1720.0, 1685.0, 1640.0, 1590.0, 1615.0, 1570.0,
            1520.0, 1480.0, 1455.0, 1410.0, 1390.0, 1365.0, 1340.0, 1310.0,
        ],
        "threshold": 350.0,
    },
    {
        "id": "infra",
        "title": "Node memory pressure",
        "service": "k8s-infra-nodes",
        "severity": "critical",
        "summary": "Kubernetes workers report memory pressure. Several pods have restarted or been evicted.",
        "unit": "%",
        "metric": "Memory used",
        "series": [
            54.2, 55.0, 54.8, 55.6, 56.1, 55.9, 56.7, 57.2,
            56.8, 57.5, 58.1, 58.4, 59.0, 59.6, 60.2, 60.9,
            61.7, 62.8, 65.1, 67.8, 70.4, 73.2, 75.9, 78.6,
            81.3, 83.7, 86.2, 88.5, 90.4, 92.1, 93.8, 95.1,
            96.4, 97.2, 94.6, 95.9, 97.1, 97.8, 95.2, 96.3,
            97.4, 96.8, 95.5, 96.7, 97.5, 96.9, 96.1, 96.6,
        ],
        "threshold": 85.0,
    },
    {
        "id": "cost",
        "title": "Egress spend spike",
        "service": "finops-cloud-egress",
        "severity": "high",
        "summary": "Hourly network charges have crossed the budget threshold. Cross-zone traffic is climbing without a matching increase in customer requests.",
        "unit": "USD/hr",
        "metric": "Hourly spend",
        "series": [
            37.2, 38.4, 36.8, 39.1, 40.5, 38.9, 41.2, 39.7,
            42.0, 40.8, 41.6, 43.1, 42.4, 41.9, 43.8, 44.2,
            43.5, 45.0, 46.1, 45.6, 47.8, 64.0, 95.5, 148.0,
            215.0, 286.0, 342.0, 388.0, 412.5, 426.0, 431.5, 428.0,
            419.5, 415.0, 422.0, 418.5, 409.0, 414.0, 406.5, 398.0,
            402.5, 395.0, 389.5, 384.0, 379.0, 374.5, 368.0, 362.0,
        ],
        "threshold": 120.0,
    },
]

EVIDENCE: dict[str, list[dict[str, str]]] = {
    "batch": [
        {
            "id": "ev-batch-1",
            "source": "scheduler",
            "text": (
                "[2026-03-14T14:22:05Z] Simulation batch scheduler launched "
                "nightly settlement ETL run batch-20260314-01 across 16 "
                "ledger-batch-etl worker partitions ingesting upstream parquet files."
            ),
        },
        {
            "id": "ev-batch-2",
            "source": "logs",
            "text": (
                "[2026-03-14T14:25:18Z] ledger-batch-etl worker-07 failed schema "
                "validation on partition p20260314_04: unexpected null "
                "currency_code in parquet row group 14; record pushed to retry queue."
            ),
        },
        {
            "id": "ev-batch-3",
            "source": "metrics",
            "text": (
                "[2026-03-14T14:28:40Z] batch_settlement_failure_rate crossed "
                "5.0% threshold, climbing to 44.2% as poison parquet records "
                "exhausted max retry backoff and filled settlement deadletter queue to 1,840 messages."
            ),
        },
        {
            "id": "ev-batch-4",
            "source": "pipeline",
            "text": (
                "[2026-03-14T14:31:12Z] ETL checkpoint lag on ledger-batch-etl "
                "reached 22 minutes; downstream ledger reconciliation backfill "
                "stalled waiting for a clean partition commit."
            ),
        },
        {
            "id": "ev-batch-5",
            "source": "schema-audit",
            "text": (
                "[2026-03-14T14:15:00Z] Simulated upstream partner feed v4.2 "
                "introduced nullable currency_code column in parquet export "
                "without schema contract bump; no code changes deployed to ledger-batch-etl."
            ),
        },
    ],
    "api": [
        {
            "id": "ev-api-1",
            "source": "deploy",
            "text": (
                "[2026-03-14T14:19:30Z] Simulation release pipeline shifted 25% "
                "of edge-api-gateway ingress traffic to canary revision "
                "gw-2026.03.14-rc3 updating OAuth JWT verification middleware."
            ),
        },
        {
            "id": "ev-api-2",
            "source": "logs",
            "text": (
                "[2026-03-14T14:21:14Z] edge-api-gateway canary instances logged "
                "4,320 HTTP 502 Bad Gateway errors: failed to fetch upstream JWKS "
                "signing key URI due to mismatched OAuth issuer header."
            ),
        },
        {
            "id": "ev-api-3",
            "source": "metrics",
            "text": (
                "[2026-03-14T14:22:50Z] api_gateway_5xx_rate breached 2.0% "
                "threshold, peaking at 22.4% on /v2/payments and /v2/sessions "
                "REST API endpoints with HTTP 502 and 503 responses."
            ),
        },
        {
            "id": "ev-api-4",
            "source": "alerts",
            "text": (
                "[2026-03-14T14:24:05Z] Circuit breaker tripped on upstream "
                "auth-token-verifier service after bearer JWT validation error "
                "ratio exceeded 15% across edge-api-gateway ingress."
            ),
        },
        {
            "id": "ev-api-5",
            "source": "traces",
            "text": (
                "[2026-03-14T14:26:19Z] Distributed API traces show 99.9% HTTP "
                "200 OK responses on prior stable revision gw-2026.03.12-prod "
                "while 88% of canary requests fail inside the JWT auth filter."
            ),
        },
    ],
    "latency": [
        {
            "id": "ev-latency-1",
            "source": "db-profiler",
            "text": (
                "[2026-03-14T14:23:10Z] Postgres query planner switched SELECT on "
                "orders_cart_items to full sequential scan (4.8M rows) after new "
                "catalog promotion filter bypassed the existing single-column index."
            ),
        },
        {
            "id": "ev-latency-2",
            "source": "metrics",
            "text": (
                "[2026-03-14T14:25:45Z] checkout_p99_latency_ms exceeded 350.0 ms "
                "threshold and surged to 1,840 ms as mean SQL query execution "
                "time jumped from 14 ms to 620 ms."
            ),
        },
        {
            "id": "ev-latency-3",
            "source": "logs",
            "text": (
                "[2026-03-14T14:27:02Z] checkout-order-svc logged 1,290 database "
                "connection pool exhaustion timeouts waiting over 500 ms for idle "
                "PgBouncer connections."
            ),
        },
        {
            "id": "ev-latency-4",
            "source": "db-locks",
            "text": (
                "[2026-03-14T14:29:18Z] Postgres pg_stat_activity reported 74 "
                "active checkout queries blocked on row lock contention while "
                "read replica lag stayed below 80 ms."
            ),
        },
        {
            "id": "ev-latency-5",
            "source": "traces",
            "text": (
                "[2026-03-14T14:31:40Z] Slow checkout request spans spent 91% of "
                "total duration inside postgres.query and pool.acquire calls; "
                "checkout-order-svc CPU utilization stayed under 28%."
            ),
        },
    ],
    "infra": [
        {
            "id": "ev-infra-1",
            "source": "k8s-events",
            "text": (
                "[2026-03-14T14:18:22Z] Simulation cluster rolled out "
                "telemetry-collector DaemonSet image v2.9.0 with an unbounded "
                "in-memory ring buffer across the k8s-infra-nodes pool."
            ),
        },
        {
            "id": "ev-infra-2",
            "source": "metrics",
            "text": (
                "[2026-03-14T14:26:10Z] node_memory_utilization_pct crossed 85.0% "
                "threshold on 9 of 12 Kubernetes infra nodes, climbing steadily "
                "to 97.8% RSS memory saturation."
            ),
        },
        {
            "id": "ev-infra-3",
            "source": "kubelet",
            "text": (
                "[2026-03-14T14:29:44Z] Kubelet raised MemoryPressure condition "
                "on node-prod-04 through node-prod-11 and began evicting "
                "BestEffort workload pods."
            ),
        },
        {
            "id": "ev-infra-4",
            "source": "kernel",
            "text": (
                "[2026-03-14T14:32:09Z] Kernel cgroup OOMKill terminated "
                "container telemetry-collector-agent (exit code 137) 14 times; "
                "container heap RSS grew 180 MB per minute after every restart."
            ),
        },
        {
            "id": "ev-infra-5",
            "source": "infra-audit",
            "text": (
                "[2026-03-14T14:34:51Z] Pod manifest inspection confirmed "
                "telemetry-collector DaemonSet omitted cgroup memory limits, "
                "allowing the heap leak to starve co-located Kubernetes nodes."
            ),
        },
    ],
    "cost": [
        {
            "id": "ev-cost-1",
            "source": "billing",
            "text": (
                "[2026-03-14T14:21:00Z] Simulation FinOps billing metering "
                "detected hourly_egress_spend_usd surging past 120.0 USD/hr "
                "budget threshold toward 431.5 USD/hr projected daily burn."
            ),
        },
        {
            "id": "ev-cost-2",
            "source": "netflow",
            "text": (
                "[2026-03-14T14:23:35Z] VPC NAT flow logs attributed 89% of "
                "outbound data transfer volume (4.6 TB/hr) to cross-zone object "
                "storage bucket synchronization between us-east-1a and eu-west-1."
            ),
        },
        {
            "id": "ev-cost-3",
            "source": "config-audit",
            "text": (
                "[2026-03-14T14:17:42Z] Object storage bucket policy change "
                "enabled bidirectional bucket replication without a path "
                "exclusion filter, creating an infinite mirror copy loop."
            ),
        },
        {
            "id": "ev-cost-4",
            "source": "finops-alert",
            "text": (
                "[2026-03-14T14:27:15Z] Monthly cloud cost forecast climbed by "
                "$9,800 within 40 minutes while compute and storage capacity "
                "billing line items remained flat within 2% of baseline."
            ),
        },
        {
            "id": "ev-cost-5",
            "source": "quota",
            "text": (
                "[2026-03-14T14:30:04Z] NAT egress bandwidth approached soft "
                "FinOps spending quota with 14,200 redundant object transfers "
                "per minute targeting the archive-media-replica bucket."
            ),
        },
    ],
}

RUNBOOKS: list[dict[str, str]] = [
    {
        "id": "batch",
        "title": "Runbook: Settlement Batch ETL Job Failure & Poison Partition Recovery",
        "text": (
            "Diagnosis: Inspect ledger-batch-etl worker logs, scheduler run "
            "status, and deadletter queue depth to isolate failing settlement "
            "batch ETL partitions. Confirm whether schema validation errors or "
            "malformed parquet records caused poison retry loops and checkpoint "
            "lag across batch workers. Safe Mitigation: Pause the nightly "
            "settlement batch scheduler to halt cascading retries, quarantine "
            "malformed parquet partitions into a staging prefix, and apply "
            "strict schema filtering before resuming worker concurrency in "
            "bounded batches. Avoid deleting deadletter messages until "
            "quarantined records are audited. Validation: Replay a single "
            "sample backfill partition, verify batch_settlement_failure_rate "
            "drops below 5.0%, confirm checkpoint lag clears, and verify clean "
            "ledger reconciliation."
        ),
    },
    {
        "id": "api",
        "title": "Runbook: API Gateway 5xx Surge & Auth Canary Rollback",
        "text": (
            "Diagnosis: Segment api_gateway_5xx_rate by ingress revision and "
            "REST API endpoint to determine whether HTTP 502 and 503 errors "
            "correlate with a recent canary rollout. Inspect edge-api-gateway "
            "logs and traces for upstream auth circuit breaker trips, OAuth "
            "issuer mismatches, or JWT JWKS token verification failures. Safe "
            "Mitigation: Execute an immediate traffic shift to rollback the "
            "failing canary revision and route 100% of ingress traffic to the "
            "last known stable gateway build. Reset tripped upstream auth "
            "circuit breakers once canary instances drain, preserving request "
            "logs for post-incident review. Validation: Verify "
            "api_gateway_5xx_rate returns below 2.0%, confirm bearer JWT "
            "endpoints return HTTP 200 OK, and monitor gateway health."
        ),
    },
    {
        "id": "latency",
        "title": "Runbook: Checkout P99 Latency & Postgres Query Pool Contention",
        "text": (
            "Diagnosis: Examine checkout_p99_latency_ms spans, Postgres "
            "pg_stat_activity, and slow query explain plans to distinguish "
            "application stalls from database bottlenecks. Check for sequential "
            "scans caused by missing composite indexes, row lock contention, "
            "and PgBouncer connection pool exhaustion timeouts. Safe "
            "Mitigation: Route eligible catalog and cart lookup queries to a "
            "healthy read replica, enable conservative statement timeouts to "
            "stop runaway sequential scans, and create the required Postgres "
            "composite index concurrently using non-blocking DDL so active "
            "checkout transactions remain unblocked. Avoid abruptly restarting "
            "primary database pools under peak load. Validation: Confirm "
            "explain plans use the new index, connection pool wait times drop "
            "to zero, and checkout_p99_latency_ms stabilizes below 350.0 ms."
        ),
    },
    {
        "id": "infra",
        "title": "Runbook: Kubernetes Infra Node Memory Pressure & DaemonSet OOMKill Recovery",
        "text": (
            "Diagnosis: Inspect node_memory_utilization_pct, kubelet "
            "MemoryPressure conditions, and kernel cgroup OOMKill exit code "
            "137 events across Kubernetes infra cluster nodes. Rank container "
            "RSS consumption per node to identify whether a leaking DaemonSet "
            "or unbounded pod heap is driving node memory saturation and pod "
            "evictions. Safe Mitigation: Cordon the highest-pressure Kubernetes "
            "nodes to block new scheduling, revert the leaking "
            "telemetry-collector DaemonSet image to the prior bounded release, "
            "and enforce strict cgroup memory limits on the container manifest. "
            "Perform rolling restarts rather than simultaneous cluster-wide "
            "terminations. Validation: Confirm node_memory_utilization_pct "
            "falls below 85.0%, MemoryPressure conditions clear, OOMKill "
            "restart counts stop climbing, and evicted pods reschedule cleanly."
        ),
    },
    {
        "id": "cost",
        "title": "Runbook: Cloud Egress Cost Anomaly & NAT Transfer Burn Containment",
        "text": (
            "Diagnosis: Break down hourly_egress_spend_usd in FinOps billing "
            "records by SKU, VPC NAT router, and object storage bucket to "
            "isolate the cost burn driver. Correlate NAT transfer flow logs "
            "with recent bucket configuration audits to spot unintended "
            "cross-zone replication loops or missing key exclusion rules "
            "driving abnormal USD egress spend. Safe Mitigation: Suspend the "
            "misconfigured bidirectional object storage replication rule, "
            "enforce explicit path exclusion filters, and direct intra-region "
            "bucket transfers over private VPC storage peering instead of "
            "billable NAT routers. Apply temporary FinOps bandwidth quotas to "
            "cap budget burn without disrupting customer reads. Validation: "
            "Confirm hourly_egress_spend_usd drops below 120.0 USD/hr, "
            "outbound NAT transfer volume normalizes, and monthly cost "
            "forecast stabilizes."
        ),
    },
    {
        "id": "live-gpu",
        "title": "Runbook: EKS Spot GPU Node Ingress, Weight Loading & CPU Overhead",
        "text": (
            "Diagnosis: Inspect AWS/EC2 NetworkIn and CPUUtilization for the "
            "EKS Spot g6e GPU worker alongside vLLM pod logs and Kubernetes "
            "events. Distinguish expected cold-start model weight downloads "
            "(multi-GB NetworkIn bursts and transient CPU spikes during "
            "safetensors shard loading) from sustained host CPU saturation "
            "or Spot interruption restarts. Safe Mitigation: Avoid restarting "
            "the Nemotron vLLM pod while safetensors shards are loading; "
            "verify /weights ephemeral storage headroom, check nvidia-device-plugin "
            "health, and confirm Spot capacity status in the EKS gpu nodegroup. "
            "Validation: Confirm NetworkIn drops to baseline after vLLM /health "
            "passes, CPUUtilization settles below 20%, and inference requests "
            "complete cleanly."
        ),
    },
    {
        "id": "live-eks-storage",
        "title": "Runbook: EKS CPU Worker & DynamoDB Investigation Store Health",
        "text": (
            "Diagnosis: Review AWS/EC2 CPUUtilization on the On-Demand EKS CPU "
            "worker and AWS/DynamoDB ConsumedReadCapacityUnits and "
            "SuccessfulRequestLatency for the sentinelops-investigations table. "
            "Correlate read capacity spikes with dashboard polling, history "
            "table scans, or concurrent investigation workflows, and confirm "
            "CPU node utilization stays clear of throttling for FastAPI, "
            "FastEmbed, Wasmtime, and Flux controllers. Safe Mitigation: "
            "Keep DynamoDB in PAY_PER_REQUEST billing mode, verify bounded "
            "client polling intervals and S3 report archive writes, and inspect "
            "Flux reconciliation status if pod restarts increase CPU load. "
            "Validation: Confirm CPU worker utilization stays below 60%, "
            "DynamoDB PutItem latency remains under 20 ms, and /health reports ready."
        ),
    },
    {
        "id": "live-cost-security",
        "title": "Runbook: EKS Spot GPU Cost Run-Rate, Cross-AZ Pricing & Compliance Posture",
        "text": (
            "Diagnosis: Compare live AWS EC2 Spot price history for g6e.xlarge "
            "across availability zones against the hourly cluster run-rate "
            "budget (EKS control plane, On-Demand CPU node, gp3 EBS volumes, "
            "and Spot GPU worker). Correlate run-rate spikes with Spot market "
            "tightening or attached volume growth, and review Security & Audit "
            "posture for unencrypted EBS volumes, ECR scan settings, and "
            "unexpected CloudTrail write events. Safe Mitigation: Keep the GPU "
            "nodegroup on Spot with multiple g6e instance types or shift to "
            "lower-priced AZs during scheduled maintenance, tear down the "
            "sandbox when not under review, and enable EBS default encryption "
            "for future worker nodes. Validation: Confirm hourly run-rate "
            "stays below $1.75/hr, Spot savings remain above 25% vs On-Demand, "
            "and CloudTrail shows no unauthorized write mutations."
        ),
    },
]
