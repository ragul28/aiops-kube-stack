from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from dataclasses import replace
import json
from math import sqrt
import os
import re
from threading import Event, Lock
from time import monotonic, sleep
import unittest
from unittest.mock import Mock, patch
from zlib import crc32

from botocore.exceptions import ClientError
from fastapi.testclient import TestClient
import httpx

from sentinel.jobs import HISTORY_INDEX, LEASE_MS, QUEUE_INDEX, LeaseLost
from sentinel.live_aws import LiveTelemetry
from sentinel.scenarios import EVIDENCE, RUNBOOKS, SCENARIOS
from sentinel.server import (
    DIMENSIONS,
    MAX_JOBS,
    OBJECTIVE_CHAT,
    OBJECTIVE_HEADER,
    OBJECTIVE_INVESTIGATION,
    Nemotron,
    Settings,
    Storage,
    create_app,
    investigate,
    parse_max_jobs,
)


SETTINGS = Settings(
    "us-east-1", "test-vectors", "test-index", "test-reports", "test-history", "http://nemotron:8000/v1", "nemotron"
)


class InvestigationTests(unittest.TestCase):
    def setUp(self):
        self.dynamo = Mock()
        self.vectors = Mock()
        self.s3 = Mock()
        self.items = {}
        self.index = []
        self.model_requests = []
        lock = Lock()
        self.enterContext(patch("sentinel.server.POLL_SECONDS", 0.02))

        def condition_failed():
            return ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "UpdateItem")

        def put_item(TableName, Item, ConditionExpression):
            with lock:
                report_id = Item["id"]["S"]
                if report_id in self.items:
                    raise condition_failed()
                self.items[report_id] = deepcopy(Item)

        def get_item(TableName, Key, ConsistentRead):
            with lock:
                return {"Item": deepcopy(self.items.get(Key["id"]["S"]))}

        def query(IndexName, ExpressionAttributeValues, Limit, ExclusiveStartKey=None, **_):
            with lock:
                if IndexName == QUEUE_INDEX:
                    due = [
                        item for item in self.items.values()
                        if "queue_partition" in item
                        and int(item["available_at"]["N"]) <= int(ExpressionAttributeValues[":now"]["N"])
                    ]
                    due.sort(key=lambda item: int(item["available_at"]["N"]))
                    return {"Items": [{"id": item["id"]} for item in due[:Limit]]}
                self.assertEqual(IndexName, HISTORY_INDEX)
                reports = sorted(
                    (item for item in self.items.values() if "history_order" in item),
                    key=lambda item: item["history_order"]["S"],
                    reverse=True,
                )
                if ExclusiveStartKey:
                    reports = [
                        item for item in reports
                        if item["history_order"]["S"] < ExclusiveStartKey["history_order"]["S"]
                    ]
                page_length = min(Limit, 2)
                page = {"Items": [{"report": item["report"]} for item in reports[:page_length]]}
                if len(reports) > page_length:
                    page["LastEvaluatedKey"] = {"history_order": reports[page_length - 1]["history_order"]}
                return page

        def update_item(Key, ConditionExpression, UpdateExpression, ExpressionAttributeValues, **_):
            with lock:
                item = self.items[Key["id"]["S"]]
                values = ExpressionAttributeValues
                available = int(item.get("available_at", {"N": "0"})["N"])
                now = int(values[":now"]["N"])
                if ConditionExpression.startswith("queue_partition"):
                    if "queue_partition" not in item or available > now:
                        raise condition_failed()
                    attempt = int(item.get("job_attempt", {"N": "0"})["N"]) + 1
                    item.update(
                        lease_token=values[":token"],
                        available_at=values[":expires"],
                        job_attempt={"N": str(attempt)},
                    )
                    return {"Attributes": deepcopy(item)}
                if item.get("lease_token") != values[":token"] or available <= now:
                    raise condition_failed()
                if ":expires" in values:
                    item["available_at"] = values[":expires"]
                if ":report" in values:
                    item.update(report=values[":report"], status=values[":status"])
                if "REMOVE" in UpdateExpression:
                    for field in ("queue_partition", "available_at", "lease_token", "job_input"):
                        del item[field]
                return {}

        def put_vectors(vectorBucketName, indexName, vectors):
            self.index = vectors

        def query_vectors(vectorBucketName, indexName, topK, queryVector, returnMetadata, returnDistance):
            vector = queryVector["float32"]
            matches = [
                {
                    "key": stored["key"],
                    "distance": 1 - sum(a * b for a, b in zip(vector, stored["data"]["float32"])),
                    "metadata": stored["metadata"],
                }
                for stored in self.index
            ]
            return {"vectors": sorted(matches, key=lambda match: match["distance"])[:topK]}

        def embed(texts):
            for text in [texts] if isinstance(texts, str) else texts:
                counts = [0.0] * DIMENSIONS
                for word in re.findall(r"[a-z][a-z0-9]+", text.lower()):
                    counts[crc32(word.encode("ascii")) % DIMENSIONS] += 1
                norm = sqrt(sum(count * count for count in counts))
                yield Mock(tolist=lambda: [count / norm for count in counts])

        self.dynamo.put_item.side_effect = put_item
        self.dynamo.get_item.side_effect = get_item
        self.dynamo.query.side_effect = query
        self.dynamo.update_item.side_effect = update_item
        self.vectors.put_vectors.side_effect = put_vectors
        self.vectors.query_vectors.side_effect = query_vectors
        clients = {"dynamodb": self.dynamo, "s3vectors": self.vectors, "s3": self.s3}
        with (
            patch("sentinel.server.boto3.session.Session") as session,
            patch("sentinel.server.TextEmbedding") as embedding,
        ):
            session.return_value.client.side_effect = lambda service, **_: clients[service]
            embedding.return_value.passage_embed.side_effect = embed
            embedding.return_value.query_embed.side_effect = embed
            self.storage = Storage(SETTINGS)

    def serve(self, handler=None, telemetry=None, settings=SETTINGS):
        model = Nemotron(settings)
        model.client.close()
        model.client = httpx.Client(
            base_url=settings.model_url + "/",
            transport=httpx.MockTransport(handler or self.inference),
        )
        client = self.enterContext(TestClient(create_app(settings, self.storage, model, telemetry)))
        self.until(lambda: client.get("/health").status_code == 200)
        return client

    def inference(self, request, *, native=True, grounded=True):
        if request.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": SETTINGS.model_name}]})
        payload = json.loads(request.content)
        self.model_requests.append(payload)
        context = json.loads(payload["messages"][1]["content"].splitlines()[0])
        scenario_id = context["scenario"]["id"]
        summary = any(
            "trusted analysis result is" in message["content"] or "WebAssembly result is" in message["content"]
            for message in payload["messages"]
        )
        decision = {"name": "analyze_series", "arguments": {"scenario": scenario_id}}
        if summary:
            evidence_id = context["evidence"][0]["id"] if grounded else "invented"
            content = {
                "conclusion": f"Synthetic cause grounded in {evidence_id}.",
                "actions": ["Inspect the synthetic evidence."],
                "evidence_ids": [evidence_id],
                "citation_ids": [context["runbooks"][0]["id"]],
            }
            message = {"content": json.dumps(content)}
        elif "tools" in payload:
            if not native:
                return httpx.Response(400, json={"error": "Native tool parser unavailable."})
            function = {**decision, "arguments": json.dumps(decision["arguments"])}
            message = {"tool_calls": [{"type": "function", "id": "call-1", "function": function}]}
        else:
            message = {"content": f"```json\n{json.dumps(decision)}\n```"}
        return httpx.Response(200, json={"choices": [{"message": message}]})

    def until(self, condition):
        deadline = monotonic() + 4
        while monotonic() < deadline:
            if result := condition():
                return result
            sleep(0.01)
        self.fail("Condition was not reached before timeout.")

    def start(self, client, scenario):
        response = client.post("/api/investigations", json={"scenario": scenario})
        self.assertEqual(response.status_code, 202, response.text)
        return response.json()["id"]

    def finish(self, client, report_id):
        def terminal_state():
            response = client.get(f"/api/investigations/{report_id}")
            self.assertEqual(response.status_code, 200, response.text)
            report = response.json()
            return report if report["status"] != "running" else None

        return self.until(terminal_state)

    def test_all_scenarios_retrieve_and_archive_grounded_reports(self):
        client = self.serve()
        self.assertEqual(client.get("/api/scenarios").json(), SCENARIOS)
        self.assertEqual(
            client.get("/api/status").json(),
            {"model": "nemotron", "region": "us-east-1", "ready": True, "diagnostics_enabled": False},
        )
        self.assertEqual(len(self.index), len(RUNBOOKS))
        report_ids = []
        for scenario in SCENARIOS:
            with self.subTest(scenario=scenario["id"]):
                report_id = self.start(client, scenario["id"])
                report_ids.append(report_id)
                report = self.finish(client, report_id)
                self.assertEqual(report["status"], "complete", report)
                self.assertEqual(report["evidence"], EVIDENCE[scenario["id"]])
                self.assertEqual(report["citations"][0]["id"], scenario["id"])
                self.assertAlmostEqual(report["analysis"]["peak"], max(scenario["series"]))
                archive_args = self.s3.put_object.call_args.kwargs
                self.assertEqual(archive_args["Key"], f"reports/{report_id}.json")
                archive = json.loads(archive_args["Body"])
                self.assertEqual(archive.pop("scenario_snapshot"), scenario)
                grounding = archive.pop("grounding")
                self.assertEqual(grounding["citation_ids"], [scenario["id"]])
                self.assertEqual(grounding["evidence_ids"], [report["evidence"][0]["id"]])
                self.assertEqual(archive, report)

        query = self.vectors.query_vectors.call_args.kwargs
        vector = query["queryVector"]["float32"]
        self.assertEqual(len(vector), DIMENSIONS)
        self.assertAlmostEqual(sqrt(sum(x * x for x in vector)), 1)
        self.assertTrue(query["returnMetadata"])
        self.assertTrue(query["returnDistance"])
        self.assertEqual(len(self.model_requests), 2 * len(SCENARIOS))
        self.assertEqual([report["id"] for report in client.get("/api/investigations").json()], report_ids[::-1])
        limited = client.get("/api/investigations?limit=2").json()
        self.assertEqual([report["id"] for report in limited], list(reversed(report_ids[-2:])))
        self.assertEqual(client.get("/api/investigations?limit=51").status_code, 422)
        self.dynamo.scan.assert_not_called()
        self.assertEqual(client.post("/api/investigations", json={"scenario": "unknown"}).status_code, 404)
        self.assertEqual(client.get("/api/investigations/not-a-uuid").status_code, 404)

    def test_model_must_generate_a_valid_structured_decision_and_grounding(self):
        client = self.serve(lambda request: self.inference(request, native=False, grounded=False))
        with self.assertLogs("sentinel.server", "INFO"):
            report = self.finish(client, self.start(client, "batch"))
        self.assertEqual(report["status"], "failed")
        self.assertIn("Nemotron report", report["error"])
        self.assertNotIn("conclusion", report)
        self.assertTrue(any("structured tool call" in step["detail"] for step in report["steps"]))
        self.s3.put_object.assert_not_called()

    def test_jobs_queue_when_workers_are_busy(self):
        release = Event()

        def inference(request):
            if request.url.path == "/v1/chat/completions" and not release.wait(3):
                raise RuntimeError("Test did not release the investigation workers.")
            return self.inference(request)

        client = self.serve(inference, settings=replace(SETTINGS, max_jobs=2))
        try:
            report_ids = [self.start(client, scenario) for scenario in ("batch", "api")]
            self.until(lambda: all("lease_token" in self.items[report_id] for report_id in report_ids))
            for report_id in report_ids:
                self.assertEqual(client.get(f"/api/investigations/{report_id}").json()["status"], "running")
            queued = self.start(client, "infra")
            self.assertEqual(client.get(f"/api/investigations/{queued}").json()["status"], "running")
            self.assertNotIn("lease_token", self.items[queued])
        finally:
            release.set()
        for report_id in [*report_ids, queued]:
            self.assertEqual(self.finish(client, report_id)["status"], "complete")

    def test_archive_failure_does_not_publish_a_complete_report(self):
        self.s3.put_object.side_effect = RuntimeError("S3 test failure")
        client = self.serve()
        with self.assertLogs("sentinel.server", "ERROR"):
            report = self.finish(client, self.start(client, "api"))
        self.assertEqual(report["status"], "failed")
        self.assertIn("S3 evidence archive", report["error"])
        self.assertNotIn("conclusion", report)

    def test_expired_job_is_recovered_and_the_old_worker_is_fenced(self):
        scenario = SCENARIOS[0]
        report = {
            "id": "a0000000-0000-4000-8000-000000000001",
            "scenario": scenario["id"],
            "source": "simulation",
            "created": "2026-12-31T00:00:00.000Z",
            "status": "running",
            "steps": [{"label": "Investigation started", "detail": "Accepted.", "at": "2026-12-31T00:00:00.000Z"}],
            "model": "nemotron",
        }
        report_id = report["id"]
        with patch("sentinel.jobs.now_ms", return_value=1000) as clock:
            self.storage.enqueue(report, scenario, EVIDENCE[scenario["id"]])
            with ThreadPoolExecutor(max_workers=2) as workers:
                claims = list(workers.map(self.storage.claim, [report_id, report_id]))
            active = [job for job in claims if job is not None]
            self.assertEqual(len(active), 1)
            first = active[0]
            self.assertEqual(first.lease.attempt, 1)
            self.storage.index_runbooks()
            interrupted = Mock()
            interrupted.choose_analysis.side_effect = httpx.ConnectError("GPU worker unavailable")
            with self.assertLogs("sentinel.server", "WARNING"):
                investigate(self.storage, interrupted, first)
            self.assertEqual(self.storage.get(report_id)["status"], "running")
            self.storage.save({**report, "steps": [*report["steps"], {"label": "Old progress"}]}, first.lease)

            clock.return_value += LEASE_MS // 2
            self.storage.renew(first.lease)
            clock.return_value += LEASE_MS // 2
            self.assertEqual(self.storage.due(2), [])
            self.assertIsNone(self.storage.claim(report_id))

            clock.return_value += LEASE_MS // 2
            self.assertEqual(self.storage.due(2), [report_id])
            with self.assertRaises(LeaseLost):
                self.storage.save(report, first.lease)
            with patch.dict(EVIDENCE, {scenario["id"]: []}):
                client = self.serve()
                recovered = self.finish(client, report_id)
            self.assertEqual(recovered["status"], "complete")
            self.assertEqual(recovered["evidence"], EVIDENCE[scenario["id"]])
            self.assertEqual(recovered["steps"][1]["label"], "Investigation resumed")
            self.assertNotIn("Old progress", [step["label"] for step in recovered["steps"]])
            archive = self.s3.put_object.call_args.kwargs
            self.assertRegex(archive["Key"], rf"^reports/{report_id}/[a-f0-9-]+\.json$")
            self.assertEqual(json.loads(archive["Body"])["scenario_snapshot"], scenario)
            self.assertEqual(self.storage.due(2), [])
            with self.assertRaises(LeaseLost):
                self.storage.save({**report, "status": "failed"}, first.lease)
            self.assertEqual(self.storage.get(report_id), recovered)

    def test_live_aws_telemetry_mode_collects_and_investigates_end_to_end(self):
        ec2 = Mock()
        eks = Mock()
        cw = Mock()
        ddb = Mock()
        ct = Mock()
        s3_ro = Mock()
        ecr = Mock()
        ec2.describe_instances.return_value = {
            "Reservations": [
                {
                    "Instances": [
                        {
                            "InstanceId": "i-gpu123",
                            "InstanceType": "g6e.xlarge",
                            "InstanceLifecycle": "spot",
                            "PrivateIpAddress": "10.82.1.10",
                            "Placement": {"AvailabilityZone": "us-east-1b"},
                            "Tags": [{"Key": "eks:nodegroup-name", "Value": "gpu"}],
                        },
                        {
                            "InstanceId": "i-cpu456",
                            "InstanceType": "t3.large",
                            "PrivateIpAddress": "10.82.0.10",
                            "Placement": {"AvailabilityZone": "us-east-1a"},
                            "Tags": [{"Key": "eks:nodegroup-name", "Value": "cpu"}],
                        },
                    ]
                }
            ]
        }
        ec2.describe_volumes.return_value = {
            "Volumes": [
                {"VolumeId": "vol-1", "Size": 160, "VolumeType": "gp3", "Encrypted": False, "AvailabilityZone": "us-east-1b", "State": "in-use", "Attachments": [{"InstanceId": "i-gpu123"}]},
                {"VolumeId": "vol-2", "Size": 40, "VolumeType": "gp3", "Encrypted": True, "AvailabilityZone": "us-east-1a", "State": "in-use", "Attachments": [{"InstanceId": "i-cpu456"}]},
            ]
        }
        ec2.describe_vpcs.return_value = {"Vpcs": [{"VpcId": "vpc-1", "CidrBlock": "10.82.0.0/16", "State": "available"}]}
        ec2.describe_security_groups.return_value = {"SecurityGroups": [{"GroupId": "sg-1", "GroupName": "eks", "IpPermissions": []}]}
        ec2.describe_spot_price_history.return_value = {
            "SpotPriceHistory": [
                {"AvailabilityZone": "us-east-1b", "SpotPrice": "1.3600", "Timestamp": "2026-12-31T08:00:00Z"},
                {"AvailabilityZone": "us-east-1b", "SpotPrice": "1.6200", "Timestamp": "2026-12-31T09:00:00Z"},
                {"AvailabilityZone": "us-east-1a", "SpotPrice": "1.6800", "Timestamp": "2026-12-31T09:00:00Z"},
            ]
        }
        eks.describe_cluster.return_value = {
            "cluster": {
                "status": "ACTIVE",
                "version": "1.36",
                "resourcesVpcConfig": {"vpcId": "vpc-1", "subnetIds": ["s1", "s2", "s3"], "publicAccessCidrs": ["192.0.2.1/32"]},
            }
        }
        eks.describe_nodegroup.side_effect = lambda clusterName, nodegroupName: {
            "nodegroup": {
                "status": "ACTIVE",
                "capacityType": "SPOT" if nodegroupName == "gpu" else "ON_DEMAND",
                "scalingConfig": {"desiredSize": 1, "minSize": 0, "maxSize": 1},
            }
        }
        ddb.describe_table.return_value = {
            "Table": {
                "TableStatus": "ACTIVE",
                "ItemCount": 5,
                "TableSizeBytes": 12000,
                "BillingModeSummary": {"BillingMode": "PAY_PER_REQUEST"},
            }
        }
        ct.lookup_events.return_value = {
            "Events": [
                {
                    "EventId": "evt-1",
                    "EventTime": "2026-12-31T09:00:00Z",
                    "EventName": "DescribeInstances",
                    "EventSource": "ec2.amazonaws.com",
                    "Username": "sentinel",
                    "ReadOnly": "true",
                    "Resources": [{"ResourceType": "AWS::EC2::Instance", "ResourceName": "i-gpu123"}],
                }
            ]
        }
        s3_ro.list_objects_v2.return_value = {"KeyCount": 2, "Contents": [{"Size": 4096}, {"Size": 4096}]}
        s3_ro.get_public_access_block.return_value = {
            "PublicAccessBlockConfiguration": {
                "BlockPublicAcls": True,
                "IgnorePublicAcls": True,
                "BlockPublicPolicy": True,
                "RestrictPublicBuckets": True,
            }
        }
        s3_ro.get_bucket_encryption.return_value = {
            "ServerSideEncryptionConfiguration": {"Rules": [{"ApplyServerSideEncryptionByDefault": {"SSEAlgorithm": "AES256"}}]}
        }
        ecr.describe_repositories.return_value = {
            "repositories": [{"imageTagMutability": "MUTABLE", "imageScanningConfiguration": {"scanOnPush": False}}]
        }
        ecr.describe_images.return_value = {"imageDetails": [{"imageSizeInBytes": 500_000_000}]}
        cw.get_metric_data.return_value = {
            "MetricDataResults": [
                {"Id": "gpu_net_in", "Values": [104857600.0, 734003200.0, 1258291200.0]},
                {"Id": "gpu_net_out", "Values": [2097152.0]},
                {"Id": "gpu_cpu", "Values": [4.5, 24.8, 12.1]},
                {"Id": "gpu_ebs_r", "Values": [10485760.0]},
                {"Id": "gpu_ebs_w", "Values": [5242880.0]},
                {"Id": "gpu_chk", "Values": [0.0]},
                {"Id": "cpu_cpu", "Values": [3.2, 7.8, 5.1]},
                {"Id": "cpu_net_in", "Values": [524288.0]},
                {"Id": "cpu_net_out", "Values": [524288.0, 1048576.0]},
                {"Id": "cpu_ebs_w", "Values": [1048576.0]},
                {"Id": "cpu_chk", "Values": [0.0]},
                {"Id": "ddb_rcu", "Values": [2.0, 18.0, 4.0]},
                {"Id": "ddb_wcu", "Values": [1.0, 3.0]},
                {"Id": "ddb_lat_put", "Values": [2.1, 2.5]},
                {"Id": "ddb_lat_scan", "Values": [4.2]},
            ]
        }
        session = Mock()
        session.client.side_effect = lambda service, **_: {
            "ec2": ec2,
            "eks": eks,
            "cloudwatch": cw,
            "dynamodb": ddb,
            "cloudtrail": ct,
            "s3": s3_ro,
            "ecr": ecr,
        }[service]
        telemetry = LiveTelemetry(SETTINGS, session=session)
        client = self.serve(telemetry=telemetry)

        live_scenarios = client.get("/api/scenarios?mode=live").json()
        ids = [item["id"] for item in live_scenarios]
        self.assertEqual(ids, ["live-gpu-ingress", "live-gpu-cpu", "live-cpu-node", "live-dynamodb", "live-cost-runrate"])
        self.assertTrue(all(item["source"] == "live" for item in live_scenarios))
        self.assertTrue(all(item["correlating_metrics"] for item in live_scenarios))
        self.assertEqual(client.get("/api/scenarios?mode=invalid").status_code, 400)

        overview = client.get("/api/cloud/overview").json()
        self.assertGreater(overview["summary"]["hourly_usd"], 1.5)
        self.assertGreaterEqual(len(overview["resources"]), 8)
        self.assertEqual(len(overview["spot_by_az"]), 2)

        security = client.get("/api/cloud/security").json()
        self.assertEqual(security["summary"]["total"], 8)
        ebs_ctrl = next(c for c in security["controls"] if c["id"] == "ctrl-ebs-enc")
        self.assertEqual(ebs_ctrl["status"], "warn")
        self.assertEqual(len(security["audit_events"]), 1)

        logs_data = client.get("/api/cloud/logs").json()
        self.assertEqual(len(logs_data["cloudtrail"]), 1)

        report_id = self.start(client, "live-gpu-ingress")
        report = self.finish(client, report_id)
        self.assertEqual(report["status"], "complete", report)
        self.assertEqual(report["source"], "live")
        self.assertAlmostEqual(report["analysis"]["peak"], 1200.0)
        self.assertEqual(report["analysis"]["breaches"], 2)
        self.assertTrue(any(step["label"] == "Live AWS observations" for step in report["steps"]))
        self.assertEqual(report["citations"][0]["id"], "live-gpu")
        archive = json.loads(self.s3.put_object.call_args.kwargs["Body"])
        self.assertEqual(archive["scenario_snapshot"]["id"], "live-gpu-ingress")
        self.assertEqual(archive["source"], "live")

    def test_extended_diagnostic_verified_skipped_and_forged_preserves_baseline(self):
        from sentinel.broker import BrokerSettings, LocalSubprocessBackend, create_broker_app
        from sentinel.diagnostics import reference_program

        # 1. Disabled by default -> records skipped, preserves baseline report
        model_disabled = Nemotron(SETTINGS)
        model_disabled.client.close()
        model_disabled.client = httpx.Client(
            base_url=SETTINGS.model_url + "/",
            transport=httpx.MockTransport(self.inference),
        )
        with TestClient(create_app(SETTINGS, self.storage, model_disabled)) as c_disabled:
            self.until(lambda: c_disabled.get("/health").status_code == 200)
            r_skip = c_disabled.post("/api/investigations", json={"scenario": "batch", "diagnostic": "sustained_breach"})
            self.assertEqual(r_skip.status_code, 202)
            rep_skip = self.finish(c_disabled, r_skip.json()["id"])
            self.assertEqual(rep_skip["status"], "complete")
            self.assertEqual(rep_skip["diagnostic"]["status"], "skipped")
            self.assertEqual(rep_skip["diagnostic"]["reason_code"], "feature_disabled")

        # 2. Enabled with real broker -> verifies sustained_breach and grounds summary
        broker_backend = LocalSubprocessBackend(timeout=3)
        broker_app = create_broker_app(BrokerSettings(token="t", max_concurrent=2, sweep_interval=60), backend=broker_backend)

        class InProcessBroker:
            def __init__(self, tc):
                self._tc = tc

            def execute(self, inv_id, attempt, kind, source, snapshot):
                resp = self._tc.post(
                    "/v1/attempts",
                    headers={"Authorization": "Bearer t"},
                    json={"investigation_id": inv_id, "attempt": attempt, "kind": kind, "source": source, "snapshot": snapshot},
                )
                return resp.json()

            def close(self):
                pass

        forged = {"flag": False}

        def diag_inference(request):
            if request.url.path == "/v1/chat/completions":
                body = json.loads(request.content)
                rf = (body.get("response_format") or {}).get("json_schema") or {}
                if rf.get("name") == "diagnostic_proposal":
                    src = (
                        "def diagnose(s): return {'kind': 'sustained_breach', 'breaches': 999, 'longest_run': 999, 'start_index': 0, 'end_index': 0}"
                        if forged["flag"]
                        else reference_program("sustained_breach")
                    )
                    return httpx.Response(
                        200,
                        json={
                            "choices": [{
                                "message": {
                                    "content": json.dumps({
                                        "kind": "sustained_breach",
                                        "source": src,
                                        "evidence_ids": [e["id"] for e in EVIDENCE["batch"]],
                                    })
                                }
                            }]
                        },
                    )
            return self.inference(request)

        with TestClient(broker_app) as btc:
            model = Nemotron(SETTINGS)
            model.client = httpx.Client(base_url="http://nemotron.test/v1/", transport=httpx.MockTransport(diag_inference))
            diag_settings = Settings(
                region=SETTINGS.region,
                vector_bucket=SETTINGS.vector_bucket,
                vector_index=SETTINGS.vector_index,
                report_bucket=SETTINGS.report_bucket,
                table=SETTINGS.table,
                model_url=SETTINGS.model_url,
                model_name=SETTINGS.model_name,
                diagnostic_enabled=True,
                broker_url="http://broker.test",
                broker_token="t",
            )
            app = create_app(diag_settings, storage=self.storage, model=model, broker=InProcessBroker(btc))
            with TestClient(app) as c2:
                self.until(lambda: c2.get("/health").status_code == 200)
                self.assertTrue(c2.get("/api/status").json()["diagnostics_enabled"])
                rid = c2.post("/api/investigations", json={"scenario": "batch", "diagnostic": "sustained_breach"}).json()["id"]
                rep = self.finish(c2, rid)
                self.assertEqual(rep["status"], "complete")
                self.assertEqual(rep["diagnostic"]["status"], "verified")
                self.assertEqual(rep["diagnostic"]["cleanup_status"], "deleted")
                self.assertGreater(rep["diagnostic"]["verified_result"]["longest_run"], 0)

                # 3. Forged sandbox output -> rejected, baseline preserved!
                forged["flag"] = True
                rid2 = c2.post("/api/investigations", json={"scenario": "batch", "diagnostic": "sustained_breach"}).json()["id"]
                rep2 = self.finish(c2, rid2)
                self.assertEqual(rep2["status"], "complete")
                self.assertEqual(rep2["diagnostic"]["status"], "rejected")
                self.assertEqual(rep2["diagnostic"]["reason_code"], "verification_mismatch")
                self.assertNotIn("verified_result", rep2["diagnostic"])
                self.assertIn("analysis", rep2)

                # 4. Agentic Chat Space (/api/chat) triggers gVisor sandbox on quantitative prompt
                forged["flag"] = False

                def chat_inference(request):
                    if request.url.path == "/v1/chat/completions":
                        body = json.loads(request.content)
                        rf = (body.get("response_format") or {}).get("json_schema") or {}
                        if rf.get("name") == "diagnostic_proposal":
                            return httpx.Response(
                                200,
                                json={
                                    "choices": [{
                                        "message": {
                                            "content": json.dumps({
                                                "kind": "explore_metrics",
                                                "source": (
                                                    "def diagnose(s):\n"
                                                    "    vals = sorted(s['samples'])\n"
                                                    "    return {'kind': 'explore_metrics', 'metrics': {'p50': vals[len(vals)//2], 'max': vals[-1]}, 'summary': 'Computed median and max', 'evidence_ids': [e['id'] for e in s['events']]}\n"
                                                ),
                                                "evidence_ids": [e["id"] for e in EVIDENCE["batch"]],
                                            })
                                        }
                                    }]
                                },
                            )
                        return httpx.Response(
                            200,
                            json={"choices": [{"message": {"content": "Median and peak were computed in the gVisor sandbox."}}]},
                        )
                    return self.inference(request)

                model.client = httpx.Client(base_url="http://nemotron.test/v1/", transport=httpx.MockTransport(chat_inference))
                chat_resp = c2.post(
                    "/api/chat",
                    json={
                        "message": "Compute p50 percentile and max using the gVisor sandbox",
                        "scenario_id": "batch",
                        "mode": "simulation",
                        "allow_sandbox": True,
                    },
                )
                self.assertEqual(chat_resp.status_code, 200, chat_resp.text)
                chat_body = chat_resp.json()
                self.assertIn("gVisor sandbox", chat_body["reply"])
                self.assertEqual(chat_body["sandbox_run"]["status"], "computed")
                self.assertEqual(chat_body["sandbox_run"]["kind"], "explore_metrics")
                self.assertEqual(chat_body["sandbox_run"]["cleanup_status"], "deleted")
                self.assertIn("p50", chat_body["sandbox_run"]["verified_result"]["metrics"])

    def test_settings_from_env_parses_and_clamps_max_jobs(self):
        self.assertEqual(MAX_JOBS, 4)
        self.assertEqual(SETTINGS.max_jobs, 4)
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SENTINEL_MAX_JOBS", None)
            self.assertEqual(Settings.from_env().max_jobs, 4)
            self.assertEqual(parse_max_jobs(), 4)
        for raw, expected in (("1", 1), ("8", 8), ("32", 32), ("0", 1), ("-5", 1), ("99", 32), ("", 4), ("  ", 4)):
            with patch.dict(os.environ, {"SENTINEL_MAX_JOBS": raw}):
                self.assertEqual(Settings.from_env().max_jobs, expected)
        with patch.dict(os.environ, {"SENTINEL_MAX_JOBS": "invalid"}):
            with self.assertLogs("sentinel.server", "WARNING"):
                self.assertEqual(Settings.from_env().max_jobs, 4)

    def test_background_investigation_sends_standard_objective_header(self):
        from sentinel.broker import BrokerSettings, LocalSubprocessBackend, create_broker_app
        from sentinel.diagnostics import reference_program

        seen_headers: list[tuple[str, str | None]] = []

        def tracked_inference(request):
            seen_headers.append((request.url.path, request.headers.get(OBJECTIVE_HEADER)))
            if request.url.path == "/v1/chat/completions":
                body = json.loads(request.content)
                rf = (body.get("response_format") or {}).get("json_schema") or {}
                if rf.get("name") == "diagnostic_proposal":
                    return httpx.Response(
                        200,
                        json={
                            "choices": [{
                                "message": {
                                    "content": json.dumps({
                                        "kind": "sustained_breach",
                                        "source": reference_program("sustained_breach"),
                                        "evidence_ids": [e["id"] for e in EVIDENCE["batch"]],
                                    })
                                }
                            }]
                        },
                    )
            return self.inference(request)

        broker_app = create_broker_app(
            BrokerSettings(token="t", max_concurrent=2, sweep_interval=60),
            backend=LocalSubprocessBackend(timeout=3),
        )

        class InProcessBroker:
            def __init__(self, tc):
                self._tc = tc

            def execute(self, inv_id, attempt, kind, source, snapshot):
                return self._tc.post(
                    "/v1/attempts",
                    headers={"Authorization": "Bearer t"},
                    json={
                        "investigation_id": inv_id,
                        "attempt": attempt,
                        "kind": kind,
                        "source": source,
                        "snapshot": snapshot,
                    },
                ).json()

            def close(self):
                pass

        with TestClient(broker_app) as btc:
            model = Nemotron(SETTINGS)
            model.client.close()
            model.client = httpx.Client(
                base_url=SETTINGS.model_url + "/",
                transport=httpx.MockTransport(tracked_inference),
            )
            diag_settings = replace(SETTINGS, diagnostic_enabled=True, broker_url="http://broker.test", broker_token="t")
            with TestClient(create_app(diag_settings, storage=self.storage, model=model, broker=InProcessBroker(btc))) as client:
                self.until(lambda: client.get("/health").status_code == 200)
                rid = client.post(
                    "/api/investigations",
                    json={"scenario": "batch", "diagnostic": "sustained_breach"},
                ).json()["id"]
                report = self.finish(client, rid)
                self.assertEqual(report["status"], "complete")

        model_checks = [hdr for path, hdr in seen_headers if path == "/v1/models"]
        completions = [hdr for path, hdr in seen_headers if path == "/v1/chat/completions"]
        self.assertTrue(model_checks)
        self.assertTrue(all(hdr is None for hdr in model_checks))
        self.assertEqual(completions, [OBJECTIVE_INVESTIGATION] * 3)

    def test_interactive_chat_sends_high_priority_objective_header(self):
        from sentinel.broker import BrokerSettings, LocalSubprocessBackend, create_broker_app

        seen_headers: list[tuple[str, str | None]] = []

        def chat_inference(request):
            seen_headers.append((request.url.path, request.headers.get(OBJECTIVE_HEADER)))
            if request.url.path == "/v1/models":
                return httpx.Response(200, json={"data": [{"id": SETTINGS.model_name}]})
            body = json.loads(request.content)
            rf = (body.get("response_format") or {}).get("json_schema") or {}
            if rf.get("name") == "diagnostic_proposal":
                return httpx.Response(
                    200,
                    json={
                        "choices": [{
                            "message": {
                                "content": json.dumps({
                                    "kind": "explore_metrics",
                                    "source": (
                                        "def diagnose(s):\n"
                                        "    return {'kind': 'explore_metrics', 'metrics': {'count': len(s['samples'])}, 'summary': 'Counted samples', 'evidence_ids': [e['id'] for e in s['events']]}\n"
                                    ),
                                    "evidence_ids": [e["id"] for e in EVIDENCE["batch"]],
                                })
                            }
                        }]
                    },
                )
            return httpx.Response(200, json={"choices": [{"message": {"content": "High-priority chat response."}}]})

        broker_app = create_broker_app(
            BrokerSettings(token="t", max_concurrent=2, sweep_interval=60),
            backend=LocalSubprocessBackend(timeout=3),
        )

        class InProcessBroker:
            def __init__(self, tc):
                self._tc = tc

            def execute(self, inv_id, attempt, kind, source, snapshot):
                return self._tc.post(
                    "/v1/attempts",
                    headers={"Authorization": "Bearer t"},
                    json={
                        "investigation_id": inv_id,
                        "attempt": attempt,
                        "kind": kind,
                        "source": source,
                        "snapshot": snapshot,
                    },
                ).json()

            def close(self):
                pass

        with TestClient(broker_app) as btc:
            model = Nemotron(SETTINGS)
            model.client.close()
            model.client = httpx.Client(
                base_url=SETTINGS.model_url + "/",
                transport=httpx.MockTransport(chat_inference),
            )
            diag_settings = replace(SETTINGS, diagnostic_enabled=True, broker_url="http://broker.test", broker_token="t")
            with TestClient(create_app(diag_settings, storage=self.storage, model=model, broker=InProcessBroker(btc))) as client:
                self.until(lambda: client.get("/health").status_code == 200)
                resp1 = client.post(
                    "/api/chat",
                    json={"message": "Summarize this incident", "scenario_id": "batch", "allow_sandbox": False},
                )
                self.assertEqual(resp1.status_code, 200, resp1.text)
                resp2 = client.post(
                    "/api/chat",
                    json={"message": "Compute p50 in sandbox", "scenario_id": "batch", "force_sandbox": True},
                )
                self.assertEqual(resp2.status_code, 200, resp2.text)

                # Verify default complete() omits the objective header when objective is None.
                model.complete([{"role": "user", "content": "ping"}], 16)

        model_checks = [hdr for path, hdr in seen_headers if path == "/v1/models"]
        completions = [hdr for path, hdr in seen_headers if path == "/v1/chat/completions"]
        self.assertTrue(model_checks)
        self.assertTrue(all(hdr is None for hdr in model_checks))
        self.assertEqual(completions, [OBJECTIVE_CHAT, OBJECTIVE_CHAT, OBJECTIVE_CHAT, None])


if __name__ == "__main__":
    unittest.main()
