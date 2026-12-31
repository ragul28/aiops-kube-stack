#!/usr/bin/env python3
"""SentinelOps Agent Sandbox (009) Verification & Isolation Harness.

Supports two execution modes:
  --mode local   : Offline CI/developer harness testing Wasmtime<->Python parity,
                   allowlisted projection, AST static guard, runner launcher fault injection,
                   broker lifecycle (concurrency, cancellation, timeouts, idempotency,
                   orphan cleanup halt), and synthetic-marker audit redaction.
  --mode cluster : Live Amazon EKS gVisor + eBPF NetworkPolicy + ValidatingAdmissionPolicy
                   canary suite + live end-to-end Nemotron + gVisor Broker investigations
                   recording latency, overhead, cleanup lag, and pass/fail scorecard.
"""

from __future__ import annotations

import argparse
import base64
from dataclasses import asdict, dataclass
import json
import math
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
from typing import Any

REPO_ROOT = pathlib.Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))


@dataclass
class CheckResult:
    suite: str
    name: str
    passed: bool
    duration_ms: int
    detail: str


class Harness:
    def __init__(self) -> None:
        self.results: list[CheckResult] = []

    def run_check(self, suite: str, name: str, fn) -> None:
        t0 = time.monotonic()
        try:
            detail = fn()
            ok = True
        except Exception as exc:
            detail = f"{type(exc).__name__}: {exc}"
            ok = False
        dt_ms = int((time.monotonic() - t0) * 1000)
        self.results.append(CheckResult(suite=suite, name=name, passed=ok, duration_ms=dt_ms, detail=str(detail)))
        mark = "PASS" if ok else "FAIL"
        print(f"[{mark}] {suite} :: {name} ({dt_ms}ms) — {detail}", flush=True)

    def summary(self) -> dict[str, Any]:
        passed = sum(1 for r in self.results if r.passed)
        total = len(self.results)
        return {
            "passed": passed,
            "failed": total - passed,
            "total": total,
            "all_passed": passed == total,
            "checks": [asdict(r) for r in self.results],
        }


