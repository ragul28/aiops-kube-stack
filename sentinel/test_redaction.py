"""Unit tests for credential/PII redaction, nodegroup support, multi-instance costs, and Query metric."""

from __future__ import annotations

from datetime import UTC, datetime
import json
from types import SimpleNamespace
import unittest

from sentinel.live_aws import (
    EKS_CONTROL_PLANE_HR,
    GP3_GB_MONTH,
    HOURS_PER_MONTH,
    LiveTelemetry,
    ON_DEMAND_RATES_HR,
    redact_cloudtrail_resource,
    redact_principal,
    redact_text,
)


class _FakeEC2:
    def __init__(self, instances=None, volumes=None, spot_history=None, vpcs=None, security_groups=None):
        self.instances = instances or []
        self.volumes = volumes or []
        self.spot_history = spot_history or []
        self.vpcs = vpcs or [{"VpcId": "vpc-0123456789abcdef0", "CidrBlock": "10.82.0.0/16", "State": "available"}]
        self.security_groups = security_groups or []
        self.volume_filter_calls: list[list[str]] = []

    def describe_instances(self, Filters=None):
        return {"Reservations": [{"Instances": list(self.instances)}]} if self.instances else {"Reservations": []}

    def describe_volumes(self, Filters=None):
        requested: list[str] = []
        for f in Filters or []:
            if f.get("Name") == "attachment.instance-id":
                requested = list(f.get("Values") or [])
        self.volume_filter_calls.append(requested)
        if not requested:
            return {"Volumes": list(self.volumes)}
        matched = [
            v
            for v in self.volumes
            if any(att.get("InstanceId") in requested for att in (v.get("Attachments") or []))
        ]
        return {"Volumes": matched}

    def describe_spot_price_history(self, InstanceTypes=None, **kwargs):
        wanted = set(InstanceTypes or [])
        rows = [r for r in self.spot_history if not wanted or r.get("InstanceType", "g6e.xlarge") in wanted]
        return {"SpotPriceHistory": rows}

    def describe_vpcs(self, VpcIds=None):
        return {"Vpcs": list(self.vpcs)}

    def describe_security_groups(self, Filters=None):
        return {"SecurityGroups": list(self.security_groups)}


class _FakeEKS:
    def __init__(self, cluster=None, nodegroups=None):
        self.cluster = cluster or {
            "status": "ACTIVE",
            "version": "1.36",
            "resourcesVpcConfig": {
                "vpcId": "vpc-0123456789abcdef0",
                "subnetIds": ["subnet-01", "subnet-02"],
                "publicAccessCidrs": ["203.0.113.42/32"],
            },
        }
        self.nodegroups = nodegroups or {}
        self.described_nodegroups: list[str] = []

    def describe_cluster(self, name):
        return {"cluster": dict(self.cluster)}

    def describe_nodegroup(self, clusterName, nodegroupName):
        self.described_nodegroups.append(nodegroupName)
        return {"nodegroup": dict(self.nodegroups.get(nodegroupName, {"status": "ACTIVE"}))}


class _FakeCloudWatch:
    def __init__(self, results_by_id=None):
        self.results_by_id = results_by_id or {}
        self.last_queries: list[dict] = []

    def get_metric_data(self, MetricDataQueries=None, **kwargs):
        self.last_queries = list(MetricDataQueries or [])
        return {
            "MetricDataResults": [
                {"Id": q["Id"], "Values": list(self.results_by_id.get(q["Id"], []))}
                for q in self.last_queries
            ]
        }


class _FakeDynamoDB:
    def __init__(self, table=None):
        self.table = table or {
            "TableStatus": "ACTIVE",
            "ItemCount": 14,
            "TableSizeBytes": 4096,
            "BillingModeSummary": {"BillingMode": "PAY_PER_REQUEST"},
        }

    def describe_table(self, TableName):
        return {"Table": dict(self.table)}


class _FakeCloudTrail:
    def __init__(self, events=None):
        self.events = events or []

    def lookup_events(self, **kwargs):
        return {"Events": list(self.events)}


