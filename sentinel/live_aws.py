"""Read-only live AWS telemetry collector for SentinelOps sandbox investigations.

Collects real CloudWatch metrics and read-only EC2, EKS, and DynamoDB metadata
from the deployed AWS sandbox account without performing any cloud mutations.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import logging
import math
from threading import Lock
from time import monotonic
from typing import Any

import boto3
from botocore.config import Config

LOGGER = logging.getLogger(__name__)
CACHE_TTL_SECONDS = 20.0
MAX_SAMPLES = 48


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _clean_series(values: list[float], scale: float = 1.0) -> list[float]:
    cleaned = [round(float(v) * scale, 2) for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    if not cleaned:
        return [0.0]
    return cleaned[-MAX_SAMPLES:]


def _severity(series: list[float], threshold: float) -> str:
    peak = max(series)
    if peak > threshold * 1.5:
        return "critical"
    if peak > threshold:
        return "high"
    if peak > threshold * 0.5:
        return "medium"
    return "low"


def _tag_map(instance: dict[str, Any]) -> dict[str, str]:
    return {tag["Key"]: tag["Value"] for tag in instance.get("Tags") or [] if "Key" in tag and "Value" in tag}


def _describe_instance_line(instance: dict[str, Any], nodegroup: str) -> str:
    instance_id = instance.get("InstanceId", "unknown")
    itype = instance.get("InstanceType", "unknown")
    az = (instance.get("Placement") or {}).get("AvailabilityZone", "unknown")
    lifecycle = instance.get("InstanceLifecycle") or "on-demand"
    private_ip = instance.get("PrivateIpAddress", "unknown")
    launched = instance.get("LaunchTime")
    launch_str = launched.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ") if isinstance(launched, datetime) else str(launched or "unknown")
    return (
        f"Live EC2 worker {instance_id} ({itype}, {lifecycle}) in nodegroup {nodegroup} "
        f"running in {az} with private IP {private_ip}; launched {launch_str}."
    )


class LiveTelemetry:
    """Fetches read-only AWS CloudWatch, EC2, EKS, and DynamoDB telemetry."""

    def __init__(self, settings, session=None):
        self.settings = settings
        self.cluster = settings.cluster or settings.table.removesuffix("-investigations") or "sentinelops"
        config = Config(connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 3})
        aws = session or boto3.session.Session(region_name=settings.region)
        self.ec2 = aws.client("ec2", config=config)
        self.eks = aws.client("eks", config=config)
        self.cloudwatch = aws.client("cloudwatch", config=config)
        self.dynamodb = aws.client("dynamodb", config=config)
        self._lock = Lock()
        self._cached_at = 0.0
        self._cache: tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]] | None = None

    def _safe_cluster(self) -> dict[str, Any]:
        try:
            return self.eks.describe_cluster(name=self.cluster).get("cluster") or {}
        except Exception:
            LOGGER.warning("Could not describe EKS cluster %s", self.cluster, exc_info=True)
            return {}

    def _safe_nodegroup(self, name: str) -> dict[str, Any]:
        try:
            return self.eks.describe_nodegroup(clusterName=self.cluster, nodegroupName=name).get("nodegroup") or {}
        except Exception:
            LOGGER.warning("Could not describe EKS nodegroup %s/%s", self.cluster, name, exc_info=True)
            return {}

    def _safe_table(self) -> dict[str, Any]:
        try:
            return self.dynamodb.describe_table(TableName=self.settings.table).get("Table") or {}
        except Exception:
            LOGGER.warning("Could not describe DynamoDB table %s", self.settings.table, exc_info=True)
            return {}

    def _cluster_instances(self) -> dict[str, dict[str, Any]]:
        response = self.ec2.describe_instances(
            Filters=[
                {"Name": "tag:eks:cluster-name", "Values": [self.cluster]},
                {"Name": "instance-state-name", "Values": ["running"]},
            ]
        )
        by_group: dict[str, dict[str, Any]] = {}
        for reservation in response.get("Reservations") or []:
            for instance in reservation.get("Instances") or []:
                tags = _tag_map(instance)
                group = tags.get("eks:nodegroup-name") or "worker"
                if group not in by_group:
                    by_group[group] = instance
        return by_group

    def collect(self, force: bool = False) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]]:
        with self._lock:
            if not force and self._cache is not None and (monotonic() - self._cached_at) < CACHE_TTL_SECONDS:
                return self._cache

        collected_at = _utc_now()
        end = datetime.now(UTC)
        start = end - timedelta(hours=2)

        instances = self._cluster_instances()
        cluster_info = self._safe_cluster()
        table_info = self._safe_table()
        nodegroups = {name: self._safe_nodegroup(name) for name in instances}

        gpu = instances.get("gpu")
        cpu = instances.get("cpu")

        queries: list[dict[str, Any]] = []
        if gpu:
            gid = gpu["InstanceId"]
            queries.extend(
                [
                    {
                        "Id": "gpu_net_in",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": "NetworkIn",
                                "Dimensions": [{"Name": "InstanceId", "Value": gid}],
                            },
                            "Period": 60,
                            "Stat": "Sum",
                        },
                    },
                    {
                        "Id": "gpu_cpu",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": "CPUUtilization",
                                "Dimensions": [{"Name": "InstanceId", "Value": gid}],
                            },
                            "Period": 60,
                            "Stat": "Average",
                        },
                    },
                ]
            )
        if cpu:
            cid = cpu["InstanceId"]
            queries.extend(
                [
                    {
                        "Id": "cpu_cpu",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": "CPUUtilization",
                                "Dimensions": [{"Name": "InstanceId", "Value": cid}],
                            },
                            "Period": 60,
                            "Stat": "Average",
                        },
                    },
                    {
                        "Id": "cpu_net_out",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": "NetworkOut",
                                "Dimensions": [{"Name": "InstanceId", "Value": cid}],
                            },
                            "Period": 60,
                            "Stat": "Sum",
                        },
                    },
                ]
            )
        if self.settings.table:
            queries.extend(
                [
                    {
                        "Id": "ddb_rcu",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/DynamoDB",
                                "MetricName": "ConsumedReadCapacityUnits",
                                "Dimensions": [{"Name": "TableName", "Value": self.settings.table}],
                            },
                            "Period": 60,
                            "Stat": "Sum",
                        },
                    },
                    {
                        "Id": "ddb_lat",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/DynamoDB",
                                "MetricName": "SuccessfulRequestLatency",
                                "Dimensions": [
                                    {"Name": "TableName", "Value": self.settings.table},
                                    {"Name": "Operation", "Value": "PutItem"},
                                ],
                            },
                            "Period": 60,
                            "Stat": "Average",
                        },
                    },
                ]
            )

        metrics_by_id: dict[str, list[float]] = {}
        if queries:
            resp = self.cloudwatch.get_metric_data(
                MetricDataQueries=queries,
                StartTime=start,
                EndTime=end,
                ScanBy="TimestampAscending",
            )
            for result in resp.get("MetricDataResults") or []:
                metrics_by_id[result["Id"]] = list(result.get("Values") or [])

        cluster_status = cluster_info.get("status", "UNKNOWN")
        cluster_version = cluster_info.get("version", "unknown")
        cluster_line = (
            f"Live EKS cluster {self.cluster} in {self.settings.region} reports status {cluster_status} "
            f"(Kubernetes {cluster_version}); snapshot captured at {collected_at}."
        )

        scenarios: list[dict[str, Any]] = []
        evidence_by_id: dict[str, list[dict[str, str]]] = {}

        if gpu:
            gid = gpu["InstanceId"]
            g_ng = nodegroups.get("gpu") or {}
            g_cap = g_ng.get("capacityType") or (gpu.get("InstanceLifecycle") or "spot").upper()
            g_status = g_ng.get("status", "ACTIVE")
            g_scaling = g_ng.get("scalingConfig") or {}
            ng_line = (
                f"EKS nodegroup gpu status is {g_status} ({g_cap}, desired={g_scaling.get('desiredSize', 1)}, "
                f"min={g_scaling.get('minSize', 0)}, max={g_scaling.get('maxSize', 1)}), hosting vLLM Nemotron 3.5 Lightning."
            )

            raw_net = metrics_by_id.get("gpu_net_in", [])
            net_series = _clean_series(raw_net, scale=1.0 / 1_048_576.0)
            net_threshold = 500.0
            scenarios.append(
                {
                    "id": "live-gpu-ingress",
                    "title": "GPU node network ingress",
                    "service": f"eks-gpu-node ({gid})",
                    "severity": _severity(net_series, net_threshold),
                    "summary": (
                        f"Real AWS CloudWatch EC2 NetworkIn for Spot GPU worker {gid} ({gpu.get('InstanceType', 'g6e.xlarge')}) "
                        f"in {self.settings.region}. Captures container pulls and Nemotron NVFP4 weight downloads."
                    ),
                    "unit": "MB/min",
                    "metric": "Network ingress",
                    "series": net_series,
                    "threshold": net_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                }
            )
            evidence_by_id["live-gpu-ingress"] = [
                {"id": "ev-live-gpu-ingress-1", "source": "eks-cluster", "text": cluster_line},
                {"id": "ev-live-gpu-ingress-2", "source": "eks-nodegroup", "text": ng_line},
                {"id": "ev-live-gpu-ingress-3", "source": "ec2-instance", "text": _describe_instance_line(gpu, "gpu")},
                {
                    "id": "ev-live-gpu-ingress-4",
                    "source": "cloudwatch",
                    "text": (
                        f"AWS/EC2 NetworkIn (Sum, 60s period, last 2h) for {gid}: {len(raw_net)} raw CloudWatch "
                        f"datapoints, peak {max(net_series):.2f} MB/min, latest {net_series[-1]:.2f} MB/min against "
                        f"a {net_threshold:.1f} MB/min review threshold."
                    ),
                },
            ]

            raw_gcpu = metrics_by_id.get("gpu_cpu", [])
            gcpu_series = _clean_series(raw_gcpu)
            gcpu_threshold = 20.0
            scenarios.append(
                {
                    "id": "live-gpu-cpu",
                    "title": "GPU worker CPU load",
                    "service": f"eks-gpu-node ({gid})",
                    "severity": _severity(gcpu_series, gcpu_threshold),
                    "summary": (
                        f"Real AWS CloudWatch EC2 CPUUtilization for Spot GPU worker {gid} ({gpu.get('InstanceType', 'g6e.xlarge')}) "
                        "reflecting checkpoint shard loading and vLLM host scheduling."
                    ),
                    "unit": "%",
                    "metric": "CPU utilization",
                    "series": gcpu_series,
                    "threshold": gcpu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                }
            )
            evidence_by_id["live-gpu-cpu"] = [
                {"id": "ev-live-gpu-cpu-1", "source": "eks-cluster", "text": cluster_line},
                {"id": "ev-live-gpu-cpu-2", "source": "eks-nodegroup", "text": ng_line},
                {"id": "ev-live-gpu-cpu-3", "source": "ec2-instance", "text": _describe_instance_line(gpu, "gpu")},
                {
                    "id": "ev-live-gpu-cpu-4",
                    "source": "cloudwatch",
                    "text": (
                        f"AWS/EC2 CPUUtilization (Average, 60s period, last 2h) for {gid}: {len(raw_gcpu)} raw "
                        f"CloudWatch datapoints, peak {max(gcpu_series):.2f}%, latest {gcpu_series[-1]:.2f}% against "
                        f"a {gcpu_threshold:.1f}% threshold."
                    ),
                },
            ]

        if cpu:
            cid = cpu["InstanceId"]
            c_ng = nodegroups.get("cpu") or {}
            c_cap = c_ng.get("capacityType") or "ON_DEMAND"
            c_status = c_ng.get("status", "ACTIVE")
            raw_ccpu = metrics_by_id.get("cpu_cpu", [])
            ccpu_series = _clean_series(raw_ccpu)
            ccpu_threshold = 60.0
            raw_cout = metrics_by_id.get("cpu_net_out", [])
            cout_peak_mb = max(_clean_series(raw_cout, scale=1.0 / 1_048_576.0))
            scenarios.append(
                {
                    "id": "live-cpu-node",
                    "title": "CPU worker node load",
                    "service": f"eks-cpu-node ({cid})",
                    "severity": _severity(ccpu_series, ccpu_threshold),
                    "summary": (
                        f"Real AWS CloudWatch EC2 CPUUtilization for On-Demand CPU node {cid} ({cpu.get('InstanceType', 't3.large')}) "
                        "running SentinelOps FastAPI, BGE embeddings, Wasmtime, and Flux controllers."
                    ),
                    "unit": "%",
                    "metric": "CPU utilization",
                    "series": ccpu_series,
                    "threshold": ccpu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                }
            )
            evidence_by_id["live-cpu-node"] = [
                {"id": "ev-live-cpu-node-1", "source": "eks-cluster", "text": cluster_line},
                {
                    "id": "ev-live-cpu-node-2",
                    "source": "eks-nodegroup",
                    "text": f"EKS nodegroup cpu status is {c_status} ({c_cap}), hosting SentinelOps API, Flux v2, and CoreDNS.",
                },
                {"id": "ev-live-cpu-node-3", "source": "ec2-instance", "text": _describe_instance_line(cpu, "cpu")},
                {
                    "id": "ev-live-cpu-node-4",
                    "source": "cloudwatch",
                    "text": (
                        f"AWS/EC2 CPUUtilization (Average, 60s period, last 2h) for {cid}: {len(raw_ccpu)} raw "
                        f"datapoints, peak {max(ccpu_series):.2f}%, latest {ccpu_series[-1]:.2f}%; peak NetworkOut "
                        f"in the same window was {cout_peak_mb:.2f} MB/min."
                    ),
                },
            ]

        if self.settings.table:
            raw_rcu = metrics_by_id.get("ddb_rcu", [])
            rcu_series = _clean_series(raw_rcu)
            rcu_threshold = 15.0
            raw_lat = metrics_by_id.get("ddb_lat", [])
            lat_text = (
                f"PutItem SuccessfulRequestLatency averaged {sum(raw_lat) / len(raw_lat):.2f} ms across {len(raw_lat)} samples."
                if raw_lat
                else "No PutItem latency samples emitted in the last 2h window."
            )
            billing = (table_info.get("BillingModeSummary") or {}).get("BillingMode", "PAY_PER_REQUEST")
            table_status = table_info.get("TableStatus", "ACTIVE")
            item_count = table_info.get("ItemCount", 0)
            size_bytes = table_info.get("TableSizeBytes", 0)
            scenarios.append(
                {
                    "id": "live-dynamodb",
                    "title": "Investigation store throughput",
                    "service": f"dynamodb/{self.settings.table}",
                    "severity": _severity(rcu_series, rcu_threshold),
                    "summary": (
                        f"Real AWS CloudWatch DynamoDB ConsumedReadCapacityUnits for table {self.settings.table} "
                        f"in {self.settings.region}, tracking investigation history scans and live polling reads."
                    ),
                    "unit": "RCU",
                    "metric": "Read capacity",
                    "series": rcu_series,
                    "threshold": rcu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                }
            )
            evidence_by_id["live-dynamodb"] = [
                {"id": "ev-live-dynamodb-1", "source": "eks-cluster", "text": cluster_line},
                {
                    "id": "ev-live-dynamodb-2",
                    "source": "dynamodb-table",
                    "text": (
                        f"DynamoDB table {self.settings.table} status is {table_status} (billing={billing}, "
                        f"approximate item_count={item_count}, table_size_bytes={size_bytes})."
                    ),
                },
                {
                    "id": "ev-live-dynamodb-3",
                    "source": "cloudwatch",
                    "text": (
                        f"AWS/DynamoDB ConsumedReadCapacityUnits (Sum, 60s period, last 2h) for {self.settings.table}: "
                        f"{len(raw_rcu)} raw datapoints, peak {max(rcu_series):.2f} RCU, latest {rcu_series[-1]:.2f} RCU "
                        f"against a {rcu_threshold:.1f} RCU review threshold."
                    ),
                },
                {"id": "ev-live-dynamodb-4", "source": "cloudwatch", "text": lat_text},
            ]

        result_pair = (scenarios, evidence_by_id)
        with self._lock:
            self._cache = result_pair
            self._cached_at = monotonic()
        return result_pair

    def snapshot(self, scenario_id: str) -> tuple[dict[str, Any], list[dict[str, str]]] | None:
        scenarios, evidence_by_id = self.collect(force=True)
        for scenario in scenarios:
            if scenario["id"] == scenario_id:
                return scenario, evidence_by_id.get(scenario_id, [])
        return None
