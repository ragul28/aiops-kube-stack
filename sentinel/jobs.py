"""Durable investigation storage and lease fencing."""

from dataclasses import dataclass
import json
from time import time_ns
from uuid import uuid4

from botocore.exceptions import BotoCoreError, ClientError

HISTORY_INDEX = "investigation-history"
QUEUE_INDEX = "investigation-queue"
HISTORY_LIMIT = 50
LEASE_MS = 60_000
HEARTBEAT_SECONDS = 15
POLL_SECONDS = 0.5


def json_text(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def now_ms():
    return time_ns() // 1_000_000


class LeaseLost(Exception):
    """The investigation is no longer owned by this attempt."""


class JobWriteError(Exception):
    """A storage failure left the job available for lease-based recovery."""


@dataclass(frozen=True)
class Lease:
    report_id: str
    token: str
    attempt: int

    @property
    def archive_key(self):
        if self.attempt == 1:
            return f"reports/{self.report_id}.json"
        return f"reports/{self.report_id}/{self.token}.json"


@dataclass(frozen=True)
class Job:
    lease: Lease
    report: dict
    scenario: dict
    evidence: list
    diagnostic: str | None = None


class InvestigationStore:
    def enqueue(self, report, scenario, evidence, diagnostic=None):
        job_payload = {"scenario": scenario, "evidence": evidence}
        if diagnostic is not None:
            job_payload["diagnostic"] = diagnostic
        self.dynamo.put_item(
            TableName=self.settings.table,
            ConditionExpression="attribute_not_exists(id)",
            Item={
                "id": {"S": report["id"]},
                "created": {"S": report["created"]},
                "status": {"S": report["status"]},
                "report": {"S": json_text(report)},
                "history_partition": {"S": "reports"},
                "history_order": {"S": f'{report["created"]}#{report["id"]}'},
                "queue_partition": {"S": "jobs"},
                "available_at": {"N": str(now_ms())},
                "job_input": {"S": json_text(job_payload)},
            },
        )

    def get(self, report_id):
        response = self.dynamo.get_item(
            TableName=self.settings.table, Key={"id": {"S": report_id}}, ConsistentRead=True
        )
        item = response.get("Item")
        return json.loads(item["report"]["S"]) if item else None

    def history(self, limit=HISTORY_LIMIT):
        reports = []
        query = {
            "TableName": self.settings.table,
            "IndexName": HISTORY_INDEX,
            "KeyConditionExpression": "history_partition = :partition",
            "ExpressionAttributeValues": {":partition": {"S": "reports"}},
            "ProjectionExpression": "#document",
            "ExpressionAttributeNames": {"#document": "report"},
            "ScanIndexForward": False,
        }
        while len(reports) < limit:
            page = self.dynamo.query(**query, Limit=limit - len(reports))
            reports.extend(json.loads(item["report"]["S"]) for item in page["Items"])
            if "LastEvaluatedKey" not in page:
                break
            query["ExclusiveStartKey"] = page["LastEvaluatedKey"]
        return reports

    def due(self, capacity):
        candidates = self.dynamo.query(
            TableName=self.settings.table,
            IndexName=QUEUE_INDEX,
            KeyConditionExpression="queue_partition = :partition AND available_at <= :now",
            ExpressionAttributeValues={":partition": {"S": "jobs"}, ":now": {"N": str(now_ms())}},
            ProjectionExpression="id",
            Limit=capacity * 4,
        )
        return [item["id"]["S"] for item in candidates["Items"]]

    def claim(self, report_id):
        now = now_ms()
        token = str(uuid4())
        try:
            response = self.dynamo.update_item(
                TableName=self.settings.table,
                Key={"id": {"S": report_id}},
                ConditionExpression="queue_partition = :partition AND available_at <= :now",
                UpdateExpression="SET lease_token = :token, available_at = :expires ADD job_attempt :one",
                ExpressionAttributeValues={
                    ":partition": {"S": "jobs"},
                    ":now": {"N": str(now)},
                    ":token": {"S": token},
                    ":expires": {"N": str(now + LEASE_MS)},
                    ":one": {"N": "1"},
                },
                ReturnValues="ALL_NEW",
            )
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return None
            raise
        attributes = response["Attributes"]
        lease = Lease(report_id, token, int(attributes["job_attempt"]["N"]))
        previous = json.loads(attributes["report"]["S"])
        report = {
            field: previous[field] for field in ("id", "scenario", "source", "created", "status", "model")
        }
        report["steps"] = previous["steps"][:1]
        job_input = json.loads(attributes["job_input"]["S"])
        return Job(
            lease,
            report,
            scenario=job_input["scenario"],
            evidence=job_input["evidence"],
            diagnostic=job_input.get("diagnostic"),
        )

    def renew(self, lease):
        self._leased_update(
            lease, "SET available_at = :expires", {":expires": {"N": str(now_ms() + LEASE_MS)}}
        )

    def save(self, report, lease):
        values = {":report": {"S": json_text(report)}, ":status": {"S": report["status"]}}
        update = "SET #document = :report, #status = :status"
        if report["status"] != "running":
            update += " REMOVE queue_partition, available_at, lease_token, job_input"
        self._leased_update(lease, update, values, {"#document": "report", "#status": "status"})

    def _leased_update(self, lease, update, values, names=None):
        values.update({":token": {"S": lease.token}, ":now": {"N": str(now_ms())}})
        query = dict(
            TableName=self.settings.table,
            Key={"id": {"S": lease.report_id}},
            ConditionExpression="lease_token = :token AND available_at > :now",
            UpdateExpression=update,
            ExpressionAttributeValues=values,
        )
        if names:
            query["ExpressionAttributeNames"] = names
        try:
            self.dynamo.update_item(**query)
        except ClientError as error:
            if error.response["Error"]["Code"] == "ConditionalCheckFailedException":
                raise LeaseLost from error
            raise JobWriteError from error
        except BotoCoreError as error:
            raise JobWriteError from error
