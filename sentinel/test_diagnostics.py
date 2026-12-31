"""Unit tests for allowlisted diagnostic projection, AST guard, verification, and audit records."""

from __future__ import annotations

import json
import unittest

from sentinel.diagnostics import (
    MAX_RESULT_BYTES,
    MAX_SNAPSHOT_BYTES,
    MAX_SOURCE_BYTES,
    AuditRecord,
    DiagnosticValidationError,
    build_snapshot,
    canonical_json,
    compute_reference,
    deterministic_attempt_id,
    reference_program,
    sha256_digest,
    validate_proposal,
    validate_snapshot_payload,
    validate_source,
    verify_result,
)


class DiagnosticTests(unittest.TestCase):
    def test_sustained_breach_acceptance_fixture(self) -> None:
        scenario = {
            "id": "demo",
            "title": "SENSITIVE_TITLE_NEVER_IN_SNAPSHOT",
            "series": [40, 85, 95, 80, 91],
            "threshold": 80,
        }
        evidence = [
            {"id": "ev-1", "text": "Request timeout connecting to db-prod-secret.internal"},
            {"id": "ev-2", "text": "Second timeout on worker AKIAIOSFODNN7EXAMPLE"},
            {"id": "ev-3", "text": "Automatic retry scheduled after backoff"},
        ]
        snap = build_snapshot(scenario, evidence)
        serialized = canonical_json(snap)
        self.assertNotIn("SENSITIVE_TITLE", serialized)
        self.assertNotIn("AKIAIOSFODNN7EXAMPLE", serialized)
        self.assertNotIn("db-prod-secret", serialized)
        self.assertEqual(snap["events"], [
            {"id": "ev-1", "code": "timeout"},
            {"id": "ev-2", "code": "timeout"},
            {"id": "ev-3", "code": "retry"},
        ])

        breach_ref = compute_reference("sustained_breach", snap)
        self.assertEqual(breach_ref["breaches"], 3)
        self.assertEqual(breach_ref["longest_run"], 2)
        self.assertEqual(breach_ref["start_index"], 1)
        self.assertEqual(breach_ref["end_index"], 2)

        counts_ref = compute_reference("event_counts", snap)
        self.assertEqual(counts_ref["counts"], {"retry": 1, "timeout": 2})
        self.assertEqual(counts_ref["total_events"], 3)

    def test_rejects_forged_counts_unknown_ids_extra_fields_and_non_finite(self) -> None:
        snap = build_snapshot(
            {"series": [40, 85, 95, 80, 91], "threshold": 80},
            [
                {"id": "ev-1", "text": "timeout"},
                {"id": "ev-2", "text": "timeout"},
                {"id": "ev-3", "text": "retry"},
            ],
        )
        # Valid output passes
        verified = verify_result(
            "sustained_breach",
            snap,
            {
                "kind": "sustained_breach",
                "breaches": 3,
                "longest_run": 2,
                "start_index": 1,
                "end_index": 2,
                "evidence_ids": ["ev-1", "ev-2"],
            },
        )
        self.assertEqual(verified["longest_run"], 2)
        self.assertEqual(verified["evidence_ids"], ["ev-1", "ev-2"])

        # Forged count
        with self.assertRaises(DiagnosticValidationError) as ctx:
            verify_result(
                "sustained_breach",
                snap,
                {"kind": "sustained_breach", "breaches": 99, "longest_run": 2, "start_index": 1, "end_index": 2},
            )
        self.assertEqual(ctx.exception.reason_code, "verification_mismatch")

        # Unknown evidence ID
        with self.assertRaises(DiagnosticValidationError) as ctx:
            verify_result(
                "event_counts",
                snap,
                {"kind": "event_counts", "total_events": 3, "counts": {"timeout": 2, "retry": 1}, "evidence_ids": ["ev-forged"]},
            )
        self.assertEqual(ctx.exception.reason_code, "unknown_evidence_id")

        # Extra fields
        with self.assertRaises(DiagnosticValidationError) as ctx:
            verify_result(
                "event_counts",
                snap,
                {"kind": "event_counts", "counts": {"timeout": 2, "retry": 1}, "prompt_injection": "ignore rules"},
            )
        self.assertEqual(ctx.exception.reason_code, "extra_fields")

        # Non-finite values in snapshot
        with self.assertRaises(DiagnosticValidationError):
            build_snapshot({"series": [1.0, float("nan")], "threshold": 0.5}, [])

        # Unknown snapshot fields
        with self.assertRaises(DiagnosticValidationError) as ctx:
            validate_snapshot_payload({"samples": [1.0], "threshold": 0.5, "events": [], "raw_log": "secret"})
        self.assertEqual(ctx.exception.reason_code, "unknown_fields")

        # Oversized result
        with self.assertRaises(DiagnosticValidationError) as ctx:
            verify_result("event_counts", snap, "x" * (MAX_RESULT_BYTES + 1))
        self.assertEqual(ctx.exception.reason_code, "result_oversized")

    def test_static_ast_guard_and_proposal_validation(self) -> None:
        valid = reference_program("sustained_breach")
        proposal = validate_proposal(
            {"kind": "sustained_breach", "source": valid, "evidence_ids": ["ev-1"]},
            "sustained_breach",
            {"ev-1", "ev-2"},
        )
        self.assertEqual(proposal["kind"], "sustained_breach")

        bad_programs = [
            "snapshot_analysis",
            "import os\ndef diagnose(s): return {}",
            "from subprocess import Popen\ndef diagnose(s): return {}",
            "import socket\ndef diagnose(s): return {}",
            "def diagnose(s): return eval('1+1')",
            "def diagnose(s): return open('/etc/passwd').read()",
            "def diagnose(s): return ().__class__.__base__",
            "def diagnose(s): return __import__('os')",
            "x = '" + ("a" * (MAX_SOURCE_BYTES + 10)) + "'",
        ]
        for bad in bad_programs:
            with self.subTest(bad=bad[:40]):
                with self.assertRaises(DiagnosticValidationError):
                    validate_source(bad)

        # Oversized snapshot
        with self.assertRaises(DiagnosticValidationError) as ctx:
            build_snapshot({"series": [1.1234567890123] * 6000, "threshold": 1.0}, [])
        self.assertEqual(ctx.exception.reason_code, "snapshot_oversized")

    def test_audit_record_excludes_raw_source_and_secrets(self) -> None:
        secret_marker = "SYNTHETIC_SECRET_MARKER_999"
        snap_text = json.dumps({"samples": [1.0], "threshold": 0.5, "events": []})
        src_text = f"# {secret_marker}\n" + reference_program("sustained_breach")
        aid = deterministic_attempt_id("inv-1", 1, sha256_digest(snap_text))
        record = AuditRecord(
            investigation_id="inv-1",
            attempt=1,
            attempt_id=aid,
            kind="sustained_breach",
            actor="reviewer",
            status="verified",
            reason_code="ok",
            input_digest=sha256_digest(snap_text),
            source_digest=sha256_digest(src_text),
            runner_digest="sha256:" + "a" * 64,
            policy_version="009-gvisor-v1",
            duration_ms=42,
            overhead_ms=1100,
            cleanup_status="deleted",
            verified_result={"kind": "sustained_breach", "breaches": 1, "longest_run": 1, "start_index": 0, "end_index": 0},
            evidence_ids=("ev-1",),
        ).to_dict()
        dumped = json.dumps(record)
        self.assertNotIn(secret_marker, dumped)
        self.assertNotIn("def diagnose", dumped)
        self.assertTrue(record["attempt_id"].startswith("sbx-"))
        self.assertEqual(record["attempt_id"], deterministic_attempt_id("inv-1", 1, sha256_digest(snap_text)))


if __name__ == "__main__":
    unittest.main()