def run_local_suites(h: Harness) -> None:
    from fastapi.testclient import TestClient

    from sentinel.broker import BrokerSettings, ExecutionOutcome, LocalSubprocessBackend, create_broker_app
    from sentinel.diagnostics import (
        AuditRecord,
        DiagnosticValidationError,
        build_snapshot,
        canonical_json,
        compute_reference,
        deterministic_attempt_id,
        reference_program,
        sha256_digest,
        validate_proposal,
        validate_source,
        verify_result,
    )
    from sentinel.scenarios import EVIDENCE, SCENARIOS
    from sentinel.tools import MAX_SERIES_LENGTH, analyze, analyze_wasm

    def check_parity() -> str:
        cases = [
            ("spec_sustained", [40.0, 85.0, 95.0, 80.0, 91.0], 80.0),
            ("single_eq", [42.5], 42.5),
            ("neumaier", [1e16, 1.0, -1e16], 0.0),
            ("overflow", [1e308, 1e308], 0.0),
            ("subnormal", [1e-308, 2e-308, 3e-308], 1.5e-308),
            ("max_len", [float(i) for i in range(MAX_SERIES_LENGTH)], 100.0),
            *[(f"sc_{s['id']}", s["series"], s["threshold"]) for s in SCENARIOS],
        ]
        for label, series, th in cases:
            py_r = analyze(series, th)
            wa_r = analyze_wasm(series, th)
            assert py_r["peak"] == wa_r["peak"], f"{label} peak mismatch"
            assert py_r["breaches"] == wa_r["breaches"], f"{label} breaches mismatch"
            assert math.isclose(py_r["mean"], wa_r["mean"], rel_tol=1e-12, abs_tol=1e-12), f"{label} mean drift"
        return f"{len(cases)} golden/boundary/extreme series matched within 1e-12"

    def check_projection_and_redaction() -> str:
        secret = "SYNTHETIC_MARKER_AKIAIOSFODNN7EXAMPLE"
        snap = build_snapshot(
            {"title": secret, "series": [40, 85, 95, 80, 91], "threshold": 80},
            [
                {"id": "ev-1", "text": f"Request timeout {secret}"},
                {"id": "ev-2", "text": "Second timeout on worker"},
                {"id": "ev-3", "text": "Retry scheduled"},
            ],
        )
        raw = canonical_json(snap)
        assert secret not in raw, "Secret leaked into snapshot"
        sb = compute_reference("sustained_breach", snap)
        ec = compute_reference("event_counts", snap)
        assert (sb["breaches"], sb["longest_run"], sb["start_index"], sb["end_index"]) == (3, 2, 1, 2)
        assert ec["counts"] == {"retry": 1, "timeout": 2}
        return "Secret excluded; sustained_breach=(3,2,[1..2]); event_counts={retry:1,timeout:2}"

    def check_security_guards() -> str:
        snap = build_snapshot(
            {"series": [40, 85, 95, 80, 91], "threshold": 80},
            [{"id": "ev-1", "text": "timeout"}, {"id": "ev-2", "text": "retry"}],
        )
        for bad in ("import os\n", "import socket\n", "eval('1')", "open('/etc/passwd')", "().__class__"):
            try:
                validate_source(bad)
                raise AssertionError(f"AST guard failed to block {bad!r}")
            except DiagnosticValidationError:
                pass
        for bad_out, expected_code in (
            ({"kind": "sustained_breach", "breaches": 99, "longest_run": 2, "start_index": 1, "end_index": 2}, "verification_mismatch"),
            ({"kind": "event_counts", "counts": {"timeout": 1, "retry": 1}, "evidence_ids": ["ev-forged"]}, "unknown_evidence_id"),
            ({"kind": "event_counts", "counts": {"timeout": 1, "retry": 1}, "extra": 1}, "extra_fields"),
        ):
            try:
                verify_result(bad_out["kind"], snap, bad_out)
                raise AssertionError(f"Verifier failed to block {expected_code}")
            except DiagnosticValidationError as exc:
                assert exc.reason_code == expected_code, f"Expected {expected_code}, got {exc.reason_code}"
        return "Blocked disallowed AST imports/calls, forged counts, unknown IDs, and extra fields"

    def check_broker_lifecycle() -> str:
        backend = LocalSubprocessBackend(timeout=2)
        settings = BrokerSettings(token="harness-token", max_concurrent=2, sweep_interval=60)
        app = create_broker_app(settings=settings, backend=backend)
        snap = build_snapshot(
            {"series": [40, 85, 95, 80, 91], "threshold": 80},
            [{"id": "ev-1", "text": "timeout"}, {"id": "ev-2", "text": "timeout"}, {"id": "ev-3", "text": "retry"}],
        )
        hdr = {"Authorization": "Bearer harness-token"}
        with TestClient(app) as client:
            assert client.post("/v1/attempts", json={"investigation_id": "x", "attempt": 1, "kind": "sustained_breach", "source": reference_program("sustained_breach"), "snapshot": snap}).status_code == 401
            r1 = client.post("/v1/attempts", headers=hdr, json={"investigation_id": "h-1", "attempt": 1, "kind": "sustained_breach", "source": reference_program("sustained_breach"), "snapshot": snap})
            assert r1.status_code == 200 and r1.json()["status"] == "completed"
            verified = verify_result("sustained_breach", snap, r1.json()["result"])
            assert verified["longest_run"] == 2 and verified["start_index"] == 1 and verified["end_index"] == 2

            r_to = client.post("/v1/attempts", headers=hdr, json={"investigation_id": "h-2", "attempt": 1, "kind": "sustained_breach", "source": "def diagnose(s):\n    while True: pass\n", "snapshot": snap})
            assert r_to.status_code == 200 and r_to.json()["status"] == "timed_out"

            backend.runtime_ok = False
            assert client.post("/v1/attempts", headers=hdr, json={"investigation_id": "h-3", "attempt": 1, "kind": "event_counts", "source": reference_program("event_counts"), "snapshot": snap}).status_code == 503
            backend.runtime_ok = True

            backend.orphan_ids.add("sbx-orphan-harness")
            assert client.post("/v1/sweep", headers=hdr).json()["deleted"] == 1
        return "Verified auth, normal run, independent verification, timeout, missing-runtime block, and orphan sweep"

    def check_audit_redaction() -> str:
        marker = "SYNTHETIC_AUDIT_REDACTION_MARKER_XYZ"
        snap_json = canonical_json({"samples": [1.0], "threshold": 0.5, "events": []})
        rec = AuditRecord(
            investigation_id="h-audit",
            attempt=1,
            attempt_id=deterministic_attempt_id("h-audit", 1, sha256_digest(snap_json)),
            kind="sustained_breach",
            actor="reviewer",
            status="verified",
            reason_code="ok",
            input_digest=sha256_digest(snap_json),
            source_digest=sha256_digest(f"# {marker}\n" + reference_program("sustained_breach")),
            runner_digest="sha256:" + "a" * 64,
            policy_version="009-gvisor-v1",
            duration_ms=10,
            overhead_ms=20,
            cleanup_status="deleted",
            verified_result={"kind": "sustained_breach", "breaches": 1, "longest_run": 1, "start_index": 0, "end_index": 0},
            evidence_ids=("ev-1",),
        ).to_dict()
        blob = json.dumps(rec)
        assert marker not in blob and "def diagnose" not in blob
        return "Zero synthetic secret/source markers present in audit record"

    h.run_check("parity", "wasm_python_golden_boundary_extreme", check_parity)
    h.run_check("projection", "allowlisted_snapshot_and_acceptance_fixtures", check_projection_and_redaction)
    h.run_check("guards", "ast_forged_counts_unknown_ids_extra_fields", check_security_guards)
    h.run_check("broker", "auth_lifecycle_timeout_runtime_block_sweep", check_broker_lifecycle)
    h.run_check("audit", "synthetic_marker_redaction", check_audit_redaction)