class _FakeS3:
    def __init__(self, objects=None, pab=None, encryption=None):
        self.objects = objects or []
        self.pab = pab if pab is not None else {
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        }
        self.encryption = encryption if encryption is not None else {
            "Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]
        }

    def list_objects_v2(self, Bucket, Prefix=""):
        return {"KeyCount": len(self.objects), "Contents": list(self.objects)}

    def get_public_access_block(self, Bucket):
        return {"PublicAccessBlockConfiguration": dict(self.pab)}

    def get_bucket_encryption(self, Bucket):
        return {"ServerSideEncryptionConfiguration": dict(self.encryption)}


class _FakeECR:
    def __init__(self, images=None, repositories=None):
        self.images = images or []
        self.repositories = repositories or [
            {"imageTagMutability": "IMMUTABLE", "imageScanningConfiguration": {"scanOnPush": True}}
        ]

    def describe_images(self, repositoryName):
        return {"imageDetails": list(self.images)}

    def describe_repositories(self, repositoryNames):
        return {"repositories": list(self.repositories)}


class _FakeSession:
    def __init__(self, clients):
        self._clients = clients

    def client(self, service_name, config=None):
        return self._clients[service_name]


def _make_settings(**overrides):
    defaults = {
        "cluster": "sentinelops",
        "table": "sentinelops-investigations",
        "region": "us-west-2",
        "report_bucket": "sentinelops-reports-123456789012",
        "vector_bucket": "sentinelops-vectors-123456789012",
        "vector_index": "runbooks-v1",
    }
    defaults.update(overrides)
    return SimpleNamespace(**defaults)


def _make_instance(
    instance_id: str,
    nodegroup: str,
    instance_type: str,
    az: str = "us-west-2a",
    private_ip: str = "10.82.1.10",
    lifecycle: str | None = None,
    launch_time: datetime | None = None,
):
    item = {
        "InstanceId": instance_id,
        "InstanceType": instance_type,
        "Placement": {"AvailabilityZone": az},
        "PrivateIpAddress": private_ip,
        "LaunchTime": launch_time or datetime(2026, 12, 31, 12, 0, 0, tzinfo=UTC),
        "Tags": [
            {"Key": "eks:cluster-name", "Value": "sentinelops"},
            {"Key": "eks:nodegroup-name", "Value": nodegroup},
        ],
    }
    if lifecycle:
        item["InstanceLifecycle"] = lifecycle
    return item


def _make_volume(vol_id: str, instance_id: str, size_gb: int = 80, encrypted: bool = True):
    return {
        "VolumeId": vol_id,
        "Size": size_gb,
        "VolumeType": "gp3",
        "Encrypted": encrypted,
        "AvailabilityZone": "us-west-2a",
        "State": "in-use",
        "Attachments": [{"InstanceId": instance_id}],
    }


def _make_telemetry(
    instances=None,
    volumes=None,
    spot_history=None,
    cloudwatch_results=None,
    cloudtrail_events=None,
    eks_cluster=None,
    eks_nodegroups=None,
    settings=None,
):
    ec2 = _FakeEC2(instances=instances, volumes=volumes, spot_history=spot_history)
    eks = _FakeEKS(cluster=eks_cluster, nodegroups=eks_nodegroups)
    cw = _FakeCloudWatch(results_by_id=cloudwatch_results)
    ddb = _FakeDynamoDB()
    ct = _FakeCloudTrail(events=cloudtrail_events)
    s3 = _FakeS3()
    ecr = _FakeECR()
    session = _FakeSession(
        {
            "ec2": ec2,
            "eks": eks,
            "cloudwatch": cw,
            "dynamodb": ddb,
            "cloudtrail": ct,
            "s3": s3,
            "ecr": ecr,
        }
    )
    telemetry = LiveTelemetry(settings or _make_settings(), session=session)
    return telemetry, {"ec2": ec2, "eks": eks, "cloudwatch": cw, "cloudtrail": ct}


