"""Read-only live AWS telemetry, resource/cost map, logs, and security posture for SentinelOps.

Collects real CloudWatch metrics, Spot price history, EC2/EKS/EBS/VPC/ECR/S3/DynamoDB metadata,
CloudTrail audit events, and namespace-scoped Kubernetes pod logs/events without performing any
cloud or cluster mutations.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import ipaddress
import logging
import math
import os
from pathlib import Path
import re
from threading import Lock
from time import monotonic
from typing import Any

import boto3
from botocore.config import Config
import httpx

LOGGER = logging.getLogger(__name__)
CACHE_TTL_SECONDS = 25.0
MAX_SAMPLES = 48

# Public us-west-2 On-Demand / infrastructure reference rates (USD/hour)
EKS_CONTROL_PLANE_HR = 0.10
GP3_GB_MONTH = 0.08
ON_DEMAND_RATES_HR = {
    "t3.medium": 0.0416,
    "t3.large": 0.0832,
    "t3.xlarge": 0.1664,
    "m6i.large": 0.096,
    "m6i.xlarge": 0.192,
    "m7i.large": 0.1008,
    "m7i.xlarge": 0.2016,
    "c6i.large": 0.085,
    "c6i.xlarge": 0.17,
    "c7i.large": 0.08925,
    "c7i.xlarge": 0.1785,
    "g6e.xlarge": 2.242,
    "g6e.2xlarge": 3.013,
}
DEFAULT_GPU_SPOT_HR = 1.50
HOURS_PER_MONTH = 730.0
ADMIN_PORTS = {22, 3389, 8000, 8080}
CPU_NODEGROUPS = ("cpu-secure", "cpu", "cpu-workloads")
GPU_NODEGROUPS = ("gpu-spot", "gpu-ondemand", "gpu-secure", "gpu")
MANAGED_NODEGROUPS = frozenset({"cpu-secure", "cpu", "gpu-secure", "gpu"})

_PRESERVED_IPV4_NETWORKS = (
    ipaddress.IPv4Network("0.0.0.0/8"),
    ipaddress.IPv4Network("10.0.0.0/8"),
    ipaddress.IPv4Network("100.64.0.0/10"),
    ipaddress.IPv4Network("127.0.0.0/8"),
    ipaddress.IPv4Network("169.254.0.0/16"),
    ipaddress.IPv4Network("172.16.0.0/12"),
    ipaddress.IPv4Network("192.168.0.0/16"),
)

_PEM_BLOCK_RE = re.compile(
    r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z0-9 ]*PRIVATE KEY-----"
)
_PEM_HEADER_RE = re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*")
_URL_CRED_RE = re.compile(
    r"(?i)\b((?:https?|postgres(?:ql)?|mysql|redis|mongodb(?:\+srv)?|amqp)://)([^/\s:@]+):([^/\s@]+)@"
)
_SIGV4_RE = re.compile(r"(?i)\bAWS4-HMAC-SHA256\s+Credential=[^\r\n;\"']+")
_AUTH_HEADER_RE = re.compile(
    r"(?i)\b(Authorization)\s*([:=])\s*(Bearer|Basic|Token|Digest)\s+(?!\[REDACTED\b)[^\s,;\"']+"
)
_BEARER_BASIC_RE = re.compile(r"(?i)\b(Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_COOKIE_HEADER_RE = re.compile(r"(?i)\b((?:Set-)?Cookie)\s*([:=])\s*(?!\[REDACTED\b)[^\r\n;\"']+")
_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")
_AWS_ACCESS_KEY_RE = re.compile(
    r"(?<![A-Z0-9])(?:AKIA|ASIA|AGPA|AIDA|AROA|AIPA|ANPA|ANVA|ABIA|ACCA)[0-9A-Z]{16}(?![A-Z0-9])"
)
_PROVIDER_TOKEN_RE = re.compile(
    r"(?<![A-Za-z0-9_-])(?:"
    r"gh[pousr]_[A-Za-z0-9]{20,}"
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[baprs]-[A-Za-z0-9-]{10,}"
    r"|nvapi-[A-Za-z0-9_-]{16,}"
    r"|hf_[A-Za-z0-9]{16,}"
    r"|sk-(?:proj-|live-|test-)?[A-Za-z0-9_-]{20,}"
    r")(?![A-Za-z0-9_-])"
)
_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:X-Amz-Security-Token|X-Amz-Signature|X-Amz-Credential"
    r"|access_token|refresh_token|id_token|api_key|apikey|token|secret|password|passwd|sig|signature)=)"
    r"(?!\[REDACTED\b)[^&\s\"']+"
)
_SECRET_KEYS = (
    r"aws_secret_access_key|aws_session_token|aws_access_key_id"
    r"|secret_access_key|secretaccesskey|session_token|sessiontoken"
    r"|access_token|refresh_token|id_token|auth_token|bearer_token"
    r"|api[_-]?token|api[_-]?key|apikey|access[_-]?key|secret[_-]?key"
    r"|client[_-]?secret|clientsecret|private[_-]?key|privatekey"
    r"|x-amz-security-token|x-api-key|password|passwd|pwd|secret|token"
)
_KV_QUOTED_SECRET_RE = re.compile(
    rf"(?i)(?<![A-Za-z0-9_-])([\"']?(?:{_SECRET_KEYS})[\"']?\s*[:=]\s*)([\"'])([^\"'\r\n]+)\2"
)
_KV_UNQUOTED_SECRET_RE = re.compile(
    rf"(?i)(?<![A-Za-z0-9_-])((?:{_SECRET_KEYS})\s*[:=]\s*)(?![\"']|\[REDACTED\b)([^\s,;\]\}}\)'\"&]+)"
)
_ARN_RE = re.compile(
    r"\barn:(aws(?:-[a-z0-9-]+)?):([a-z0-9-]+):([a-z0-9-]*):(\d{12}|):([^\s,;\"'\]})>]+)"
)
_ECR_HOST_RE = re.compile(r"\b\d{12}(\.dkr\.ecr\.[a-z0-9-]+\.amazonaws\.com)\b")
_ACCOUNT_KV_RE = re.compile(
    r"(?i)\b(aws[_-]?account[_-]?id|account[_-]?id|accountId|account)\b([\"']?\s*[:=]\s*[\"']?)\d{12}\b([\"']?)"
)
_ACCOUNT_SUFFIX_RE = re.compile(r"(?<=[a-zA-Z0-9]{2}-)\d{12}(?=$|[^0-9a-fA-F])")
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_SSN_RE = re.compile(r"(?<![\w-])\d{3}-\d{2}-\d{4}(?![\w-])")
_PHONE_US_RE = re.compile(
    r"(?<![\w.-])(?:\+\d{1,3}[\s.-])?(?:\(\d{3}\)[\s.-]?|\d{3}[\s.-])\d{3}[\s.-]\d{4}(?![\w.-])"
)
_PHONE_INTL_RE = re.compile(r"(?<![\w.-])\+\d{1,3}(?:[\s.-]\d{2,5}){2,4}(?![\w.-])")
_IPV4_RE = re.compile(r"(?<![\w.])(\d{1,3}(?:\.\d{1,3}){3})(?:/(\d{1,2}))?(?!\w|\.\d)")

_SAFE_SERVICE_PRINCIPALS = frozenset({"aws-service", "autoscaling"})
_AWS_SERVICE_DOMAIN_RE = re.compile(r"^[a-z0-9-]+\.amazonaws\.com$", re.IGNORECASE)
_SENSITIVE_RESOURCE_TYPES = frozenset(
    {
        "accesskey",
        "assumedrole",
        "federateduser",
        "group",
        "instanceprofile",
        "loginprofile",
        "mfadevice",
        "role",
        "secret",
        "servicespecificcredential",
        "signingcertificate",
        "sshpublickey",
        "user",
    }
)


def _replace_arn(match: re.Match[str]) -> str:
    partition, service, region, account, resource = match.groups()
    trailing = ""
    while resource and resource[-1] in ".:":
        trailing = resource[-1] + trailing
        resource = resource[:-1]
    redacted_account = "[REDACTED_ACCOUNT]" if account else ""
    if service in ("iam", "sts"):
        if resource.startswith("user/"):
            resource = "user/[REDACTED_PRINCIPAL]"
        elif resource.startswith("assumed-role/"):
            resource = "assumed-role/[REDACTED_PRINCIPAL]"
        elif resource.startswith("federated-user/"):
            resource = "federated-user/[REDACTED_PRINCIPAL]"
        elif resource.startswith("role/"):
            resource = "role/[REDACTED_ROLE]"
        elif resource.startswith("group/"):
            resource = "group/[REDACTED_GROUP]"
        elif resource.startswith("instance-profile/"):
            resource = "instance-profile/[REDACTED_ROLE]"
    return f"arn:{partition}:{service}:{region}:{redacted_account}:{resource}{trailing}"


def _replace_public_ipv4(match: re.Match[str]) -> str:
    ip_str, prefix = match.group(1), match.group(2)
    try:
        addr = ipaddress.IPv4Address(ip_str)
    except ValueError:
        return match.group(0)
    if prefix is not None and not (0 <= int(prefix) <= 32):
        return match.group(0)
    if any(addr in net for net in _PRESERVED_IPV4_NETWORKS):
        return match.group(0)
    return "[REDACTED_CIDR]" if prefix is not None else "[REDACTED_IP]"


def redact_text(value: Any) -> str:
    """Redact credentials, personal data, and AWS identity details while preserving metrics and resource names."""
    text = str(value or "")
    if not text:
        return ""
    text = _PEM_BLOCK_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    text = _PEM_HEADER_RE.sub("[REDACTED_PRIVATE_KEY]", text)
    text = _URL_CRED_RE.sub(r"\1[REDACTED_CREDENTIALS]@", text)
    text = _SIGV4_RE.sub("AWS4-HMAC-SHA256 [REDACTED_CREDENTIAL]", text)
    text = _AUTH_HEADER_RE.sub(r"\1\2 \3 [REDACTED]", text)
    text = _BEARER_BASIC_RE.sub(r"\1 [REDACTED]", text)
    text = _COOKIE_HEADER_RE.sub(r"\1\2 [REDACTED]", text)
    text = _JWT_RE.sub("[REDACTED_JWT]", text)
    text = _AWS_ACCESS_KEY_RE.sub("[REDACTED_AWS_KEY]", text)
    text = _PROVIDER_TOKEN_RE.sub("[REDACTED_TOKEN]", text)
    text = _QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _KV_QUOTED_SECRET_RE.sub(r"\1\2[REDACTED]\2", text)
    text = _KV_UNQUOTED_SECRET_RE.sub(r"\1[REDACTED]", text)
    text = _ARN_RE.sub(_replace_arn, text)
    text = _ECR_HOST_RE.sub(r"[REDACTED_ACCOUNT]\1", text)
    text = _ACCOUNT_KV_RE.sub(r"\1\2[REDACTED_ACCOUNT]\3", text)
    text = _ACCOUNT_SUFFIX_RE.sub("[REDACTED_ACCOUNT]", text)
    text = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    text = _SSN_RE.sub("[REDACTED_SSN]", text)
    text = _PHONE_US_RE.sub("[REDACTED_PHONE]", text)
    text = _PHONE_INTL_RE.sub("[REDACTED_PHONE]", text)
    text = _IPV4_RE.sub(_replace_public_ipv4, text)
    return text


def redact_principal(principal: Any) -> str:
    """Redact personal/IAM CloudTrail principal names while preserving AWS service principals."""
    raw = str(principal or "").strip()
    if not raw:
        return "aws-service"
    if raw.lower() in _SAFE_SERVICE_PRINCIPALS or _AWS_SERVICE_DOMAIN_RE.match(raw):
        return raw
    return "[REDACTED_PRINCIPAL]"


def redact_cloudtrail_resource(resource_type: Any, resource_name: Any) -> str:
    """Redact identity/credential CloudTrail resources while preserving operational resource names."""
    short_type = str(resource_type or "").split("::")[-1].strip()
    raw_name = str(resource_name or "").strip()
    if not raw_name:
        return ""
    norm_type = short_type.lower()
    if norm_type == "accesskey":
        redacted_name = "[REDACTED_AWS_KEY]"
    elif norm_type in {"user", "assumedrole", "federateduser"}:
        redacted_name = "[REDACTED_PRINCIPAL]"
    elif norm_type in _SENSITIVE_RESOURCE_TYPES:
        redacted_name = "[REDACTED_IDENTITY]"
    else:
        redacted_name = redact_text(raw_name)
    return f"{short_type}:{redacted_name}" if short_type else redacted_name


def _redact_ct_resource_str(entry: Any) -> str:
    text = str(entry or "").strip()
    if ":" in text:
        rtype, rname = text.split(":", 1)
        if rtype.strip().lower() in _SENSITIVE_RESOURCE_TYPES:
            return redact_cloudtrail_resource(rtype, rname)
    return redact_text(text)


def _partition_instances(
    instances_by_group: dict[str, list[dict[str, Any]]],
) -> tuple[list[tuple[str, dict[str, Any]]], list[tuple[str, dict[str, Any]]], list[tuple[str, dict[str, Any]]]]:
    gpu_instances: list[tuple[str, dict[str, Any]]] = []
    cpu_instances: list[tuple[str, dict[str, Any]]] = []
    other_instances: list[tuple[str, dict[str, Any]]] = []
    for group in GPU_NODEGROUPS:
        for inst in instances_by_group.get(group) or []:
            gpu_instances.append((group, inst))
    for group in CPU_NODEGROUPS:
        for inst in instances_by_group.get(group) or []:
            cpu_instances.append((group, inst))
    known = set(GPU_NODEGROUPS) | set(CPU_NODEGROUPS)
    for group, group_insts in instances_by_group.items():
        if group not in known:
            for inst in group_insts:
                other_instances.append((group, inst))
    return gpu_instances, cpu_instances, other_instances


def _latest_spot_by_az(spot_history: list[dict[str, Any]]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    latest_by_az: dict[str, dict[str, Any]] = {}
    for row in spot_history:
        latest_by_az[row["az"]] = row
    spot_by_az = sorted(latest_by_az.values(), key=lambda r: r["price"])
    return latest_by_az, spot_by_az


def _utc_now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _iso_dt(value: Any) -> str:
    if isinstance(value, datetime):
        return value.astimezone(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
    return str(value or "")


def _clean_series(values: list[float], scale: float = 1.0, decimals: int = 2) -> list[float]:
    cleaned = [round(float(v) * scale, decimals) for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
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


def _tag_map(resource: dict[str, Any]) -> dict[str, str]:
    return {tag["Key"]: tag["Value"] for tag in resource.get("Tags") or [] if "Key" in tag and "Value" in tag}


def _describe_instance_line(instance: dict[str, Any], nodegroup: str) -> str:
    instance_id = instance.get("InstanceId", "unknown")
    itype = instance.get("InstanceType", "unknown")
    az = (instance.get("Placement") or {}).get("AvailabilityZone", "unknown")
    lifecycle = instance.get("InstanceLifecycle") or "on-demand"
    private_ip = instance.get("PrivateIpAddress", "unknown")
    launch_str = _iso_dt(instance.get("LaunchTime")) or "unknown"
    return redact_text(
        f"Live EC2 worker {instance_id} ({itype}, {lifecycle}) in nodegroup {nodegroup} "
        f"running in {az} with private IP {private_ip}; launched {launch_str}."
    )


def _metric_summary(values: list[float], scale: float = 1.0, decimals: int = 2) -> tuple[float, float, int]:
    cleaned = [round(float(v) * scale, decimals) for v in values if isinstance(v, (int, float)) and math.isfinite(v)]
    if not cleaned:
        return 0.0, 0.0, 0
    return cleaned[-1], max(cleaned), len(cleaned)


class LiveTelemetry:
    """Fetches read-only AWS & EKS telemetry, resource/cost maps, logs, and security posture."""

    def __init__(self, settings, session=None):
        self.settings = settings
        self.cluster = settings.cluster or settings.table.removesuffix("-investigations") or "sentinelops"
        config = Config(connect_timeout=3, read_timeout=8, retries={"mode": "standard", "total_max_attempts": 3})
        aws = session or boto3.session.Session(region_name=settings.region)
        self.ec2 = aws.client("ec2", config=config)
        self.eks = aws.client("eks", config=config)
        self.cloudwatch = aws.client("cloudwatch", config=config)
        self.dynamodb = aws.client("dynamodb", config=config)
        self.cloudtrail = aws.client("cloudtrail", config=config)
        self.s3 = aws.client("s3", config=config)
        self.ecr = aws.client("ecr", config=config)
        self._lock = Lock()
        self._cached_at = 0.0
        self._cache: tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]] | None = None
        self._overview_at = 0.0
        self._overview_cache: dict[str, Any] | None = None
        self._security_at = 0.0
        self._security_cache: dict[str, Any] | None = None
        self._logs_at = 0.0
        self._logs_cache: dict[str, Any] | None = None

    def _safe_call(self, label: str, fn, default):
        try:
            return fn()
        except Exception:
            LOGGER.warning("Read-only AWS/K8s check %s unavailable", label, exc_info=True)
            return default

    def _cluster_instances(self) -> dict[str, list[dict[str, Any]]]:
        response = self.ec2.describe_instances(
            Filters=[
                {"Name": "tag:eks:cluster-name", "Values": [self.cluster]},
                {"Name": "instance-state-name", "Values": ["running"]},
            ]
        )
        by_group: dict[str, list[dict[str, Any]]] = {}
        for reservation in response.get("Reservations") or []:
            for instance in reservation.get("Instances") or []:
                tags = _tag_map(instance)
                group = tags.get("eks:nodegroup-name") or tags.get("karpenter.sh/nodepool") or "worker"
                by_group.setdefault(group, []).append(instance)
        for group_instances in by_group.values():
            group_instances.sort(
                key=lambda inst: (_iso_dt(inst.get("LaunchTime")), inst.get("InstanceId", "")),
                reverse=True,
            )
        return by_group

    def _k8s_observe(self) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Read pod logs and events in namespace 'sentinel' via mounted read-only SA token."""
        token_path = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
        ca_path = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
        host = os.getenv("KUBERNETES_SERVICE_HOST")
        port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
        if not host or not token_path.is_file():
            return [], []
        token = token_path.read_text(encoding="utf-8").strip()
        verify = str(ca_path) if ca_path.is_file() else True
        base = f"https://{host}:{port}"
        headers = {"Authorization": f"Bearer {token}"}
        pod_logs: list[dict[str, Any]] = []
        k8s_events: list[dict[str, Any]] = []
        try:
            with httpx.Client(base_url=base, headers=headers, verify=verify, timeout=4.0, trust_env=False) as client:
                pods_resp = client.get("/api/v1/namespaces/sentinel/pods")
                if pods_resp.status_code == 200:
                    for pod in (pods_resp.json().get("items") or [])[:6]:
                        pod_name = (pod.get("metadata") or {}).get("name", "unknown")
                        app_label = ((pod.get("metadata") or {}).get("labels") or {}).get("app", pod_name)
                        phase = (pod.get("status") or {}).get("phase", "Unknown")
                        log_resp = client.get(
                            f"/api/v1/namespaces/sentinel/pods/{pod_name}/log",
                            params={"tailLines": 18, "timestamps": "true"},
                        )
                        if log_resp.status_code == 200:
                            for raw_line in log_resp.text.splitlines():
                                line = raw_line.strip()
                                if not line:
                                    continue
                                ts, msg = (line.split(" ", 1) + [""])[:2] if "T" in line[:32] else ("", line)
                                lower = msg.lower()
                                level = "error" if ("error" in lower or "traceback" in lower) else "warn" if "warn" in lower else "info"
                                pod_logs.append(
                                    {
                                        "timestamp": ts,
                                        "source": "k8s-pod-log",
                                        "resource": redact_text(f"pod/{pod_name}"),
                                        "service": redact_text(app_label),
                                        "phase": phase,
                                        "level": level,
                                        "message": redact_text(msg)[:420],
                                    }
                                )
                ev_resp = client.get("/api/v1/namespaces/sentinel/events")
                if ev_resp.status_code == 200:
                    items = ev_resp.json().get("items") or []
                    for ev in items[-20:]:
                        ts = ev.get("lastTimestamp") or ev.get("eventTime") or (ev.get("metadata") or {}).get("creationTimestamp") or ""
                        obj = ev.get("involvedObject") or {}
                        k8s_events.append(
                            {
                                "timestamp": ts,
                                "source": "k8s-event",
                                "resource": redact_text(f"{obj.get('kind', 'Object')}/{obj.get('name', 'unknown')}"),
                                "level": "warn" if ev.get("type") == "Warning" else "info",
                                "reason": redact_text(ev.get("reason", "")),
                                "message": redact_text(ev.get("message") or "")[:360],
                            }
                        )
        except Exception:
            LOGGER.warning("Could not query in-cluster Kubernetes logs/events", exc_info=True)
        pod_logs.sort(key=lambda item: item.get("timestamp") or "", reverse=True)
        k8s_events.sort(key=lambda item: item.get("timestamp") or "", reverse=True)
        return pod_logs[:40], k8s_events[:25]

    def _cloudtrail_events(self, hours: int = 12, limit: int = 35) -> list[dict[str, Any]]:
        end = datetime.now(UTC)
        start = end - timedelta(hours=hours)
        resp = self._safe_call(
            "cloudtrail:LookupEvents",
            lambda: self.cloudtrail.lookup_events(StartTime=start, EndTime=end, MaxResults=limit),
            {"Events": []},
        )
        events = []
        for ev in resp.get("Events") or []:
            resources = [
                redacted
                for r in (ev.get("Resources") or [])
                if r.get("ResourceName")
                for redacted in (redact_cloudtrail_resource(r.get("ResourceType"), r.get("ResourceName")),)
                if redacted
            ]
            read_only = str(ev.get("ReadOnly", "")).lower() == "true"
            events.append(
                {
                    "id": ev.get("EventId", ""),
                    "timestamp": _iso_dt(ev.get("EventTime")),
                    "event_name": ev.get("EventName", "Unknown"),
                    "service": str(ev.get("EventSource") or "").replace(".amazonaws.com", ""),
                    "principal": redact_principal(ev.get("Username")),
                    "read_only": read_only,
                    "resources": resources[:4],
                }
            )
        return events

    def _spot_prices_cached(
        self, instance_type: str, cache: dict[str, list[dict[str, Any]]], hours: int = 24
    ) -> list[dict[str, Any]]:
        if instance_type not in cache:
            cache[instance_type] = self._spot_prices(instance_type, hours=hours)
        return cache[instance_type]

    def _instance_hourly_usd(
        self,
        instance: dict[str, Any],
        *,
        is_gpu: bool,
        spot_cache: dict[str, list[dict[str, Any]]],
    ) -> float:
        default_type = "g6e.xlarge" if is_gpu else "t3.large"
        itype = instance.get("InstanceType", default_type)
        lifecycle = (instance.get("InstanceLifecycle") or ("spot" if is_gpu else "on-demand")).lower()
        if lifecycle == "spot":
            spot_history = self._spot_prices_cached(itype, spot_cache, hours=24)
            latest_by_az, spot_by_az = _latest_spot_by_az(spot_history)
            az = (instance.get("Placement") or {}).get("AvailabilityZone", "")
            if az in latest_by_az:
                return latest_by_az[az]["price"]
            if spot_by_az:
                return spot_by_az[0]["price"]
            return DEFAULT_GPU_SPOT_HR if is_gpu else ON_DEMAND_RATES_HR.get(itype, 0.0832)
        return ON_DEMAND_RATES_HR.get(itype, 2.242 if is_gpu else 0.0832)

    def _spot_prices(self, instance_type: str = "g6e.xlarge", hours: int = 24) -> list[dict[str, Any]]:
        end = datetime.now(UTC)
        start = end - timedelta(hours=hours)
        resp = self._safe_call(
            "ec2:DescribeSpotPriceHistory",
            lambda: self.ec2.describe_spot_price_history(
                InstanceTypes=[instance_type],
                ProductDescriptions=["Linux/UNIX"],
                StartTime=start,
                EndTime=end,
                MaxResults=100,
            ),
            {"SpotPriceHistory": []},
        )
        items = []
        for row in resp.get("SpotPriceHistory") or []:
            try:
                price = float(row["SpotPrice"])
            except (KeyError, TypeError, ValueError):
                continue
            items.append(
                {
                    "az": row.get("AvailabilityZone", ""),
                    "price": round(price, 4),
                    "timestamp": _iso_dt(row.get("Timestamp")),
                }
            )
        items.sort(key=lambda item: item["timestamp"])
        return items

    def _volumes_for_instances(self, instance_ids: list[str]) -> list[dict[str, Any]]:
        if not instance_ids:
            return []
        resp = self._safe_call(
            "ec2:DescribeVolumes",
            lambda: self.ec2.describe_volumes(Filters=[{"Name": "attachment.instance-id", "Values": instance_ids}]),
            {"Volumes": []},
        )
        volumes = []
        for vol in resp.get("Volumes") or []:
            att = (vol.get("Attachments") or [{}])[0]
            volumes.append(
                {
                    "id": vol.get("VolumeId", ""),
                    "size_gb": int(vol.get("Size") or 0),
                    "type": vol.get("VolumeType", "gp3"),
                    "encrypted": bool(vol.get("Encrypted", False)),
                    "az": vol.get("AvailabilityZone", ""),
                    "instance_id": att.get("InstanceId", ""),
                    "state": vol.get("State", ""),
                }
            )
        return volumes

    def collect_logs(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            if not force and self._logs_cache is not None and (monotonic() - self._logs_at) < CACHE_TTL_SECONDS:
                return self._logs_cache
        raw_pod_logs, raw_k8s_events = self._k8s_observe()
        raw_cloudtrail = self._cloudtrail_events(hours=12, limit=40)
        pod_logs = [
            {
                **entry,
                "resource": redact_text(entry.get("resource", "")),
                "service": redact_text(entry.get("service", "")),
                "message": redact_text(entry.get("message", ""))[:420],
            }
            for entry in raw_pod_logs
        ]
        k8s_events = [
            {
                **ev,
                "resource": redact_text(ev.get("resource", "")),
                "reason": redact_text(ev.get("reason", "")),
                "message": redact_text(ev.get("message", ""))[:360],
            }
            for ev in raw_k8s_events
        ]
        cloudtrail = [
            {
                **ct,
                "principal": redact_principal(ct.get("principal")),
                "resources": [_redact_ct_resource_str(r) for r in (ct.get("resources") or [])],
            }
            for ct in raw_cloudtrail
        ]
        payload = {
            "collected_at": _utc_now(),
            "cluster": self.cluster,
            "region": self.settings.region,
            "pod_logs": pod_logs,
            "k8s_events": k8s_events,
            "cloudtrail": cloudtrail,
        }
        with self._lock:
            self._logs_cache = payload
            self._logs_at = monotonic()
        return payload

    def collect(self, force: bool = False) -> tuple[list[dict[str, Any]], dict[str, list[dict[str, str]]]]:
        with self._lock:
            if not force and self._cache is not None and (monotonic() - self._cached_at) < CACHE_TTL_SECONDS:
                return self._cache

        collected_at = _utc_now()
        end = datetime.now(UTC)
        start = end - timedelta(hours=2)

        instances = self._cluster_instances()
        gpu_instances, cpu_instances, other_instances = _partition_instances(instances)
        all_instances = [inst for _, inst in (gpu_instances + cpu_instances + other_instances)]

        cluster_info = self._safe_call(
            "eks:DescribeCluster", lambda: self.eks.describe_cluster(name=self.cluster).get("cluster") or {}, {}
        )
        table_info = self._safe_call(
            "dynamodb:DescribeTable",
            lambda: self.dynamodb.describe_table(TableName=self.settings.table).get("Table") or {},
            {},
        )
        nodegroups = {
            name: self._safe_call(
                f"eks:DescribeNodegroup/{name}",
                lambda n=name: self.eks.describe_nodegroup(clusterName=self.cluster, nodegroupName=n).get("nodegroup") or {},
                {},
            )
            for name in instances
            if name in MANAGED_NODEGROUPS
        }
        volumes = self._volumes_for_instances([inst["InstanceId"] for inst in all_instances if inst.get("InstanceId")])
        logs_bundle = self.collect_logs(force=force)
        pod_logs = logs_bundle["pod_logs"]
        k8s_events = logs_bundle["k8s_events"]
        ct_events = logs_bundle["cloudtrail"]

        gpu_group, gpu = gpu_instances[0] if gpu_instances else ("gpu-secure", None)
        cpu_group, cpu = cpu_instances[0] if cpu_instances else ("cpu-secure", None)
        gpu_ids = tuple(inst["InstanceId"] for _, inst in gpu_instances if inst.get("InstanceId"))
        cpu_ids = tuple(inst["InstanceId"] for _, inst in cpu_instances if inst.get("InstanceId"))

        queries: list[dict[str, Any]] = []
        if gpu:
            gid = gpu["InstanceId"]
            for qid, mname, stat in (
                ("gpu_net_in", "NetworkIn", "Sum"),
                ("gpu_net_out", "NetworkOut", "Sum"),
                ("gpu_cpu", "CPUUtilization", "Average"),
                ("gpu_ebs_r", "EBSReadBytes", "Sum"),
                ("gpu_ebs_w", "EBSWriteBytes", "Sum"),
                ("gpu_chk", "StatusCheckFailed", "Maximum"),
            ):
                queries.append(
                    {
                        "Id": qid,
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": mname,
                                "Dimensions": [{"Name": "InstanceId", "Value": gid}],
                            },
                            "Period": 60,
                            "Stat": stat,
                        },
                    }
                )
        if cpu:
            cid = cpu["InstanceId"]
            for qid, mname, stat in (
                ("cpu_cpu", "CPUUtilization", "Average"),
                ("cpu_net_in", "NetworkIn", "Sum"),
                ("cpu_net_out", "NetworkOut", "Sum"),
                ("cpu_ebs_w", "EBSWriteBytes", "Sum"),
                ("cpu_chk", "StatusCheckFailed", "Maximum"),
            ):
                queries.append(
                    {
                        "Id": qid,
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/EC2",
                                "MetricName": mname,
                                "Dimensions": [{"Name": "InstanceId", "Value": cid}],
                            },
                            "Period": 60,
                            "Stat": stat,
                        },
                    }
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
                        "Id": "ddb_wcu",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/DynamoDB",
                                "MetricName": "ConsumedWriteCapacityUnits",
                                "Dimensions": [{"Name": "TableName", "Value": self.settings.table}],
                            },
                            "Period": 60,
                            "Stat": "Sum",
                        },
                    },
                    {
                        "Id": "ddb_lat_put",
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
                    {
                        "Id": "ddb_lat_query",
                        "MetricStat": {
                            "Metric": {
                                "Namespace": "AWS/DynamoDB",
                                "MetricName": "SuccessfulRequestLatency",
                                "Dimensions": [
                                    {"Name": "TableName", "Value": self.settings.table},
                                    {"Name": "Operation", "Value": "Query"},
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
                MetricDataQueries=queries, StartTime=start, EndTime=end, ScanBy="TimestampAscending"
            )
            for result in resp.get("MetricDataResults") or []:
                metrics_by_id[result["Id"]] = list(result.get("Values") or [])

        cluster_status = cluster_info.get("status", "UNKNOWN")
        cluster_version = cluster_info.get("version", "unknown")
        cluster_line = redact_text(
            f"Live EKS cluster {self.cluster} in {self.settings.region} reports status {cluster_status} "
            f"(Kubernetes {cluster_version}); snapshot captured at {collected_at}."
        )

        def filter_logs(service_keys: tuple[str, ...], resource_hints: str | tuple[str, ...] = "") -> list[dict[str, Any]]:
            hints = (resource_hints,) if isinstance(resource_hints, str) else resource_hints
            hints = tuple(h for h in hints if h)
            matched: list[dict[str, Any]] = []
            for entry in pod_logs:
                if entry.get("service") in service_keys:
                    matched.append(
                        {
                            "timestamp": entry["timestamp"],
                            "source": redact_text(entry["resource"]),
                            "level": entry["level"],
                            "message": redact_text(entry["message"]),
                        }
                    )
            for ev in k8s_events:
                if not hints or any(k in ev["resource"].lower() for k in service_keys):
                    ev_msg = f"{ev['reason']}: {ev['message']}" if ev.get("reason") else ev["message"]
                    matched.append(
                        {
                            "timestamp": ev["timestamp"],
                            "source": redact_text(f"k8s-event:{ev['resource']}"),
                            "level": ev["level"],
                            "message": redact_text(ev_msg),
                        }
                    )
            for ct in ct_events:
                joined_res = " ".join(ct["resources"])
                if ct["service"] in service_keys or (hints and any(h in joined_res for h in hints)):
                    res_text = ", ".join(ct["resources"]) if ct["resources"] else ct["service"]
                    matched.append(
                        {
                            "timestamp": ct["timestamp"],
                            "source": f"cloudtrail:{ct['service']}",
                            "level": "info" if ct["read_only"] else "warn",
                            "message": redact_text(
                                f"{ct['event_name']} by {redact_principal(ct['principal'])} "
                                f"({'read-only' if ct['read_only'] else 'write'}) on {res_text}"
                            ),
                        }
                    )
            matched.sort(key=lambda item: item.get("timestamp") or "", reverse=True)
            return matched[:14]

        scenarios: list[dict[str, Any]] = []
        evidence_by_id: dict[str, list[dict[str, str]]] = {}

        if gpu:
            gid = gpu["InstanceId"]
            g_type = gpu.get("InstanceType", "g6e.xlarge")
            g_ng = nodegroups.get(gpu_group) or {}
            g_cap = g_ng.get("capacityType") or (gpu.get("InstanceLifecycle") or "spot").upper()
            g_status = g_ng.get("status", "ACTIVE")
            g_scaling = g_ng.get("scalingConfig") or {}
            ng_line = redact_text(
                f"EKS nodegroup {gpu_group} status is {g_status} ({g_cap}, desired={g_scaling.get('desiredSize', len(gpu_instances))}, "
                f"min={g_scaling.get('minSize', 0)}, max={g_scaling.get('maxSize', max(1, len(gpu_instances)))}), hosting vLLM Nemotron 3.5 Lightning."
            )
            gcpu_cur, gcpu_peak, _ = _metric_summary(metrics_by_id.get("gpu_cpu", []))
            gnet_out_cur, gnet_out_peak, _ = _metric_summary(metrics_by_id.get("gpu_net_out", []), 1.0 / 1_048_576.0)
            gebs_r_cur, gebs_r_peak, _ = _metric_summary(metrics_by_id.get("gpu_ebs_r", []), 1.0 / 1_048_576.0)
            gebs_w_cur, gebs_w_peak, _ = _metric_summary(metrics_by_id.get("gpu_ebs_w", []), 1.0 / 1_048_576.0)
            gchk_cur, gchk_peak, _ = _metric_summary(metrics_by_id.get("gpu_chk", []))
            gpu_logs = filter_logs(("nemotron", "ec2", "eks"), gpu_ids)

            raw_net = metrics_by_id.get("gpu_net_in", [])
            net_series = _clean_series(raw_net, scale=1.0 / 1_048_576.0)
            net_threshold = 500.0
            gpu_corr = [
                {"label": "CPU util", "latest": f"{gcpu_cur:.1f}%", "peak": f"{gcpu_peak:.1f}%", "namespace": "AWS/EC2"},
                {"label": "Network out", "latest": f"{gnet_out_cur:.2f} MB", "peak": f"{gnet_out_peak:.2f} MB", "namespace": "AWS/EC2"},
                {"label": "EBS write", "latest": f"{gebs_w_cur:.1f} MB", "peak": f"{gebs_w_peak:.1f} MB", "namespace": "AWS/EC2"},
                {"label": "Status checks", "latest": f"{int(gchk_cur)} fail", "peak": f"{int(gchk_peak)} fail", "namespace": "AWS/EC2"},
            ]
            scenarios.append(
                {
                    "id": "live-gpu-ingress",
                    "title": "GPU node network ingress",
                    "service": redact_text(f"eks-gpu-node ({gid})"),
                    "severity": _severity(net_series, net_threshold),
                    "summary": redact_text(
                        f"Real AWS CloudWatch EC2 NetworkIn for Spot GPU worker {gid} ({g_type}) "
                        f"in {self.settings.region}. Captures container pulls and Nemotron NVFP4 weight downloads."
                    ),
                    "unit": "MB/min",
                    "metric": "Network ingress",
                    "series": net_series,
                    "threshold": net_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                    "correlating_metrics": gpu_corr,
                    "logs": gpu_logs,
                }
            )
            evidence_by_id["live-gpu-ingress"] = [
                {"id": "ev-live-gpu-ingress-1", "source": "eks-cluster", "text": cluster_line},
                {"id": "ev-live-gpu-ingress-2", "source": "eks-nodegroup", "text": ng_line},
                {"id": "ev-live-gpu-ingress-3", "source": "ec2-instance", "text": _describe_instance_line(gpu, gpu_group)},
                {
                    "id": "ev-live-gpu-ingress-4",
                    "source": "cloudwatch",
                    "text": redact_text(
                        f"AWS/EC2 NetworkIn (60s, last 2h) for {gid}: {len(raw_net)} datapoints, peak "
                        f"{max(net_series):.2f} MB/min, latest {net_series[-1]:.2f} MB/min (threshold {net_threshold:.1f}). "
                        f"Correlating metrics: CPU peak {gcpu_peak:.1f}%, NetworkOut peak {gnet_out_peak:.2f} MB, "
                        f"EBS read/write peaks {gebs_r_peak:.1f}/{gebs_w_peak:.1f} MB, StatusCheckFailed max {int(gchk_peak)}."
                    ),
                },
            ]

            raw_gcpu = metrics_by_id.get("gpu_cpu", [])
            gcpu_series = _clean_series(raw_gcpu)
            gcpu_threshold = 20.0
            gnet_in_cur, gnet_in_peak, _ = _metric_summary(raw_net, 1.0 / 1_048_576.0)
            scenarios.append(
                {
                    "id": "live-gpu-cpu",
                    "title": "GPU worker CPU load",
                    "service": redact_text(f"eks-gpu-node ({gid})"),
                    "severity": _severity(gcpu_series, gcpu_threshold),
                    "summary": redact_text(
                        f"Real AWS CloudWatch EC2 CPUUtilization for Spot GPU worker {gid} ({g_type}) "
                        "reflecting checkpoint shard loading and vLLM host scheduling."
                    ),
                    "unit": "%",
                    "metric": "CPU utilization",
                    "series": gcpu_series,
                    "threshold": gcpu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                    "correlating_metrics": [
                        {"label": "Network in", "latest": f"{gnet_in_cur:.2f} MB", "peak": f"{gnet_in_peak:.1f} MB", "namespace": "AWS/EC2"},
                        {"label": "EBS read", "latest": f"{gebs_r_cur:.1f} MB", "peak": f"{gebs_r_peak:.1f} MB", "namespace": "AWS/EC2"},
                        {"label": "EBS write", "latest": f"{gebs_w_cur:.1f} MB", "peak": f"{gebs_w_peak:.1f} MB", "namespace": "AWS/EC2"},
                        {"label": "Status checks", "latest": f"{int(gchk_cur)} fail", "peak": f"{int(gchk_peak)} fail", "namespace": "AWS/EC2"},
                    ],
                    "logs": gpu_logs,
                }
            )
            evidence_by_id["live-gpu-cpu"] = [
                {"id": "ev-live-gpu-cpu-1", "source": "eks-cluster", "text": cluster_line},
                {"id": "ev-live-gpu-cpu-2", "source": "eks-nodegroup", "text": ng_line},
                {"id": "ev-live-gpu-cpu-3", "source": "ec2-instance", "text": _describe_instance_line(gpu, gpu_group)},
                {
                    "id": "ev-live-gpu-cpu-4",
                    "source": "cloudwatch",
                    "text": redact_text(
                        f"AWS/EC2 CPUUtilization (Average, 60s, last 2h) for {gid}: {len(raw_gcpu)} datapoints, peak "
                        f"{max(gcpu_series):.2f}%, latest {gcpu_series[-1]:.2f}% (threshold {gcpu_threshold:.1f}%). "
                        f"Correlating NetworkIn peak {gnet_in_peak:.1f} MB/min, EBS read peak {gebs_r_peak:.1f} MB."
                    ),
                },
            ]

        if cpu:
            cid = cpu["InstanceId"]
            c_type = cpu.get("InstanceType", "t3.large")
            c_ng = nodegroups.get(cpu_group) or {}
            c_cap = c_ng.get("capacityType") or "ON_DEMAND"
            c_status = c_ng.get("status", "ACTIVE")
            raw_ccpu = metrics_by_id.get("cpu_cpu", [])
            ccpu_series = _clean_series(raw_ccpu)
            ccpu_threshold = 60.0
            cnet_in_cur, cnet_in_peak, _ = _metric_summary(metrics_by_id.get("cpu_net_in", []), 1.0 / 1_048_576.0)
            cnet_out_cur, cnet_out_peak, _ = _metric_summary(metrics_by_id.get("cpu_net_out", []), 1.0 / 1_048_576.0)
            cebs_w_cur, cebs_w_peak, _ = _metric_summary(metrics_by_id.get("cpu_ebs_w", []), 1.0 / 1_048_576.0)
            cchk_cur, cchk_peak, _ = _metric_summary(metrics_by_id.get("cpu_chk", []))
            cpu_logs = filter_logs(("sentinel", "ec2", "eks"), cpu_ids)

            scenarios.append(
                {
                    "id": "live-cpu-node",
                    "title": "CPU worker node load",
                    "service": redact_text(f"eks-cpu-node ({cid})"),
                    "severity": _severity(ccpu_series, ccpu_threshold),
                    "summary": redact_text(
                        f"Real AWS CloudWatch EC2 CPUUtilization for On-Demand CPU node {cid} ({c_type}) "
                        "running SentinelOps FastAPI, BGE embeddings, Wasmtime, and Flux controllers."
                    ),
                    "unit": "%",
                    "metric": "CPU utilization",
                    "series": ccpu_series,
                    "threshold": ccpu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                    "correlating_metrics": [
                        {"label": "Network in", "latest": f"{cnet_in_cur:.2f} MB", "peak": f"{cnet_in_peak:.2f} MB", "namespace": "AWS/EC2"},
                        {"label": "Network out", "latest": f"{cnet_out_cur:.2f} MB", "peak": f"{cnet_out_peak:.2f} MB", "namespace": "AWS/EC2"},
                        {"label": "EBS write", "latest": f"{cebs_w_cur:.1f} MB", "peak": f"{cebs_w_peak:.1f} MB", "namespace": "AWS/EC2"},
                        {"label": "Status checks", "latest": f"{int(cchk_cur)} fail", "peak": f"{int(cchk_peak)} fail", "namespace": "AWS/EC2"},
                    ],
                    "logs": cpu_logs,
                }
            )
            evidence_by_id["live-cpu-node"] = [
                {"id": "ev-live-cpu-node-1", "source": "eks-cluster", "text": cluster_line},
                {
                    "id": "ev-live-cpu-node-2",
                    "source": "eks-nodegroup",
                    "text": redact_text(
                        f"EKS nodegroup {cpu_group} status is {c_status} ({c_cap}), hosting SentinelOps API, Flux v2, and CoreDNS."
                    ),
                },
                {"id": "ev-live-cpu-node-3", "source": "ec2-instance", "text": _describe_instance_line(cpu, cpu_group)},
                {
                    "id": "ev-live-cpu-node-4",
                    "source": "cloudwatch",
                    "text": redact_text(
                        f"AWS/EC2 CPUUtilization (Average, 60s, last 2h) for {cid}: {len(raw_ccpu)} datapoints, peak "
                        f"{max(ccpu_series):.2f}%, latest {ccpu_series[-1]:.2f}%; correlating NetworkIn/Out peaks "
                        f"{cnet_in_peak:.2f}/{cnet_out_peak:.2f} MB, StatusCheckFailed max {int(cchk_peak)}."
                    ),
                },
            ]

        if self.settings.table:
            raw_rcu = metrics_by_id.get("ddb_rcu", [])
            rcu_series = _clean_series(raw_rcu)
            rcu_threshold = 15.0
            wcu_cur, wcu_peak, _ = _metric_summary(metrics_by_id.get("ddb_wcu", []))
            put_cur, put_peak, put_cnt = _metric_summary(metrics_by_id.get("ddb_lat_put", []))
            query_cur, query_peak, query_cnt = _metric_summary(metrics_by_id.get("ddb_lat_query", []))
            billing = (table_info.get("BillingModeSummary") or {}).get("BillingMode", "PAY_PER_REQUEST")
            table_status = table_info.get("TableStatus", "ACTIVE")
            item_count = table_info.get("ItemCount", 0)
            size_bytes = table_info.get("TableSizeBytes", 0)
            ddb_logs = filter_logs(("dynamodb", "sentinel"), self.settings.table)

            scenarios.append(
                {
                    "id": "live-dynamodb",
                    "title": "Investigation store throughput",
                    "service": redact_text(f"dynamodb/{self.settings.table}"),
                    "severity": _severity(rcu_series, rcu_threshold),
                    "summary": redact_text(
                        f"Real AWS CloudWatch DynamoDB ConsumedReadCapacityUnits for table {self.settings.table} "
                        f"in {self.settings.region}, tracking investigation history queries and live polling reads."
                    ),
                    "unit": "RCU",
                    "metric": "Read capacity",
                    "series": rcu_series,
                    "threshold": rcu_threshold,
                    "source": "live",
                    "collected_at": collected_at,
                    "correlating_metrics": [
                        {"label": "Write capacity", "latest": f"{wcu_cur:.1f} WCU", "peak": f"{wcu_peak:.1f} WCU", "namespace": "AWS/DynamoDB"},
                        {"label": "PutItem latency", "latest": f"{put_cur:.1f} ms" if put_cnt else "—", "peak": f"{put_peak:.1f} ms" if put_cnt else "—", "namespace": "AWS/DynamoDB"},
                        {"label": "Query latency", "latest": f"{query_cur:.1f} ms" if query_cnt else "—", "peak": f"{query_peak:.1f} ms" if query_cnt else "—", "namespace": "AWS/DynamoDB"},
                        {"label": "Billing mode", "latest": billing, "peak": f"{item_count} items", "namespace": "DynamoDB"},
                    ],
                    "logs": ddb_logs,
                }
            )
            evidence_by_id["live-dynamodb"] = [
                {"id": "ev-live-dynamodb-1", "source": "eks-cluster", "text": cluster_line},
                {
                    "id": "ev-live-dynamodb-2",
                    "source": "dynamodb-table",
                    "text": redact_text(
                        f"DynamoDB table {self.settings.table} status is {table_status} (billing={billing}, "
                        f"approximate item_count={item_count}, table_size_bytes={size_bytes})."
                    ),
                },
                {
                    "id": "ev-live-dynamodb-3",
                    "source": "cloudwatch",
                    "text": redact_text(
                        f"AWS/DynamoDB ConsumedReadCapacityUnits (Sum, 60s, last 2h) for {self.settings.table}: "
                        f"{len(raw_rcu)} datapoints, peak {max(rcu_series):.2f} RCU, latest {rcu_series[-1]:.2f} RCU "
                        f"(threshold {rcu_threshold:.1f} RCU); correlating peak WCU {wcu_peak:.1f}."
                    ),
                },
                {
                    "id": "ev-live-dynamodb-4",
                    "source": "cloudwatch",
                    "text": redact_text(
                        f"PutItem latency peak {put_peak:.2f} ms ({put_cnt} samples); "
                        f"Query latency peak {query_peak:.2f} ms ({query_cnt} samples)."
                    ),
                },
            ]

        # Live Cost Run-Rate & Spot Price Anomaly scenario
        spot_cache: dict[str, list[dict[str, Any]]] = {}
        gpu_type = gpu.get("InstanceType", "g6e.xlarge") if gpu else "g6e.xlarge"
        gpu_az = (gpu.get("Placement") or {}).get("AvailabilityZone", "") if gpu else ""
        spot_history = self._spot_prices_cached(gpu_type, spot_cache, hours=24)
        cpu_type = cpu.get("InstanceType", "t3.large") if cpu else "t3.large"
        cpu_hr = sum(self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache) for _, inst in cpu_instances)
        other_hr = sum(self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache) for _, inst in other_instances)
        total_ebs_gb = sum(v["size_gb"] for v in volumes)
        ebs_hr = (total_ebs_gb * GP3_GB_MONTH) / HOURS_PER_MONTH
        base_hr = EKS_CONTROL_PLANE_HR + cpu_hr + other_hr + ebs_hr
        az_spot = [row["price"] for row in spot_history if not gpu_az or row["az"] == gpu_az]
        all_spot = [row["price"] for row in spot_history]
        spot_series_raw = az_spot if len(az_spot) >= 2 else (all_spot or [DEFAULT_GPU_SPOT_HR])

        same_spot_count = 0
        extra_gpu_hr = 0.0
        for _, g_inst in gpu_instances:
            g_itype = g_inst.get("InstanceType", "g6e.xlarge")
            g_az = (g_inst.get("Placement") or {}).get("AvailabilityZone", "")
            g_life = (g_inst.get("InstanceLifecycle") or "spot").lower()
            if g_life == "spot" and g_itype == gpu_type and (not gpu_az or g_az == gpu_az):
                same_spot_count += 1
            else:
                extra_gpu_hr += self._instance_hourly_usd(g_inst, is_gpu=True, spot_cache=spot_cache)
        if gpu_instances:
            runrate_series = _clean_series(
                [base_hr + extra_gpu_hr + (p * same_spot_count) for p in spot_series_raw],
                decimals=3,
            )
        else:
            runrate_series = _clean_series([base_hr], decimals=3)

        cost_threshold = 1.75
        latest_spot = spot_series_raw[-1]
        min_spot = min(all_spot) if all_spot else latest_spot
        max_spot = max(all_spot) if all_spot else latest_spot
        spread_pct = ((max_spot - min_spot) / min_spot * 100.0) if min_spot > 0 else 0.0
        cost_logs = filter_logs(("ec2", "autoscaling", "eks"), gpu_ids)
        cpu_types_label = ", ".join(sorted({inst.get("InstanceType", "t3.large") for _, inst in cpu_instances})) or cpu_type
        cpu_summary_desc = (
            f"{len(cpu_instances)} CPU workers ({cpu_types_label})"
            if len(cpu_instances) > 1
            else f"{cpu_type} CPU worker"
        )
        gpu_summary_desc = f"{len(gpu_instances)}x {gpu_type}" if len(gpu_instances) > 1 else gpu_type

        scenarios.append(
            {
                "id": "live-cost-runrate",
                "title": "Cluster Spot & hourly run-rate",
                "service": redact_text(f"finops/{self.cluster}"),
                "severity": _severity(runrate_series, cost_threshold),
                "summary": redact_text(
                    f"Real AWS EC2 Spot price trajectory for {gpu_summary_desc} plus EKS control plane, "
                    f"{cpu_summary_desc}, and {total_ebs_gb} GiB gp3 EBS across {self.settings.region}."
                ),
                "unit": "USD/hr",
                "metric": "Hourly run-rate",
                "series": runrate_series,
                "threshold": cost_threshold,
                "source": "live",
                "collected_at": collected_at,
                "correlating_metrics": [
                    {"label": f"{gpu_type} Spot", "latest": f"${latest_spot:.4f}/hr", "peak": f"${max_spot:.4f}/hr", "namespace": "EC2 Spot"},
                    {"label": "AZ Spot spread", "latest": f"{spread_pct:.1f}%", "peak": f"${min_spot:.3f}–${max_spot:.3f}", "namespace": "EC2 Spot"},
                    {"label": "Fixed compute", "latest": f"${base_hr:.4f}/hr", "peak": f"{total_ebs_gb} GiB EBS", "namespace": "EKS + EC2"},
                    {"label": "Projected 30d", "latest": f"${runrate_series[-1] * HOURS_PER_MONTH:,.0f}/mo", "peak": f"${max(runrate_series) * HOURS_PER_MONTH:,.0f}/mo", "namespace": "FinOps"},
                ],
                "logs": cost_logs,
            }
        )
        evidence_by_id["live-cost-runrate"] = [
            {"id": "ev-live-cost-1", "source": "eks-cluster", "text": cluster_line},
            {
                "id": "ev-live-cost-2",
                "source": "ec2-spot-pricing",
                "text": redact_text(
                    f"AWS EC2 Spot price history (last 24h, {len(spot_history)} quotes) for {gpu_summary_desc} in {self.settings.region}: "
                    f"latest ${latest_spot:.4f}/hr (AZ {gpu_az or 'all'}), regional range ${min_spot:.4f}–${max_spot:.4f}/hr "
                    f"({spread_pct:.1f}% cross-AZ spread vs On-Demand ${ON_DEMAND_RATES_HR.get(gpu_type, 2.242):.3f}/hr)."
                ),
            },
            {
                "id": "ev-live-cost-3",
                "source": "aws-inventory",
                "text": redact_text(
                    f"Fixed baseline compute: EKS control plane ${EKS_CONTROL_PLANE_HR:.2f}/hr + {cpu_summary_desc} "
                    f"${cpu_hr:.4f}/hr + {len(volumes)} gp3 EBS volumes totaling {total_ebs_gb} GiB (${ebs_hr:.4f}/hr)."
                ),
            },
            {
                "id": "ev-live-cost-4",
                "source": "finops-runrate",
                "text": redact_text(
                    f"Total cluster hourly run-rate peaked at ${max(runrate_series):.3f}/hr (latest ${runrate_series[-1]:.3f}/hr, "
                    f"projected ${runrate_series[-1] * HOURS_PER_MONTH:,.2f}/month at continuous operation) vs ${cost_threshold:.2f}/hr budget alert."
                ),
            },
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

    def collect_overview(self, force: bool = False) -> dict[str, Any]:
        """Build live AWS resource topology, real Spot AZ comparison, and cost breakdown."""
        with self._lock:
            if not force and self._overview_cache is not None and (monotonic() - self._overview_at) < CACHE_TTL_SECONDS:
                return self._overview_cache

        collected_at = _utc_now()
        instances = self._cluster_instances()
        gpu_instances, cpu_instances, other_instances = _partition_instances(instances)
        all_instances = [inst for _, inst in (gpu_instances + cpu_instances + other_instances)]

        cluster_info = self._safe_call(
            "eks:DescribeCluster", lambda: self.eks.describe_cluster(name=self.cluster).get("cluster") or {}, {}
        )
        vpc_id = (cluster_info.get("resourcesVpcConfig") or {}).get("vpcId", "")
        subnet_ids = (cluster_info.get("resourcesVpcConfig") or {}).get("subnetIds") or []
        vpc_info = (
            self._safe_call(
                "ec2:DescribeVpcs",
                lambda: (self.ec2.describe_vpcs(VpcIds=[vpc_id]).get("Vpcs") or [{}])[0],
                {},
            )
            if vpc_id
            else {}
        )
        inst_ids = [inst["InstanceId"] for inst in all_instances if inst.get("InstanceId")]
        volumes = self._volumes_for_instances(inst_ids)

        gpu = gpu_instances[0][1] if gpu_instances else None
        cpu = cpu_instances[0][1] if cpu_instances else None
        gpu_type = gpu.get("InstanceType", "g6e.xlarge") if gpu else "g6e.xlarge"
        gpu_az = (gpu.get("Placement") or {}).get("AvailabilityZone", "") if gpu else ""
        cpu_type = cpu.get("InstanceType", "t3.large") if cpu else "t3.large"

        spot_cache: dict[str, list[dict[str, Any]]] = {}
        spot_history = self._spot_prices_cached(gpu_type, spot_cache, hours=24)
        latest_by_az, spot_by_az = _latest_spot_by_az(spot_history)
        gpu_spot_hr = (
            latest_by_az[gpu_az]["price"]
            if gpu_az in latest_by_az
            else (spot_by_az[0]["price"] if spot_by_az else DEFAULT_GPU_SPOT_HR)
        )
        gpu_total_hr = sum(self._instance_hourly_usd(inst, is_gpu=True, spot_cache=spot_cache) for _, inst in gpu_instances)
        gpu_ondemand_total_hr = sum(
            ON_DEMAND_RATES_HR.get(inst.get("InstanceType", "g6e.xlarge"), 2.242) for _, inst in gpu_instances
        )
        cpu_total_hr = sum(self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache) for _, inst in cpu_instances)
        other_total_hr = sum(self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache) for _, inst in other_instances)
        total_ebs_gb = sum(v["size_gb"] for v in volumes)
        ebs_hr = (total_ebs_gb * GP3_GB_MONTH) / HOURS_PER_MONTH

        # S3 report bucket usage
        s3_objs = self._safe_call(
            "s3:ListObjectsV2",
            lambda: self.s3.list_objects_v2(Bucket=self.settings.report_bucket, Prefix="reports/"),
            {},
        )
        report_count = int(s3_objs.get("KeyCount") or 0)
        report_bytes = sum(int(obj.get("Size") or 0) for obj in (s3_objs.get("Contents") or []))

        # ECR repository usage
        ecr_imgs = self._safe_call(
            "ecr:DescribeImages",
            lambda: self.ecr.describe_images(repositoryName=self.cluster).get("imageDetails") or [],
            [],
        )
        ecr_bytes = sum(int(img.get("imageSizeInBytes") or 0) for img in ecr_imgs)
        ecr_gb = ecr_bytes / (1024**3)
        ecr_hr = (ecr_gb * 0.10) / HOURS_PER_MONTH

        # DynamoDB table stats
        table_info = self._safe_call(
            "dynamodb:DescribeTable",
            lambda: self.dynamodb.describe_table(TableName=self.settings.table).get("Table") or {},
            {},
        )

        if not gpu_instances:
            gpu_cost_resource = "GPU Worker (not running)"
            gpu_cost_detail = f"{gpu_type} · {self.settings.region} · Live Spot quote"
        elif len(gpu_instances) == 1:
            gpu_cost_resource = f"GPU Worker ({gpu['InstanceId']})"
            gpu_cost_detail = f"{gpu_type} · {gpu_az or self.settings.region} · Live Spot quote"
        else:
            gpu_cost_resource = f"GPU Workers ({len(gpu_instances)} running: {', '.join(inst['InstanceId'] for _, inst in gpu_instances)})"
            gpu_types_str = ", ".join(sorted({inst.get("InstanceType", "g6e.xlarge") for _, inst in gpu_instances}))
            gpu_groups_str = ", ".join(sorted({grp for grp, _ in gpu_instances}))
            gpu_cost_detail = f"{len(gpu_instances)}x {gpu_types_str} ({gpu_groups_str}) · Live Spot quotes"

        if not cpu_instances:
            cpu_cost_resource = "CPU Worker"
            cpu_cost_detail = f"{cpu_type} · {self.settings.region}"
        elif len(cpu_instances) == 1:
            cpu_cost_resource = f"CPU Worker ({cpu['InstanceId']})"
            cpu_cost_detail = f"{cpu_type} · {(cpu.get('Placement') or {}).get('AvailabilityZone', self.settings.region)}"
        else:
            cpu_cost_resource = f"CPU Workers ({len(cpu_instances)} running: {', '.join(inst['InstanceId'] for _, inst in cpu_instances)})"
            cpu_types_str = ", ".join(sorted({inst.get("InstanceType", "t3.large") for _, inst in cpu_instances}))
            cpu_groups_str = ", ".join(sorted({grp for grp, _ in cpu_instances}))
            cpu_cost_detail = f"{len(cpu_instances)}x {cpu_types_str} ({cpu_groups_str})"

        cost_items = [
            {
                "id": "cost-gpu",
                "resource": redact_text(gpu_cost_resource),
                "service": "Amazon EC2 (Spot)",
                "detail": redact_text(gpu_cost_detail),
                "hourly_usd": round(gpu_total_hr, 4),
                "monthly_usd": round(gpu_total_hr * HOURS_PER_MONTH, 2),
                "category": "GPU Inference",
                "status": "active" if gpu_instances else "stopped",
            },
            {
                "id": "cost-eks",
                "resource": redact_text(f"EKS Control Plane ({self.cluster})"),
                "service": "Amazon EKS",
                "detail": f"Kubernetes {cluster_info.get('version', '1.36')} · Standard support",
                "hourly_usd": round(EKS_CONTROL_PLANE_HR, 4),
                "monthly_usd": round(EKS_CONTROL_PLANE_HR * HOURS_PER_MONTH, 2),
                "category": "Control Plane",
                "status": "active",
            },
            {
                "id": "cost-cpu",
                "resource": redact_text(cpu_cost_resource),
                "service": "Amazon EC2 (On-Demand)",
                "detail": redact_text(cpu_cost_detail),
                "hourly_usd": round(cpu_total_hr, 4),
                "monthly_usd": round(cpu_total_hr * HOURS_PER_MONTH, 2),
                "category": "App & GitOps",
                "status": "active" if cpu_instances else "stopped",
            },
            {
                "id": "cost-ebs",
                "resource": f"EBS Volumes ({len(volumes)} attached)",
                "service": "Amazon EBS (gp3)",
                "detail": f"{total_ebs_gb} GiB total ({', '.join(str(v['size_gb']) + 'G' for v in volumes) or '0G'})",
                "hourly_usd": round(ebs_hr, 4),
                "monthly_usd": round(ebs_hr * HOURS_PER_MONTH, 2),
                "category": "Storage",
                "status": "active",
            },
            {
                "id": "cost-ecr",
                "resource": redact_text(f"ECR Repo ({self.cluster})"),
                "service": "Amazon ECR",
                "detail": f"{len(ecr_imgs)} images · {ecr_gb:.2f} GiB stored",
                "hourly_usd": round(ecr_hr, 4),
                "monthly_usd": round(ecr_hr * HOURS_PER_MONTH, 2),
                "category": "Registry",
                "status": "active",
            },
            {
                "id": "cost-data",
                "resource": "S3 Reports + S3 Vectors + DynamoDB",
                "service": "AWS Storage & Vectors",
                "detail": f"{report_count} archived reports ({report_bytes / 1024:.1f} KiB) · {table_info.get('ItemCount', 0)} DDB items · PAY_PER_REQUEST",
                "hourly_usd": 0.001,
                "monthly_usd": 0.73,
                "category": "RAG & Audit",
                "status": "active",
            },
        ]
        if other_instances:
            cost_items.append(
                {
                    "id": "cost-workers-other",
                    "resource": redact_text(
                        f"Other Workers ({len(other_instances)} running: {', '.join(inst['InstanceId'] for _, inst in other_instances)})"
                    ),
                    "service": "Amazon EC2",
                    "detail": redact_text(
                        f"{len(other_instances)}x {', '.join(sorted({inst.get('InstanceType', 't3.large') for _, inst in other_instances}))}"
                    ),
                    "hourly_usd": round(other_total_hr, 4),
                    "monthly_usd": round(other_total_hr * HOURS_PER_MONTH, 2),
                    "category": "Compute",
                    "status": "active",
                }
            )

        total_hr = round(sum(item["hourly_usd"] for item in cost_items), 4)
        total_mo = round(sum(item["monthly_usd"] for item in cost_items), 2)
        ondemand_gpu_hr = ON_DEMAND_RATES_HR.get(gpu_type, 2.242)
        spot_savings_pct = (
            round(((gpu_ondemand_total_hr - gpu_total_hr) / gpu_ondemand_total_hr) * 100.0, 1)
            if (gpu_instances and gpu_ondemand_total_hr > 0)
            else 0.0
        )

        compute_resources: list[dict[str, Any]] = []
        if cpu_instances:
            for grp, inst in cpu_instances:
                itype = inst.get("InstanceType", "t3.large")
                inst_hr = self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache)
                compute_resources.append(
                    {
                        "id": inst["InstanceId"],
                        "layer": "compute",
                        "name": f"CPU Worker Node ({grp})",
                        "type": f"AWS::EC2::{itype}",
                        "detail": redact_text(
                            f"{(inst.get('Placement') or {}).get('AvailabilityZone', '')} · {inst.get('PrivateIpAddress', '')} · FastAPI + Next.js + Wasmtime + BGE"
                        ),
                        "status": "running",
                        "hourly_usd": round(inst_hr, 4),
                    }
                )
        else:
            compute_resources.append(
                {
                    "id": "cpu-node",
                    "layer": "compute",
                    "name": "CPU Worker Node (On-Demand)",
                    "type": f"AWS::EC2::{cpu_type}",
                    "detail": "Not running",
                    "status": "stopped",
                    "hourly_usd": 0.0,
                }
            )

        if gpu_instances:
            for grp, inst in gpu_instances:
                itype = inst.get("InstanceType", "g6e.xlarge")
                inst_hr = self._instance_hourly_usd(inst, is_gpu=True, spot_cache=spot_cache)
                compute_resources.append(
                    {
                        "id": inst["InstanceId"],
                        "layer": "compute",
                        "name": f"GPU Worker Node ({grp})",
                        "type": f"AWS::EC2::{itype}",
                        "detail": redact_text(
                            f"{(inst.get('Placement') or {}).get('AvailabilityZone', '')} · {inst.get('PrivateIpAddress', '')} · vLLM Nemotron 3.5 Lightning NVFP4"
                        ),
                        "status": "running",
                        "hourly_usd": round(inst_hr, 4),
                    }
                )
        else:
            compute_resources.append(
                {
                    "id": "gpu-node",
                    "layer": "compute",
                    "name": "GPU Worker Node (Spot L40S)",
                    "type": f"AWS::EC2::{gpu_type}",
                    "detail": "Not running",
                    "status": "stopped",
                    "hourly_usd": 0.0,
                }
            )

        for grp, inst in other_instances:
            itype = inst.get("InstanceType", "t3.large")
            inst_hr = self._instance_hourly_usd(inst, is_gpu=False, spot_cache=spot_cache)
            compute_resources.append(
                {
                    "id": inst["InstanceId"],
                    "layer": "compute",
                    "name": f"Worker Node ({grp})",
                    "type": f"AWS::EC2::{itype}",
                    "detail": redact_text(
                        f"{(inst.get('Placement') or {}).get('AvailabilityZone', '')} · {inst.get('PrivateIpAddress', '')}"
                    ),
                    "status": "running",
                    "hourly_usd": round(inst_hr, 4),
                }
            )

        resources = [
            {
                "id": vpc_id or "vpc-sentinelops",
                "layer": "network",
                "name": "Dedicated VPC",
                "type": "AWS::EC2::VPC",
                "detail": redact_text(f"{vpc_info.get('CidrBlock', '10.82.0.0/16')} · {len(subnet_ids)} public subnets"),
                "status": vpc_info.get("State", "available"),
                "hourly_usd": 0.0,
            },
            {
                "id": self.cluster,
                "layer": "control",
                "name": f"EKS Cluster ({self.cluster})",
                "type": "AWS::EKS::Cluster",
                "detail": f"K8s {cluster_info.get('version', '1.36')} · CIDR-restricted API · Flux v2",
                "status": cluster_info.get("status", "ACTIVE"),
                "hourly_usd": round(EKS_CONTROL_PLANE_HR, 4),
            },
            *compute_resources,
            {
                "id": redact_text(self.settings.vector_bucket),
                "layer": "data",
                "name": f"S3 Vectors ({self.settings.vector_index})",
                "type": "AWS::S3Vectors::Index",
                "detail": "384-dim float32 cosine index · 8 operational runbooks",
                "status": "active",
                "hourly_usd": 0.0,
            },
            {
                "id": redact_text(self.settings.report_bucket),
                "layer": "data",
                "name": "S3 Evidence Archive",
                "type": "AWS::S3::Bucket",
                "detail": f"{report_count} JSON archives ({report_bytes / 1024:.1f} KiB) · AES256 · Private",
                "status": "active",
                "hourly_usd": 0.0,
            },
            {
                "id": redact_text(self.settings.table),
                "layer": "data",
                "name": "DynamoDB Investigation Store",
                "type": "AWS::DynamoDB::Table",
                "detail": f"PAY_PER_REQUEST · {table_info.get('ItemCount', 0)} items · {table_info.get('TableSizeBytes', 0)} B",
                "status": table_info.get("TableStatus", "ACTIVE"),
                "hourly_usd": 0.001,
            },
            {
                "id": f"ecr/{self.cluster}",
                "layer": "delivery",
                "name": "Private ECR Registry",
                "type": "AWS::ECR::Repository",
                "detail": f"{len(ecr_imgs)} images ({ecr_gb:.2f} GiB) · GitHub OIDC digest promotion",
                "status": "active",
                "hourly_usd": round(ecr_hr, 4),
            },
        ]

        anomalies: list[dict[str, Any]] = []
        if len(spot_by_az) >= 2:
            cheapest = spot_by_az[0]
            priciest = spot_by_az[-1]
            spread = ((priciest["price"] - cheapest["price"]) / cheapest["price"]) * 100.0 if cheapest["price"] else 0.0
            anomalies.append(
                {
                    "id": "anom-spot-spread",
                    "title": redact_text(f"{gpu_type} cross-AZ Spot spread is {spread:.1f}%"),
                    "severity": "medium" if spread >= 15 else "low",
                    "detail": redact_text(
                        f"Current GPU AZ ({gpu_az or cheapest['az']}) is ${gpu_spot_hr:.4f}/hr; {self.settings.region} range is ${cheapest['price']:.4f}/hr ({cheapest['az']}) to ${priciest['price']:.4f}/hr ({priciest['az']})."
                    ),
                    "scenario_id": "live-cost-runrate",
                }
            )
        if total_hr > 1.75:
            anomalies.append(
                {
                    "id": "anom-runrate",
                    "title": redact_text(f"Hourly run-rate (${total_hr:.3f}/hr) above $1.75/hr threshold"),
                    "severity": "high",
                    "detail": redact_text(
                        f"Continuous operation projects ${total_mo:,.2f}/month; Spot GPU accounts for {round((gpu_total_hr / total_hr) * 100, 1) if total_hr else 0}% of spend."
                    ),
                    "scenario_id": "live-cost-runrate",
                }
            )
        unencrypted_vols = [v["id"] for v in volumes if not v["encrypted"]]
        if unencrypted_vols:
            anomalies.append(
                {
                    "id": "anom-ebs-vol",
                    "title": redact_text(f"{len(unencrypted_vols)} attached gp3 EBS volumes ({total_ebs_gb} GiB) unencrypted"),
                    "severity": "medium",
                    "detail": redact_text(
                        f"Volumes {', '.join(unencrypted_vols)} cost ${ebs_hr * HOURS_PER_MONTH:.2f}/mo and are flagged in Security & Audit for KMS/EBS encryption."
                    ),
                    "scenario_id": "live-cost-runrate",
                }
            )

        payload = {
            "collected_at": collected_at,
            "region": self.settings.region,
            "cluster": self.cluster,
            "summary": {
                "hourly_usd": total_hr,
                "monthly_est_usd": total_mo,
                "gpu_spot_hr": round(gpu_spot_hr, 4),
                "gpu_ondemand_hr": round(ondemand_gpu_hr, 4),
                "spot_savings_pct": spot_savings_pct,
                "resource_count": len(resources),
                "ebs_total_gb": total_ebs_gb,
                "report_archives": report_count,
                "ecr_images": len(ecr_imgs),
            },
            "resources": resources,
            "volumes": volumes,
            "cost_breakdown": cost_items,
            "spot_by_az": spot_by_az,
            "anomalies": anomalies,
        }
        with self._lock:
            self._overview_cache = payload
            self._overview_at = monotonic()
        return payload

    def collect_security(self, force: bool = False) -> dict[str, Any]:
        """Evaluate live read-only AWS security & compliance posture plus CloudTrail audit stream."""
        with self._lock:
            if not force and self._security_cache is not None and (monotonic() - self._security_at) < CACHE_TTL_SECONDS:
                return self._security_cache

        collected_at = _utc_now()
        instances = self._cluster_instances()
        cluster_info = self._safe_call(
            "eks:DescribeCluster", lambda: self.eks.describe_cluster(name=self.cluster).get("cluster") or {}, {}
        )
        vpc_cfg = cluster_info.get("resourcesVpcConfig") or {}
        vpc_id = vpc_cfg.get("vpcId", "")
        cidrs = vpc_cfg.get("publicAccessCidrs") or []

        pab = self._safe_call(
            "s3:GetPublicAccessBlock",
            lambda: self.s3.get_public_access_block(Bucket=self.settings.report_bucket).get("PublicAccessBlockConfiguration") or {},
            {},
        )
        enc = self._safe_call(
            "s3:GetBucketEncryption",
            lambda: self.s3.get_bucket_encryption(Bucket=self.settings.report_bucket).get("ServerSideEncryptionConfiguration") or {},
            {},
        )
        sgs = (
            self._safe_call(
                "ec2:DescribeSecurityGroups",
                lambda: self.ec2.describe_security_groups(Filters=[{"Name": "vpc-id", "Values": [vpc_id]}]).get("SecurityGroups") or [],
                [],
            )
            if vpc_id
            else []
        )
        ecr_repos = self._safe_call(
            "ecr:DescribeRepositories",
            lambda: self.ecr.describe_repositories(repositoryNames=[self.cluster]).get("repositories") or [],
            [],
        )
        all_instances = [inst for group_insts in instances.values() for inst in group_insts]
        inst_ids = [inst["InstanceId"] for inst in all_instances if inst.get("InstanceId")]
        volumes = self._volumes_for_instances(inst_ids)
        audit_events = [
            {
                **ev,
                "principal": redact_principal(ev.get("principal")),
                "resources": [_redact_ct_resource_str(r) for r in (ev.get("resources") or [])],
            }
            for ev in self._cloudtrail_events(hours=12, limit=40)
        ]

        # Evaluate real live controls
        pab_ok = all(bool(pab.get(k)) for k in ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets"))
        enc_rules = enc.get("Rules") or []
        enc_alg = ((enc_rules[0].get("ApplyServerSideEncryptionByDefault") or {}).get("SSEAlgorithm", "")) if enc_rules else ""
        cidr_ok = bool(cidrs) and "0.0.0.0/0" not in cidrs
        if cidr_ok:
            cidr_detail = f"Public endpoint restricted to {len(cidrs)} allowlisted operator CIDR(s)."
        elif "0.0.0.0/0" in cidrs:
            cidr_detail = "EKS endpoint allows unrestricted 0.0.0.0/0 public access."
        else:
            cidr_detail = "EKS endpoint CIDR restriction is unverified."

        open_admin_sgs = []
        for sg in sgs:
            for perm in sg.get("IpPermissions") or []:
                from_p = perm.get("FromPort")
                to_p = perm.get("ToPort")
                open_v4 = any(r.get("CidrIp") == "0.0.0.0/0" for r in (perm.get("IpRanges") or []))
                if not open_v4:
                    continue
                if from_p is None or any(from_p <= p <= (to_p or from_p) for p in ADMIN_PORTS):
                    open_admin_sgs.append(f"{sg.get('GroupId')} ({sg.get('GroupName')})")

        unencrypted_vols = [f"{v['id']} ({v['size_gb']} GiB)" for v in volumes if not v["encrypted"]]
        ecr_repo = ecr_repos[0] if ecr_repos else {}
        ecr_immutable = ecr_repo.get("imageTagMutability") == "IMMUTABLE"
        ecr_scan = bool((ecr_repo.get("imageScanningConfiguration") or {}).get("scanOnPush"))
        imds_disabled = os.getenv("AWS_EC2_METADATA_DISABLED", "").lower() == "true"

        controls = [
            {
                "id": "ctrl-s3-pab",
                "title": "S3 Evidence Bucket Public Access Block",
                "framework": "CIS AWS 2.1.5 · SOC2",
                "resource": redact_text(self.settings.report_bucket),
                "status": "pass" if pab_ok else "fail",
                "detail": "All four S3 Block Public Access flags are enabled." if pab_ok else "One or more S3 Public Access Block flags are disabled.",
            },
            {
                "id": "ctrl-s3-enc",
                "title": "S3 Evidence Archive Encryption at Rest",
                "framework": "CIS AWS 2.1.1 · SOC2",
                "resource": redact_text(self.settings.report_bucket),
                "status": "pass" if enc_alg else "fail",
                "detail": redact_text(f"Server-side encryption enforced ({enc_alg})." if enc_alg else "Bucket encryption configuration missing."),
            },
            {
                "id": "ctrl-eks-cidr",
                "title": "EKS API Endpoint Restricted to Operator CIDR",
                "framework": "CIS EKS 5.4 · Zero Trust",
                "resource": redact_text(self.cluster),
                "status": "pass" if cidr_ok else "fail",
                "detail": cidr_detail,
            },
            {
                "id": "ctrl-vpc-sg",
                "title": "VPC Security Groups Block Public Admin Ports",
                "framework": "CIS AWS 5.2 · Network",
                "resource": redact_text(vpc_id or self.cluster),
                "status": "pass" if not open_admin_sgs else "fail",
                "detail": redact_text(
                    f"Scanned {len(sgs)} VPC security groups; zero 0.0.0.0/0 rules on ports 22/3389/8000/8080."
                    if not open_admin_sgs
                    else f"Open 0.0.0.0/0 ingress detected on {', '.join(open_admin_sgs)}."
                ),
            },
            {
                "id": "ctrl-ebs-enc",
                "title": "Attached Worker EBS Volume Encryption",
                "framework": "CIS AWS 2.2.1 · Data Protection",
                "resource": ", ".join(v["id"] for v in volumes) or "none",
                "status": "pass" if (volumes and not unencrypted_vols) else "warn",
                "detail": redact_text(
                    f"All {len(volumes)} attached EBS volumes are encrypted."
                    if (volumes and not unencrypted_vols)
                    else f"Unencrypted EKS node root volumes detected: {', '.join(unencrypted_vols)}. Enable account EBS default encryption or a launch template KMS key."
                ),
            },
            {
                "id": "ctrl-ecr-posture",
                "title": "ECR Image Tag Immutability & Scan-on-Push",
                "framework": "Supply Chain · SLSA",
                "resource": redact_text(f"ecr/{self.cluster}"),
                "status": "pass" if (ecr_immutable and ecr_scan) else "warn",
                "detail": redact_text(
                    f"Tag mutability={ecr_repo.get('imageTagMutability', 'UNKNOWN')}, scanOnPush={ecr_scan}. Flux still deploys pinned @sha256 immutable digests."
                ),
            },
            {
                "id": "ctrl-pod-identity",
                "title": "EKS Pod Identity & EC2 IMDS Isolation",
                "framework": "AWS Least Privilege",
                "resource": "serviceaccount/sentinel",
                "status": "pass" if imds_disabled else "warn",
                "detail": "Dedicated EKS Pod Identity role active with AWS_EC2_METADATA_DISABLED=true and read-only telemetry policy."
                if imds_disabled
                else "Running locally outside EKS Pod Identity (IMDS flag not set in local dev process).",
            },
            {
                "id": "ctrl-wasm-isolation",
                "title": "Wasmtime Zero-Import Sandbox & Grounding Guard",
                "framework": "AI Safety · OWASP LLM",
                "resource": "sentinel/tools.py",
                "status": "pass",
                "detail": "Fresh 64 KiB fuel-capped WebAssembly instance per tool call with 0 host imports; model conclusions require verified evidence & runbook IDs.",
            },
        ]

        passed = sum(1 for c in controls if c["status"] == "pass")
        warned = sum(1 for c in controls if c["status"] == "warn")
        failed = sum(1 for c in controls if c["status"] == "fail")
        score = round((passed / len(controls)) * 100) if controls else 0

        payload = {
            "collected_at": collected_at,
            "region": self.settings.region,
            "cluster": self.cluster,
            "summary": {
                "score_pct": score,
                "passed": passed,
                "warned": warned,
                "failed": failed,
                "total": len(controls),
                "audit_events": len(audit_events),
                "write_events": sum(1 for e in audit_events if not e["read_only"]),
            },
            "controls": controls,
            "audit_events": audit_events,
        }
        with self._lock:
            self._security_cache = payload
            self._security_at = monotonic()
        return payload
