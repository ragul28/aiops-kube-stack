"""Unit tests for the SentinelOps Sandbox Broker lifecycle, auth, concurrency, cancellation, and cleanup."""

from __future__ import annotations

import threading
import time
import unittest

from fastapi.testclient import TestClient

from sentinel.broker import BrokerSettings, ExecutionOutcome, LocalSubprocessBackend, create_broker_app
from sentinel.diagnostics import build_snapshot, reference_program


class BrokerTests(unittest.TestCase):
    def _client(self, backend=None, max_concurrent: int = 2) -> TestClient:
        settings = BrokerSettings(token="test-broker-secret", max_concurrent=max_concurrent, sweep_interval=60)
        app = create_broker_app(settings=settings, backend=backend or LocalSubprocessBackend(timeout=2))
        return TestClient(app)

    def _payload(self, kind: str = "sustained_breach", inv_id: str = "inv-1", attempt: int = 1, source: str | None = None):
        snap = build_snapshot(
            {"series": [40, 85, 95, 80, 91], "threshold": 80},
            [
                {"id": "ev-1", "text": "timeout A"},
                {"id": "ev-2", "text": "timeout B"},
                {"id": "ev-3", "text": "retry C"},
            ],
        )
        return {
            "investigation_id": inv_id,
            "attempt": attempt,
            "kind": kind,
            "source": source if source is not None else reference_program(kind),
            "snapshot": snap,
        }

    def test_requires_bearer_auth_and_blocks_missing_runtime(self) -> None:
        backend = LocalSubprocessBackend(runtime_ok=False)
        with self._client(backend) as client:
            self.assertEqual(client.get("/health").status_code, 503)
            self.assertEqual(client.post("/v1/attempts", json=self._payload()).status_code, 401)
            r = client.post("/v1/attempts", headers={"Authorization": "Bearer test-broker-secret"}, json=self._payload())
            self.assertEqual(r.status_code, 503)

    def test_normal_completion_and_idempotent_duplicate_delivery(self) -> None:
        with self._client() as client:
            headers = {"Authorization": "Bearer test-broker-secret"}
            self.assertEqual(client.get("/health").status_code, 200)
            r1 = client.post("/v1/attempts", headers=headers, json=self._payload("sustained_breach"))
            self.assertEqual(r1.status_code, 200)
            body = r1.json()
            self.assertEqual(body["status"], "completed")
            self.assertEqual(body["cleanup_status"], "deleted")
            self.assertEqual(body["result"]["longest_run"], 2)
            self.assertEqual(body["result"]["start_index"], 1)
            self.assertEqual(body["result"]["end_index"], 2)

            # Duplicate delivery returns identical deterministic attempt_id
            r2 = client.post("/v1/attempts", headers=headers, json=self._payload("sustained_breach"))
            self.assertEqual(r2.status_code, 200)
            self.assertEqual(r2.json()["attempt_id"], body["attempt_id"])

    def test_event_counts_timeout_and_invalid_proposal_rejected(self) -> None:
        with self._client() as client:
            headers = {"Authorization": "Bearer test-broker-secret"}
            r_cnt = client.post("/v1/attempts", headers=headers, json=self._payload("event_counts", inv_id="inv-2"))
            self.assertEqual(r_cnt.status_code, 200)
            self.assertEqual(r_cnt.json()["result"]["counts"], {"retry": 1, "timeout": 2})

            # Timeout
            r_to = client.post(
                "/v1/attempts",
                headers=headers,
                json=self._payload("sustained_breach", inv_id="inv-3", source="def diagnose(s):\n    while True: pass\n"),
            )
            self.assertEqual(r_to.status_code, 200)
            self.assertEqual(r_to.json()["status"], "timed_out")
            self.assertEqual(r_to.json()["reason_code"], "execution_timeout")

            # Disallowed import rejected before scheduling
            r_bad = client.post(
                "/v1/attempts",
                headers=headers,
                json=self._payload("sustained_breach", inv_id="inv-4", source="import os\ndef diagnose(s): return {}\n"),
            )
            self.assertEqual(r_bad.status_code, 400)

    def test_concurrency_limit_and_orphan_cleanup_halt(self) -> None:
        gate = threading.Event()
        entered = threading.Event()

        class BlockingBackend(LocalSubprocessBackend):
            def execute(self, attempt_id, investigation_id, attempt, source, snapshot_json, cancel_event):
                entered.set()
                gate.wait(timeout=3.0)
                return ExecutionOutcome(attempt_id, "completed", "ok", {"kind": "event_counts", "counts": {}}, 5, 5, self.runner_digest, "deleted")

        backend = BlockingBackend()
        with self._client(backend, max_concurrent=1) as client:
            headers = {"Authorization": "Bearer test-broker-secret"}
            results = []

            def worker():
                results.append(client.post("/v1/attempts", headers=headers, json=self._payload("event_counts", inv_id="inv-c1")))

            t = threading.Thread(target=worker)
            t.start()
            self.assertTrue(entered.wait(timeout=2.0))
            r_full = client.post("/v1/attempts", headers=headers, json=self._payload("event_counts", inv_id="inv-c2"))
            self.assertEqual(r_full.status_code, 429)
            gate.set()
            t.join(timeout=3.0)
            self.assertEqual(results[0].status_code, 200)

            # Orphan sweep succeeds
            backend.orphan_ids.add("sbx-orphan-1")
            r_sw = client.post("/v1/sweep", headers=headers)
            self.assertEqual(r_sw.status_code, 200)
            self.assertEqual(r_sw.json()["deleted"], 1)

            # Cleanup failure alerts and halts dispatch
            backend.cleanup_should_fail = True
            backend.orphan_ids.add("sbx-stuck-1")
            r_fail = client.post("/v1/sweep", headers=headers)
            self.assertEqual(r_fail.status_code, 503)
            self.assertEqual(client.get("/health").status_code, 503)
            r_blocked = client.post("/v1/attempts", headers=headers, json=self._payload("event_counts", inv_id="inv-c3"))
            self.assertEqual(r_blocked.status_code, 503)


if __name__ == "__main__":
    unittest.main()