class RedactionHelperTests(unittest.TestCase):
    def test_redact_text_credentials_and_secrets(self):
        jwt = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1c2VyMTIzNDU2In0.SflKxwRJSMeKKF2QT4fwpMeJf36POk6yJV_adQssw5c"
        sample = (
            f"Authorization: Bearer superSecretBearerToken999 "
            f"jwt={jwt} "
            f"AKIAIOSFODNN7EXAMPLE ASIA1234567890ABCDEF "
            f"AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY "
            f'{{"aws_session_token": "FwoGZXIvYXdzEBYaDExampleSessionToken"}} '
            f"AWS4-HMAC-SHA256 Credential=AKIAIOSFODNN7EXAMPLE/20261231/us-west-2/s3/aws4_request, SignedHeaders=host, Signature=deadbeef1234; "
            f"https://dbadmin:Sup3rPass!@db.internal:5432/sentinel?X-Amz-Security-Token=tok123&api_key=key456&ok=1 "
            f"Cookie: sessionid=abcdef1234567890; "
            f"hf_AbCdEfGhIjKlMnOpQrStUvWxYz "
            f"nvapi-AbCdEfGhIjKlMnOpQrStUvWxYz "
            f"ghp_1234567890abcdefghij1234567890abcdef"
        )
        redacted = redact_text(sample)

        for secret in (
            "superSecretBearerToken999",
            jwt,
            "AKIAIOSFODNN7EXAMPLE",
            "ASIA1234567890ABCDEF",
            "wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
            "FwoGZXIvYXdzEBYaDExampleSessionToken",
            "deadbeef1234",
            "dbadmin:Sup3rPass!",
            "tok123",
            "key456",
            "sessionid=abcdef1234567890",
            "hf_AbCdEfGhIjKlMnOpQrStUvWxYz",
            "nvapi-AbCdEfGhIjKlMnOpQrStUvWxYz",
            "ghp_1234567890abcdefghij1234567890abcdef",
        ):
            self.assertNotIn(secret, redacted)

        self.assertIn("https://[REDACTED_CREDENTIALS]@db.internal:5432/sentinel", redacted)
        self.assertIn("&ok=1", redacted)
        self.assertEqual(redacted, redact_text(redacted))

    def test_redact_text_private_key_blocks(self):
        pem = "prefix -----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEAsecret\n-----END RSA PRIVATE KEY----- suffix"
        redacted = redact_text(pem)
        self.assertNotIn("MIIEowIBAAKCAQEAsecret", redacted)
        self.assertIn("[REDACTED_PRIVATE_KEY]", redacted)
        self.assertIn("prefix", redacted)
        self.assertIn("suffix", redacted)

        truncated = "log: -----BEGIN EC PRIVATE KEY----- MHcCAQEEIPartialKeyData"
        redacted_trunc = redact_text(truncated)
        self.assertNotIn("MHcCAQEEIPartialKeyData", redacted_trunc)
        self.assertIn("[REDACTED_PRIVATE_KEY]", redacted_trunc)

    def test_redact_text_personal_data_and_operator_ips(self):
        sample = (
            "Alert sent to alice.smith@example.com, phone +1-415-555-0199 or (415) 555-0144, "
            "intl +44 20 7946 0958, ssn 123-45-6789, operator CIDR 203.0.113.42/32 from 198.51.100.24."
        )
        redacted = redact_text(sample)
        for pii in (
            "alice.smith@example.com",
            "415-555-0199",
            "555-0144",
            "7946 0958",
            "123-45-6789",
            "203.0.113.42",
            "198.51.100.24",
        ):
            self.assertNotIn(pii, redacted)
        self.assertIn("[REDACTED_EMAIL]", redacted)
        self.assertIn("[REDACTED_PHONE]", redacted)
        self.assertIn("[REDACTED_SSN]", redacted)
        self.assertIn("[REDACTED_CIDR]", redacted)
        self.assertIn("[REDACTED_IP]", redacted)

    def test_redact_aws_identity_while_preserving_metrics_and_resources(self):
        sample = (
            "Caller arn:aws:sts::123456789012:assumed-role/AdminRole/alice.smith and "
            "arn:aws:iam::123456789012:user/ragulan accessed "
            "arn:aws:eks:us-west-2:123456789012:cluster/sentinelops and "
            "arn:aws:dynamodb:us-west-2:123456789012:table/sentinelops-investigations; "
            'account_id="123456789012" bucket=sentinelops-reports-123456789012 '
            "image=123456789012.dkr.ecr.us-west-2.amazonaws.com/sentinelops@sha256:abcdef0123456789; "
            "EC2 i-0abc123def4567890 vol-0123456789abcdef0 vpc-0123456789abcdef0 (10.82.0.0/16, 10.82.1.45, 0.0.0.0/0); "
            "nodegroup gpu-secure cpu-secure pod/sentinel-7d9f8c6b4d-x2k9p; "
            "metrics: prompt_tokens=512 completion_tokens=128 peak 842.50 MB/min CPU 18.4% $1.423/hr "
            "Query latency peak 2.10 ms at 2026-12-31T19:34:17Z."
        )
        redacted = redact_text(sample)

        self.assertNotIn("123456789012", redacted)
        self.assertNotIn("alice.smith", redacted)
        self.assertNotIn("ragulan", redacted)
        self.assertNotIn("AdminRole", redacted)

        # Necessary resource names and business metrics are preserved
        for preserved in (
            "cluster/sentinelops",
            "table/sentinelops-investigations",
            "sentinelops-reports-[REDACTED_ACCOUNT]",
            "[REDACTED_ACCOUNT].dkr.ecr.us-west-2.amazonaws.com/sentinelops@sha256:abcdef0123456789",
            "i-0abc123def4567890",
            "vol-0123456789abcdef0",
            "vpc-0123456789abcdef0",
            "10.82.0.0/16",
            "10.82.1.45",
            "0.0.0.0/0",
            "gpu-secure",
            "cpu-secure",
            "pod/sentinel-7d9f8c6b4d-x2k9p",
            "prompt_tokens=512",
            "completion_tokens=128",
            "842.50 MB/min",
            "18.4%",
            "$1.423/hr",
            "Query latency peak 2.10 ms",
            "2026-12-31T19:34:17Z",
        ):
            self.assertIn(preserved, redacted)

        self.assertEqual(redacted, redact_text(redacted))

    def test_redact_principal_and_cloudtrail_resources(self):
        self.assertEqual(redact_principal(""), "aws-service")
        self.assertEqual(redact_principal("aws-service"), "aws-service")
        self.assertEqual(redact_principal("AutoScaling"), "AutoScaling")
        self.assertEqual(redact_principal("eks.amazonaws.com"), "eks.amazonaws.com")
        self.assertEqual(redact_principal("ragulan"), "[REDACTED_PRINCIPAL]")
        self.assertEqual(redact_principal("alice@example.com"), "[REDACTED_PRINCIPAL]")
        self.assertEqual(redact_principal("root"), "[REDACTED_PRINCIPAL]")

        self.assertEqual(
            redact_cloudtrail_resource("AWS::IAM::AccessKey", "AKIAIOSFODNN7EXAMPLE"),
            "AccessKey:[REDACTED_AWS_KEY]",
        )
        self.assertEqual(
            redact_cloudtrail_resource("AWS::IAM::User", "ragulan"),
            "User:[REDACTED_PRINCIPAL]",
        )
        self.assertEqual(
            redact_cloudtrail_resource(
                "AWS::STS::AssumedRole",
                "arn:aws:sts::123456789012:assumed-role/AdminRole/ragulan",
            ),
            "AssumedRole:[REDACTED_PRINCIPAL]",
        )
        self.assertEqual(
            redact_cloudtrail_resource("AWS::EC2::Instance", "i-0abc123def4567890"),
            "Instance:i-0abc123def4567890",
        )
        self.assertEqual(
            redact_cloudtrail_resource("AWS::S3::Bucket", "sentinelops-reports-123456789012"),
            "Bucket:sentinelops-reports-[REDACTED_ACCOUNT]",
        )