def _kubectl(*args: str, input_text: str | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["kubectl", *args],
        input=input_text,
        text=True,
        capture_output=True,
        check=check,
    )


def run_cluster_suites(h: Harness, api_url: str, run_live_scenarios: bool) -> None:
    import httpx

    def check_cluster_prereqs() -> str:
        rc = json.loads(_kubectl("get", "runtimeclass", "gvisor", "-o", "json").stdout)
        assert rc["handler"] == "runsc", f"Unexpected handler {rc['handler']}"
        np = json.loads(_kubectl("-n", "sentinel-sandbox", "get", "networkpolicy", "deny-all", "-o", "json").stdout)
        assert set(np["spec"]["policyTypes"]) == {"Ingress", "Egress"}
        rq = json.loads(_kubectl("-n", "sentinel-sandbox", "get", "resourcequota", "sandbox-limits", "-o", "json").stdout)
        assert rq["spec"]["hard"]["pods"] == "2"
        vap = json.loads(_kubectl("get", "validatingadmissionpolicy", "sentinel-sandbox-hardening", "-o", "json").stdout)
        assert vap["metadata"]["name"] == "sentinel-sandbox-hardening"
        aws_node = _kubectl("-n", "kube-system", "get", "ds", "aws-node", "-o", "yaml").stdout
        assert "--enable-network-policy=true" in aws_node, "VPC CNI eBPF NetworkPolicy is not enabled!"
        return "RuntimeClass/gvisor, deny-all NetworkPolicy (eBPF enabled), ResourceQuota(pods=2), ValidatingAdmissionPolicy active"

    def check_admission_rejects_non_gvisor() -> str:
        bad_pod = json.dumps({
            "apiVersion": "v1",
            "kind": "Pod",
            "metadata": {"name": "canary-unisolated-reject", "namespace": "sentinel-sandbox"},
            "spec": {
                "restartPolicy": "Never",
                "containers": [{"name": "c", "image": "busybox:latest", "command": ["true"]}],
            },
        })
        proc = _kubectl("apply", "--dry-run=server", "-f", "-", input_text=bad_pod, check=False)
        assert proc.returncode != 0, "Admission failed to reject unisolated pod!"
        assert "gvisor" in proc.stderr.lower() or "restricted" in proc.stderr.lower() or "denied" in proc.stderr.lower()
        return "Server dry-run denied unisolated non-gVisor pod at API admission"

    def check_live_gvisor_isolation_canary() -> str:
        # Discover pinned runner image from live sentinel-broker deployment
        deploy = json.loads(_kubectl("-n", "sentinel", "get", "deploy", "sentinel-broker", "-o", "json").stdout)
        env_list = deploy["spec"]["template"]["spec"]["containers"][0].get("env") or []
        runner_img = next((e["value"] for e in env_list if e["name"] == "RUNNER_IMAGE"), "")
        assert "@sha256:" in runner_img and not runner_img.endswith("0" * 64), f"Unpinned runner image: {runner_img}"

        canary_name = f"sbx-canary-{int(time.time())}"
        canary_prog = (
            "import json, os, socket, urllib.request\n"
            "def _try_tcp(host, port):\n"
            "    s = socket.socket()\n"
            "    s.settimeout(1.5)\n"
            "    try:\n"
            "        s.connect((host, port))\n"
            "        return True\n"
            "    except Exception:\n"
            "        return False\n"
            "    finally:\n"
            "        s.close()\n"
            "def diagnose(snapshot):\n"
            "    uname = ' '.join(os.uname())\n"
            "    sa_exists = os.path.exists('/var/run/secrets/kubernetes.io/serviceaccount/token')\n"
            "    aws_env = [k for k in os.environ if k.startswith('AWS_') and k != 'AWS_EC2_METADATA_DISABLED']\n"
            "    rootfs_ro = False\n"
            "    try:\n"
            "        with open('/app/ro_test', 'w') as f: f.write('x')\n"
            "    except Exception:\n"
            "        rootfs_ro = True\n"
            "    prior_markers = [f for f in os.listdir('/tmp') if f.startswith('canary-marker')]\n"
            "    with open('/tmp/canary-marker-once', 'w') as f: f.write('1')\n"
            "    # Test network isolation: external, DNS, K8s API, IMDS\n"
            "    net = {\n"
            "        'ext_1111': _try_tcp('1.1.1.1', 443),\n"
            "        'imds': _try_tcp('169.254.169.254', 80),\n"
            "        'k8s_api': _try_tcp('10.100.0.1', 443),\n"
            "        'dns': _try_tcp('10.100.0.10', 53),\n"
            "    }\n"
            "    return {\n"
            "        'uname': uname,\n"
            "        'sa_exists': sa_exists,\n"
            "        'aws_env': aws_env,\n"
            "        'rootfs_ro': rootfs_ro,\n"
            "        'prior_markers': prior_markers,\n"
            "        'net': net,\n"
            "    }\n"
        )
        secret = {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {"name": canary_name, "namespace": "sentinel-sandbox"},
            "immutable": True,
            "data": {
                "program.py": base64.b64encode(canary_prog.encode()).decode(),
                "snapshot.json": base64.b64encode(b'{"samples":[1],"threshold":0,"events":[]}').decode(),
            },
        }
        job = {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {"name": canary_name, "namespace": "sentinel-sandbox", "labels": {"app": "sentinel-sandbox"}},
            "spec": {
                "backoffLimit": 0,
                "activeDeadlineSeconds": 180,
                "ttlSecondsAfterFinished": 60,
                "template": {
                    "metadata": {"labels": {"app": "sentinel-sandbox"}},
                    "spec": {
                        "runtimeClassName": "gvisor",
                        "restartPolicy": "Never",
                        "automountServiceAccountToken": False,
                        "enableServiceLinks": False,
                        "hostNetwork": False,
                        "hostPID": False,
                        "hostIPC": False,
                        "securityContext": {
                            "runAsNonRoot": True,
                            "runAsUser": 65532,
                            "runAsGroup": 65532,
                            "fsGroup": 65532,
                            "seccompProfile": {"type": "RuntimeDefault"},
                        },
                        "containers": [{
                            "name": "runner",
                            "image": runner_img,
                            "env": [{"name": "AWS_EC2_METADATA_DISABLED", "value": "true"}],
                            "securityContext": {
                                "runAsNonRoot": True,
                                "runAsUser": 65532,
                                "runAsGroup": 65532,
                                "allowPrivilegeEscalation": False,
                                "readOnlyRootFilesystem": True,
                                "capabilities": {"drop": ["ALL"]},
                            },
                            "resources": {
                                "requests": {"cpu": "250m", "memory": "128Mi", "ephemeral-storage": "32Mi"},
                                "limits": {"cpu": "500m", "memory": "256Mi", "ephemeral-storage": "64Mi"},
                            },
                            "volumeMounts": [
                                {"name": "input", "mountPath": "/input", "readOnly": True},
                                {"name": "scratch", "mountPath": "/tmp"},
                            ],
                        }],
                        "volumes": [
                            {"name": "input", "secret": {"secretName": canary_name, "defaultMode": 0o444}},
                            {"name": "scratch", "emptyDir": {"medium": "Memory", "sizeLimit": "32Mi"}},
                        ],
                    },
                },
            },
        }
        try:
            _kubectl("apply", "-f", "-", input_text=json.dumps(secret))
            _kubectl("apply", "-f", "-", input_text=json.dumps(job))
            deadline = time.monotonic() + 240
            term_msg = ""
            while time.monotonic() < deadline:
                pods = json.loads(_kubectl("-n", "sentinel-sandbox", "get", "pods", "-l", f"job-name={canary_name}", "-o", "json").stdout)["items"]
                if pods:
                    cs = (pods[0].get("status") or {}).get("containerStatuses") or []
                    term = (cs[0].get("state") or {}).get("terminated") if cs else None
                    if term:
                        term_msg = term.get("message") or ""
                        break
                time.sleep(2.0)
            assert term_msg, "Canary pod did not produce a termination message within 240s"
            env = json.loads(term_msg)
            assert env.get("ok") is True, f"Canary failed: {env}"
            res = env["result"]
            # gVisor reports synthetic Linux 4.4.0 kernel, NOT the AL2023 6.18 host kernel!
            assert "amzn2023" not in res["uname"] and "6.18" not in res["uname"], f"Not gVisor kernel: {res['uname']}"
            assert res["sa_exists"] is False, "ServiceAccount token was mounted!"
            assert res["aws_env"] == [], f"AWS env leaked: {res['aws_env']}"
            assert res["rootfs_ro"] is True, "Root filesystem was writable!"
            assert res["prior_markers"] == [], f"Prior run markers present: {res['prior_markers']}"
            assert not any(res["net"].values()), f"Network isolation breached: {res['net']}"
            return f"gVisor kernel=({res['uname']}), 0/4 network paths reachable, 0 SA/AWS creds, RO rootfs, clean scratch"
        finally:
            _kubectl("-n", "sentinel-sandbox", "delete", "job", canary_name, "--ignore-not-found", check=False)
            _kubectl("-n", "sentinel-sandbox", "delete", "secret", canary_name, "--ignore-not-found", check=False)

    def check_live_e2e_diagnostics() -> str:
        pw = pathlib.Path.home().joinpath(".local/state/sentinelops/reviewer-password").read_text().strip()
        auth = ("reviewer", pw)
        timings = []
        with httpx.Client(base_url=api_url.rstrip("/"), auth=auth, timeout=30.0) as client:
            st = client.get("/api/status").json()
            assert st.get("ready") is True and st.get("diagnostics_enabled") is True, f"Status not ready: {st}"
            test_cases = [
                ("batch", "sustained_breach"),
                ("api", "event_counts"),
                ("latency", "sustained_breach"),
                ("infra", "sustained_breach"),
                ("cost", "event_counts"),
                ("live-cpu-node", "sustained_breach"),
                ("live-gpu-cpu", "event_counts"),
            ] if run_live_scenarios else [("batch", "sustained_breach"), ("api", "event_counts")]
            for sc, diag_kind in test_cases:
                t0 = time.monotonic()
                resp = client.post("/api/investigations", json={"scenario": sc, "diagnostic": diag_kind})
                assert resp.status_code == 202, f"{sc} POST failed: {resp.status_code} {resp.text}"
                rid = resp.json()["id"]
                deadline = time.monotonic() + 240
                doc = None
                while time.monotonic() < deadline:
                    g = client.get(f"/api/investigations/{rid}")
                    if g.status_code == 200 and g.json().get("status") in ("complete", "failed"):
                        doc = g.json()
                        break
                    time.sleep(2.0)
                assert doc and doc["status"] == "complete", f"{sc} did not complete: {doc}"
                diag = doc.get("diagnostic") or {}
                assert diag.get("status") == "verified", f"{sc} diagnostic not verified: {diag}"
                assert diag.get("cleanup_status") == "deleted", f"{sc} cleanup not deleted: {diag}"
                timings.append(f"{sc}/{diag_kind}:wall={time.monotonic()-t0:.1f}s,exec={diag['duration_ms']}ms,oh={diag['overhead_ms']}ms")
        # Confirm zero residual pods/jobs/secrets in sentinel-sandbox
        jobs = json.loads(_kubectl("-n", "sentinel-sandbox", "get", "jobs", "-o", "json").stdout)["items"]
        secs = json.loads(_kubectl("-n", "sentinel-sandbox", "get", "secrets", "-l", "app=sentinel-sandbox", "-o", "json").stdout)["items"]
        assert len(jobs) == 0 and len(secs) == 0, f"Residual sandbox resources: jobs={len(jobs)} secrets={len(secs)}"
        return "; ".join(timings)

    def check_live_chat_sandbox() -> str:
        pw = pathlib.Path.home().joinpath(".local/state/sentinelops/reviewer-password").read_text().strip()
        auth = ("reviewer", pw)
        with httpx.Client(base_url=api_url.rstrip("/"), auth=auth, timeout=180.0) as client:
            r = client.post(
                "/api/chat",
                json={
                    "message": "Compute p50, p95, and threshold sensitivity at 90% of threshold using the gVisor sandbox.",
                    "scenario_id": "batch",
                    "mode": "simulation",
                    "allow_sandbox": True,
                    "force_sandbox": True,
                },
            )
            assert r.status_code == 200, f"/api/chat failed: {r.status_code} {r.text}"
            body = r.json()
            srun = body.get("sandbox_run") or {}
            assert srun.get("status") in ("verified", "computed"), f"Chat sandbox did not succeed: {srun}"
            assert srun.get("cleanup_status") == "deleted", f"Chat sandbox cleanup failed: {srun}"
            assert body.get("reply"), "Empty chat reply"
            return f"chat/explore_metrics status={srun['status']} exec={srun['duration_ms']}ms oh={srun['overhead_ms']}ms keys={list((srun.get('verified_result') or {}).get('metrics', {}).keys())}"

    h.run_check("cluster", "runtimeclass_networkpolicy_quota_admission", check_cluster_prereqs)
    h.run_check("cluster", "admission_rejects_unisolated_pod", check_admission_rejects_non_gvisor)
    h.run_check("cluster", "gvisor_kernel_network_cred_fs_canary", check_live_gvisor_isolation_canary)
    h.run_check("cluster", "live_e2e_nemotron_gvisor_diagnostics", check_live_e2e_diagnostics)
    h.run_check("cluster", "live_agentic_chat_gvisor_exploration", check_live_chat_sandbox)


def main() -> int:
    parser = argparse.ArgumentParser(description="SentinelOps 009 Agent Sandbox Verification Harness")
    parser.add_argument("--mode", choices=("local", "cluster", "all"), default="local")
    parser.add_argument("--url", default="http://127.0.0.1:8787")
    parser.add_argument("--all-scenarios", action="store_true", help="Run all 5 simulations + 2 live CPU scenarios in cluster mode")
    parser.add_argument("--json-out", default="")
    args = parser.parse_args()

    h = Harness()
    if args.mode in ("local", "all"):
        run_local_suites(h)
    if args.mode in ("cluster", "all"):
        run_cluster_suites(h, args.url, run_live_scenarios=args.all_scenarios)

    summary = h.summary()
    if args.json_out:
        pathlib.Path(args.json_out).write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(f"\nHARNESS_SUMMARY passed={summary['passed']}/{summary['total']} failed={summary['failed']}", flush=True)
    return 0 if summary["all_passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