class LiveTelemetryRedactionAndRolloutTests(unittest.TestCase):
    def test_collect_logs_and_collect_redact_before_disclosure(self):
        gpu_inst = _make_instance("i-0gpu0000000000001", "gpu-secure", "g6e.xlarge", lifecycle="spot")
        cpu_inst = _make_instance("i-0cpu0000000000001", "cpu-secure", "t3.large")
        ct_events = [
            {
                "EventId": "evt-1",
                "EventTime": datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC),
                "EventName": "CreateAccessKey",
                "EventSource": "ec2.amazonaws.com",
                "Username": "ragulan",
                "ReadOnly": "false",
                "Resources": [
                    {"ResourceType": "AWS::IAM::AccessKey", "ResourceName": "AKIAIOSFODNN7EXAMPLE"},
                    {"ResourceType": "AWS::IAM::User", "ResourceName": "ragulan"},
                    {"ResourceType": "AWS::EC2::Instance", "ResourceName": "i-0gpu0000000000001"},
                ],
            }
        ]
        telemetry, _ = _make_telemetry(
            instances=[gpu_inst, cpu_inst],
            volumes=[_make_volume("vol-0001", "i-0gpu0000000000001", 100)],
            spot_history=[
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.20", "Timestamp": datetime(2026, 12, 31, 17, 0, tzinfo=UTC)},
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.25", "Timestamp": datetime(2026, 12, 31, 18, 0, tzinfo=UTC)},
            ],
            cloudtrail_events=ct_events,
        )
        telemetry._k8s_observe = lambda: (
            [
                {
                    "timestamp": "2026-12-31T18:01:00Z",
                    "source": "k8s-pod-log",
                    "resource": "pod/sentinel-7d9f8c6b4d-x2k9p",
                    "service": "sentinel",
                    "phase": "Running",
                    "level": "info",
                    "message": (
                        "GET /api/live Authorization: Bearer secretTok987654 "
                        "user=alice@example.com phone=+1-415-555-0199 "
                        "prompt_tokens=512 latency_ms=14.2"
                    ),
                }
            ],
            [
                {
                    "timestamp": "2026-12-31T18:02:00Z",
                    "source": "k8s-event",
                    "resource": "Pod/sentinel-7d9f8c6b4d-x2k9p",
                    "level": "info",
                    "reason": "Pulling",
                    "message": (
                        "Pulling image 123456789012.dkr.ecr.us-west-2.amazonaws.com/sentinelops@sha256:abcdef0123456789 "
                        "by arn:aws:sts::123456789012:assumed-role/OpsAdmin/ragulan"
                    ),
                }
            ],
        )

        logs_payload = telemetry.collect_logs(force=True)
        scenarios, evidence_by_id = telemetry.collect(force=True)
        serialized = json.dumps({"logs": logs_payload, "scenarios": scenarios, "evidence": evidence_by_id})

        for leaked in (
            "secretTok987654",
            "alice@example.com",
            "415-555-0199",
            "AKIAIOSFODNN7EXAMPLE",
            "ragulan",
            "123456789012",
            "OpsAdmin",
        ):
            self.assertNotIn(leaked, serialized)

        # Business metrics and necessary resource names remain intact
        self.assertIn("prompt_tokens=512", serialized)
        self.assertIn("latency_ms=14.2", serialized)
        self.assertIn("i-0gpu0000000000001", serialized)
        self.assertIn("sentinelops-investigations", serialized)
        self.assertIn("sentinelops@sha256:abcdef0123456789", serialized)

    def test_collect_security_redacts_operator_cidr_and_account_details(self):
        telemetry, _ = _make_telemetry(
            instances=[_make_instance("i-0cpu0000000000001", "cpu-secure", "t3.large")],
            volumes=[_make_volume("vol-0001", "i-0cpu0000000000001", 50, encrypted=True)],
            eks_cluster={
                "status": "ACTIVE",
                "version": "1.36",
                "resourcesVpcConfig": {
                    "vpcId": "vpc-0123456789abcdef0",
                    "subnetIds": ["subnet-01"],
                    "publicAccessCidrs": ["203.0.113.42/32"],
                },
            },
            cloudtrail_events=[
                {
                    "EventId": "evt-sec-1",
                    "EventTime": datetime(2026, 12, 31, 18, 0, 0, tzinfo=UTC),
                    "EventName": "DescribeCluster",
                    "EventSource": "eks.amazonaws.com",
                    "Username": "alice@corp.io",
                    "ReadOnly": "true",
                    "Resources": [{"ResourceType": "AWS::EKS::Cluster", "ResourceName": "sentinelops"}],
                }
            ],
        )

        security = telemetry.collect_security(force=True)
        serialized = json.dumps(security)
        self.assertNotIn("203.0.113.42", serialized)
        self.assertNotIn("123456789012", serialized)
        self.assertNotIn("alice@corp.io", serialized)
        self.assertIn("sentinelops-reports-[REDACTED_ACCOUNT]", serialized)
        self.assertIn("0.0.0.0/0", serialized)

        cidr_ctrl = next(c for c in security["controls"] if c["id"] == "ctrl-eks-cidr")
        self.assertEqual(cidr_ctrl["status"], "pass")
        self.assertIn("1 allowlisted", cidr_ctrl["detail"])

        # Open 0.0.0.0/0 alongside an operator CIDR must fail without disclosing the operator CIDR
        telemetry_open, _ = _make_telemetry(
            eks_cluster={
                "status": "ACTIVE",
                "version": "1.36",
                "resourcesVpcConfig": {
                    "vpcId": "vpc-0123456789abcdef0",
                    "subnetIds": ["subnet-01"],
                    "publicAccessCidrs": ["0.0.0.0/0", "203.0.113.42/32"],
                },
            }
        )
        security_open = telemetry_open.collect_security(force=True)
        cidr_ctrl_open = next(c for c in security_open["controls"] if c["id"] == "ctrl-eks-cidr")
        self.assertEqual(cidr_ctrl_open["status"], "fail")
        self.assertIn("0.0.0.0/0", cidr_ctrl_open["detail"])
        self.assertNotIn("203.0.113.42", json.dumps(security_open))

    def test_renamed_nodegroups_cpu_secure_and_gpu_secure(self):
        gpu_inst = _make_instance("i-0gpusec0000000001", "gpu-secure", "g6e.xlarge", lifecycle="spot")
        cpu_inst = _make_instance("i-0cpusec0000000001", "cpu-secure", "t3.large")
        telemetry, clients = _make_telemetry(
            instances=[gpu_inst, cpu_inst],
            volumes=[
                _make_volume("vol-g1", "i-0gpusec0000000001", 100),
                _make_volume("vol-c1", "i-0cpusec0000000001", 50),
            ],
            spot_history=[
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.15", "Timestamp": datetime(2026, 12, 31, 17, 0, tzinfo=UTC)},
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.20", "Timestamp": datetime(2026, 12, 31, 18, 0, tzinfo=UTC)},
            ],
            eks_nodegroups={
                "gpu-secure": {"status": "ACTIVE", "capacityType": "SPOT", "scalingConfig": {"desiredSize": 1, "minSize": 0, "maxSize": 2}},
                "cpu-secure": {"status": "ACTIVE", "capacityType": "ON_DEMAND"},
            },
        )
        telemetry._k8s_observe = lambda: ([], [])

        scenarios, evidence_by_id = telemetry.collect(force=True)
        scenario_ids = {s["id"] for s in scenarios}
        self.assertEqual(
            scenario_ids,
            {"live-gpu-ingress", "live-gpu-cpu", "live-cpu-node", "live-dynamodb", "live-cost-runrate"},
        )
        self.assertIn("gpu-secure", clients["eks"].described_nodegroups)
        self.assertIn("cpu-secure", clients["eks"].described_nodegroups)
        self.assertIn("gpu-secure", evidence_by_id["live-gpu-ingress"][1]["text"])
        self.assertIn("cpu-secure", evidence_by_id["live-cpu-node"][1]["text"])

    def test_legacy_nodegroups_cpu_and_gpu_supported(self):
        gpu_inst = _make_instance("i-0gpuleg0000000001", "gpu", "g6e.xlarge", lifecycle="spot")
        cpu_inst = _make_instance("i-0cpuleg0000000001", "cpu", "t3.large")
        telemetry, _ = _make_telemetry(
            instances=[gpu_inst, cpu_inst],
            volumes=[
                _make_volume("vol-g1", "i-0gpuleg0000000001", 80),
                _make_volume("vol-c1", "i-0cpuleg0000000001", 40),
            ],
            spot_history=[
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.10", "Timestamp": datetime(2026, 12, 31, 17, 0, tzinfo=UTC)},
                {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.15", "Timestamp": datetime(2026, 12, 31, 18, 0, tzinfo=UTC)},
            ],
        )
        telemetry._k8s_observe = lambda: ([], [])

        scenarios, evidence_by_id = telemetry.collect(force=True)
        scenario_ids = {s["id"] for s in scenarios}
        self.assertEqual(
            scenario_ids,
            {"live-gpu-ingress", "live-gpu-cpu", "live-cpu-node", "live-dynamodb", "live-cost-runrate"},
        )
        self.assertIn("nodegroup gpu", evidence_by_id["live-gpu-ingress"][1]["text"])
        self.assertIn("nodegroup cpu", evidence_by_id["live-cpu-node"][1]["text"])

    def test_rollout_multiple_instances_cost_accounting_and_preference(self):
        # Simultaneous rollout: both *-secure and legacy nodegroups running
        gpu_sec = _make_instance("i-0gpusec0000000001", "gpu-secure", "g6e.xlarge", az="us-west-2a", lifecycle="spot")
        gpu_leg = _make_instance("i-0gpuleg0000000002", "gpu", "g6e.xlarge", az="us-west-2b", lifecycle="spot")
        cpu_sec = _make_instance("i-0cpusec0000000001", "cpu-secure", "t3.large", az="us-west-2a")
        cpu_leg = _make_instance("i-0cpuleg0000000002", "cpu", "m6i.large", az="us-west-2b")
        volumes = [
            _make_volume("vol-g1", "i-0gpusec0000000001", 100),
            _make_volume("vol-g2", "i-0gpuleg0000000002", 100),
            _make_volume("vol-c1", "i-0cpusec0000000001", 50),
            _make_volume("vol-c2", "i-0cpuleg0000000002", 50),
        ]
        spot_history = [
            {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.10", "Timestamp": datetime(2026, 12, 31, 17, 0, tzinfo=UTC)},
            {"AvailabilityZone": "us-west-2a", "SpotPrice": "1.20", "Timestamp": datetime(2026, 12, 31, 18, 0, tzinfo=UTC)},
            {"AvailabilityZone": "us-west-2b", "SpotPrice": "1.30", "Timestamp": datetime(2026, 12, 31, 17, 0, tzinfo=UTC)},
            {"AvailabilityZone": "us-west-2b", "SpotPrice": "1.35", "Timestamp": datetime(2026, 12, 31, 18, 0, tzinfo=UTC)},
        ]
        telemetry, clients = _make_telemetry(
            instances=[gpu_leg, cpu_leg, gpu_sec, cpu_sec],
            volumes=volumes,
            spot_history=spot_history,
        )
        telemetry._k8s_observe = lambda: ([], [])

        scenarios, evidence_by_id = telemetry.collect(force=True)
        overview = telemetry.collect_overview(force=True)

        # Primary telemetry prefers gpu-secure and cpu-secure over legacy groups
        gpu_scenario = next(s for s in scenarios if s["id"] == "live-gpu-ingress")
        cpu_scenario = next(s for s in scenarios if s["id"] == "live-cpu-node")
        self.assertIn("i-0gpusec0000000001", gpu_scenario["service"])
        self.assertIn("i-0cpusec0000000001", cpu_scenario["service"])
        self.assertIn("gpu-secure", evidence_by_id["live-gpu-ingress"][1]["text"])
        self.assertIn("cpu-secure", evidence_by_id["live-cpu-node"][1]["text"])

        # Volumes queried across ALL 4 instances
        self.assertEqual(
            set(clients["ec2"].volume_filter_calls[-1]),
            {"i-0gpusec0000000001", "i-0gpuleg0000000002", "i-0cpusec0000000001", "i-0cpuleg0000000002"},
        )
        self.assertEqual(overview["summary"]["ebs_total_gb"], 300)

        # Overview costs account for BOTH GPU instances and BOTH CPU instances
        cost_by_id = {c["id"]: c for c in overview["cost_breakdown"]}
        expected_gpu_hr = round(1.20 + 1.35, 4)
        expected_cpu_hr = round(ON_DEMAND_RATES_HR["t3.large"] + ON_DEMAND_RATES_HR["m6i.large"], 4)
        expected_ebs_hr = round((300 * GP3_GB_MONTH) / HOURS_PER_MONTH, 4)
        self.assertEqual(cost_by_id["cost-gpu"]["hourly_usd"], expected_gpu_hr)
        self.assertEqual(cost_by_id["cost-cpu"]["hourly_usd"], expected_cpu_hr)
        self.assertEqual(cost_by_id["cost-ebs"]["hourly_usd"], expected_ebs_hr)
        self.assertAlmostEqual(
            overview["summary"]["hourly_usd"],
            round(expected_gpu_hr + EKS_CONTROL_PLANE_HR + expected_cpu_hr + expected_ebs_hr + 0.001, 4),
            places=4,
        )

        # Run-rate series in collect() also reflects all 4 running instances
        cost_scenario = next(s for s in scenarios if s["id"] == "live-cost-runrate")
        expected_base_hr = EKS_CONTROL_PLANE_HR + expected_cpu_hr + (300 * GP3_GB_MONTH) / HOURS_PER_MONTH
        expected_latest_runrate = round(expected_base_hr + 1.35 + 1.20, 3)
        self.assertEqual(cost_scenario["series"][-1], expected_latest_runrate)

        # Overview redacts account IDs in bucket resources while preserving bucket base names
        overview_json = json.dumps(overview)
        self.assertNotIn("123456789012", overview_json)
        self.assertIn("sentinelops-reports-[REDACTED_ACCOUNT]", overview_json)

    def test_dynamodb_query_metric_replaces_scan(self):
        telemetry, clients = _make_telemetry(
            instances=[_make_instance("i-0cpu0000000000001", "cpu-secure", "t3.large")],
            cloudwatch_results={
                "ddb_rcu": [4.0, 6.0],
                "ddb_wcu": [1.0, 2.0],
                "ddb_lat_put": [3.5, 4.5],
                "ddb_lat_query": [1.8, 2.4],
            },
        )
        telemetry._k8s_observe = lambda: ([], [])

        scenarios, evidence_by_id = telemetry.collect(force=True)

        query_ops = [
            d["Value"]
            for q in clients["cloudwatch"].last_queries
            for d in q["MetricStat"]["Metric"].get("Dimensions", [])
            if d["Name"] == "Operation"
        ]
        query_ids = [q["Id"] for q in clients["cloudwatch"].last_queries]
        self.assertIn("Query", query_ops)
        self.assertNotIn("Scan", query_ops)
        self.assertIn("ddb_lat_query", query_ids)
        self.assertNotIn("ddb_lat_scan", query_ids)

        ddb_scenario = next(s for s in scenarios if s["id"] == "live-dynamodb")
        corr_labels = [m["label"] for m in ddb_scenario["correlating_metrics"]]
        self.assertIn("Query latency", corr_labels)
        self.assertNotIn("Scan latency", corr_labels)
        query_metric = next(m for m in ddb_scenario["correlating_metrics"] if m["label"] == "Query latency")
        self.assertEqual(query_metric["latest"], "2.4 ms")
        self.assertEqual(query_metric["peak"], "2.4 ms")

        ev_text = " ".join(e["text"] for e in evidence_by_id["live-dynamodb"])
        self.assertIn("Query latency peak 2.40 ms (2 samples)", ev_text)
        self.assertNotIn("Scan latency", ev_text)


if __name__ == "__main__":
    unittest.main()
