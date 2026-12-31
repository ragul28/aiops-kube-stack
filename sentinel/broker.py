"""Dedicated SentinelOps Sandbox Broker — separates API orchestration from gVisor execution."""

from __future__ import annotations

import asyncio
import base64
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hmac
import json
import logging
import os
from pathlib import Path
import tempfile
import threading
import time
from typing import Any, Protocol

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
import httpx
from pydantic import BaseModel, ConfigDict

from sentinel.diagnostics import (
    END_TO_END_TIMEOUT_SECONDS,
    EXECUTION_TIMEOUT_SECONDS,
    MAX_CONCURRENT_SANDBOXES,
    MAX_RESULT_BYTES,
    POLICY_VERSION,
    DiagnosticValidationError,
    canonical_json,
    deterministic_attempt_id,
    sha256_digest,
    validate_kind,
    validate_snapshot_payload,
    validate_source,
)

LOGGER = logging.getLogger(__name__)
SANDBOX_NAMESPACE = "sentinel-sandbox"
GVISOR_RUNTIME_CLASS = "gvisor"
ORPHAN_MAX_AGE_SECONDS = 120


@dataclass(frozen=True)
class BrokerSettings:
    token: str
    namespace: str = SANDBOX_NAMESPACE
    runtime_class: str = GVISOR_RUNTIME_CLASS
    runner_image: str = ""
    max_concurrent: int = MAX_CONCURRENT_SANDBOXES
    execution_timeout: int = EXECUTION_TIMEOUT_SECONDS
    end_to_end_timeout: int = END_TO_END_TIMEOUT_SECONDS
    sweep_interval: int = 30

    @classmethod
    def from_env(cls) -> BrokerSettings:
        return cls(
            token=os.getenv("BROKER_TOKEN", "").strip(),
            namespace=os.getenv("SANDBOX_NAMESPACE", SANDBOX_NAMESPACE),
            runtime_class=os.getenv("SANDBOX_RUNTIME_CLASS", GVISOR_RUNTIME_CLASS),
            runner_image=os.getenv("RUNNER_IMAGE", "").strip(),
            max_concurrent=int(os.getenv("MAX_CONCURRENT_SANDBOXES", str(MAX_CONCURRENT_SANDBOXES))),
            execution_timeout=int(os.getenv("SANDBOX_EXECUTION_TIMEOUT", str(EXECUTION_TIMEOUT_SECONDS))),
            end_to_end_timeout=int(os.getenv("SANDBOX_END_TO_END_TIMEOUT", str(END_TO_END_TIMEOUT_SECONDS))),
            sweep_interval=int(os.getenv("SANDBOX_SWEEP_INTERVAL", "30")),
        )


@dataclass(frozen=True)
class ExecutionOutcome:
    attempt_id: str
    status: str  # completed | timed_out | failed | cancelled | rejected
    reason_code: str
    result: dict[str, Any] | None
    duration_ms: int
    overhead_ms: int
    runner_digest: str
    cleanup_status: str


class SandboxBackend(Protocol):
    def runtime_ready(self) -> tuple[bool, str]: ...
    def execute(
        self,
        attempt_id: str,
        investigation_id: str,
        attempt: int,
        source: str,
        snapshot_json: str,
        cancel_event: threading.Event,
    ) -> ExecutionOutcome: ...
    def cancel(self, attempt_id: str) -> str: ...
    def sweep_orphans(self, active_ids: set[str]) -> tuple[int, list[str]]: ...


def _extract_digest(image: str) -> str:
    if "@sha256:" in image:
        return "sha256:" + image.split("@sha256:", 1)[1]
    return "unpinned"


class KubernetesJobBackend:
    """One-shot gVisor Kubernetes Job executor using immutable per-attempt Secrets."""

    def __init__(self, settings: BrokerSettings) -> None:
        self.settings = settings
        host = os.getenv("KUBERNETES_SERVICE_HOST", "")
        port = os.getenv("KUBERNETES_SERVICE_PORT", "443")
        token_path = Path("/var/run/secrets/kubernetes.io/serviceaccount/token")
        ca_path = Path("/var/run/secrets/kubernetes.io/serviceaccount/ca.crt")
        self.base_url = f"https://{host}:{port}"
        self.token_path = token_path
        self.verify: str | bool = str(ca_path) if ca_path.is_file() else True

    def _client(self) -> httpx.Client:
        token = self.token_path.read_text(encoding="utf-8").strip()
        return httpx.Client(
            base_url=self.base_url,
            headers={"Authorization": f"Bearer {token}"},
            verify=self.verify,
            timeout=httpx.Timeout(15.0, connect=5.0),
            trust_env=False,
        )

    def runtime_ready(self) -> tuple[bool, str]:
        if not self.settings.runner_image or "@sha256:" not in self.settings.runner_image:
            return False, "unpinned_runner_image"
        try:
            with self._client() as client:
                rc = client.get(f"/apis/node.k8s.io/v1/runtimeclasses/{self.settings.runtime_class}")
                if rc.status_code != 200:
                    return False, "runtime_unavailable"
                if rc.json().get("handler") != "runsc":
                    return False, "invalid_runtime_handler"
                np = client.get(f"/apis/networking.k8s.io/v1/namespaces/{self.settings.namespace}/networkpolicies")
                if np.status_code != 200 or not np.json().get("items"):
                    return False, "network_policy_missing"
                return True, "ok"
        except Exception:
            LOGGER.warning("Failed verifying gVisor RuntimeClass and NetworkPolicy", exc_info=True)
            return False, "runtime_check_failed"

    def _build_job_manifest(self, attempt_id: str, investigation_id: str, attempt: int) -> dict[str, Any]:
        return {
            "apiVersion": "batch/v1",
            "kind": "Job",
            "metadata": {
                "name": attempt_id,
                "namespace": self.settings.namespace,
                "labels": {
                    "app": "sentinel-sandbox",
                    "sentinel.ai/attempt-id": attempt_id,
                    "sentinel.ai/investigation-id": investigation_id[:63],
                    "sentinel.ai/attempt": str(attempt),
                    "sentinel.ai/policy-version": POLICY_VERSION,
                },
            },
            "spec": {
                "backoffLimit": 0,
                "completions": 1,
                "parallelism": 1,
                "activeDeadlineSeconds": self.settings.end_to_end_timeout,
                "ttlSecondsAfterFinished": 60,
                "template": {
                    "metadata": {
                        "labels": {
                            "app": "sentinel-sandbox",
                            "sentinel.ai/attempt-id": attempt_id,
                        }
                    },
                    "spec": {
                        "runtimeClassName": self.settings.runtime_class,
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
                        "containers": [
                            {
                                "name": "runner",
                                "image": self.settings.runner_image,
                                "imagePullPolicy": "IfNotPresent",
                                "env": [
                                    {"name": "SANDBOX_TIMEOUT_SECONDS", "value": str(self.settings.execution_timeout)},
                                    {"name": "AWS_EC2_METADATA_DISABLED", "value": "true"},
                                ],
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
                                "terminationMessagePath": "/dev/termination-log",
                                "terminationMessagePolicy": "File",
                                "volumeMounts": [
                                    {"name": "input", "mountPath": "/input", "readOnly": True},
                                    {"name": "scratch", "mountPath": "/tmp"},
                                ],
                            }
                        ],
                        "volumes": [
                            {
                                "name": "input",
                                "secret": {"secretName": attempt_id, "defaultMode": 0o444},
                            },
                            {
                                "name": "scratch",
                                "emptyDir": {"medium": "Memory", "sizeLimit": "32Mi"},
                            },
                        ],
                    },
                },
            },
        }

    def _build_secret_manifest(
        self, attempt_id: str, job_uid: str, source: str, snapshot_json: str
    ) -> dict[str, Any]:
        return {
            "apiVersion": "v1",
            "kind": "Secret",
            "metadata": {
                "name": attempt_id,
                "namespace": self.settings.namespace,
                "labels": {"app": "sentinel-sandbox", "sentinel.ai/attempt-id": attempt_id},
                "ownerReferences": [
                    {
                        "apiVersion": "batch/v1",
                        "kind": "Job",
                        "name": attempt_id,
                        "uid": job_uid,
                        "controller": True,
                        "blockOwnerDeletion": True,
                    }
                ],
            },
            "immutable": True,
            "type": "Opaque",
            "data": {
                "program.py": base64.b64encode(source.encode("utf-8")).decode("ascii"),
                "snapshot.json": base64.b64encode(snapshot_json.encode("utf-8")).decode("ascii"),
            },
        }

    def _delete_attempt_resources(self, client: httpx.Client, attempt_id: str) -> str:
        ns = self.settings.namespace
        errors = []
        for path in (
            f"/apis/batch/v1/namespaces/{ns}/jobs/{attempt_id}?propagationPolicy=Background",
            f"/api/v1/namespaces/{ns}/secrets/{attempt_id}",
        ):
            try:
                resp = client.delete(path)
                if resp.status_code not in (200, 202, 404):
                    errors.append(f"{path}:{resp.status_code}")
            except Exception:
                errors.append(path)
        return "deleted" if not errors else "cleanup_failed"

    def execute(
        self,
        attempt_id: str,
        investigation_id: str,
        attempt: int,
        source: str,
        snapshot_json: str,
        cancel_event: threading.Event,
    ) -> ExecutionOutcome:
        started = time.monotonic()
        runner_digest = _extract_digest(self.settings.runner_image)
        ns = self.settings.namespace
        with self._client() as client:
            job_manifest = self._build_job_manifest(attempt_id, investigation_id, attempt)
            create_job = client.post(f"/apis/batch/v1/namespaces/{ns}/jobs", json=job_manifest)
            if create_job.status_code == 409:
                # Deterministic idempotent reconciliation after restart
                existing = client.get(f"/apis/batch/v1/namespaces/{ns}/jobs/{attempt_id}")
                if existing.status_code != 200:
                    return ExecutionOutcome(attempt_id, "failed", "job_reconcile_failed", None, 0, 0, runner_digest, "none")
                job_uid = existing.json()["metadata"]["uid"]
            elif create_job.status_code in (200, 201):
                job_uid = create_job.json()["metadata"]["uid"]
                secret_manifest = self._build_secret_manifest(attempt_id, job_uid, source, snapshot_json)
                create_sec = client.post(f"/api/v1/namespaces/{ns}/secrets", json=secret_manifest)
                if create_sec.status_code not in (200, 201, 409):
                    cleanup = self._delete_attempt_resources(client, attempt_id)
                    return ExecutionOutcome(attempt_id, "failed", "secret_create_failed", None, 0, 0, runner_digest, cleanup)
            elif create_job.status_code == 403:
                return ExecutionOutcome(attempt_id, "rejected", "admission_or_quota_rejected", None, 0, 0, runner_digest, "none")
            else:
                return ExecutionOutcome(attempt_id, "failed", "job_create_failed", None, 0, 0, runner_digest, "none")

            deadline = started + self.settings.end_to_end_timeout
            term_msg = ""
            status = "timed_out"
            reason_code = "end_to_end_timeout"
            exec_duration_ms = 0

            while time.monotonic() < deadline:
                if cancel_event.is_set():
                    status = "cancelled"
                    reason_code = "cancelled"
                    break
                pods_resp = client.get(
                    f"/api/v1/namespaces/{ns}/pods",
                    params={"labelSelector": f"job-name={attempt_id}"},
                )
                if pods_resp.status_code == 200:
                    items = pods_resp.json().get("items") or []
                    if items:
                        pod = items[0]
                        phase = (pod.get("status") or {}).get("phase")
                        c_statuses = (pod.get("status") or {}).get("containerStatuses") or []
                        terminated = ((c_statuses[0].get("state") or {}).get("terminated") if c_statuses else None)
                        if terminated or phase in ("Succeeded", "Failed"):
                            term_msg = (terminated or {}).get("message") or ""
                            exit_code = (terminated or {}).get("exitCode")
                            term_reason = (terminated or {}).get("reason") or ""
                            if term_reason == "OOMKilled":
                                status, reason_code = "failed", "oom_killed"
                            elif exit_code == 124:
                                status, reason_code = "timed_out", "execution_timeout"
                            elif phase == "Succeeded" and exit_code == 0:
                                status, reason_code = "completed", "ok"
                            else:
                                status, reason_code = "failed", "execution_error"
                            break
                time.sleep(0.75)

            total_ms = int((time.monotonic() - started) * 1000)
            cleanup = self._delete_attempt_resources(client, attempt_id)

        parsed_result: dict[str, Any] | None = None
        if term_msg:
            if len(term_msg.encode("utf-8")) > MAX_RESULT_BYTES:
                status, reason_code = "failed", "result_oversized"
            else:
                try:
                    envelope = json.loads(term_msg)
                    exec_duration_ms = int(envelope.get("duration_ms", 0))
                    if envelope.get("ok") is True and isinstance(envelope.get("result"), dict):
                        parsed_result = envelope["result"]
                    else:
                        reason_code = str(envelope.get("reason_code") or reason_code)
                        status = "timed_out" if reason_code == "execution_timeout" else "failed"
                except Exception:
                    status, reason_code = "failed", "invalid_result_json"
        elif status == "completed":
            status, reason_code = "failed", "empty_termination_message"

        overhead_ms = max(0, total_ms - exec_duration_ms)
        return ExecutionOutcome(
            attempt_id=attempt_id,
            status=status,
            reason_code=reason_code,
            result=parsed_result,
            duration_ms=exec_duration_ms,
            overhead_ms=overhead_ms,
            runner_digest=runner_digest,
            cleanup_status=cleanup,
        )

    def cancel(self, attempt_id: str) -> str:
        with self._client() as client:
            return self._delete_attempt_resources(client, attempt_id)

    def sweep_orphans(self, active_ids: set[str]) -> tuple[int, list[str]]:
        deleted = 0
        failed: list[str] = []
        cutoff = datetime.now(UTC) - timedelta(seconds=ORPHAN_MAX_AGE_SECONDS)
        ns = self.settings.namespace
        with self._client() as client:
            jobs_resp = client.get(f"/apis/batch/v1/namespaces/{ns}/jobs", params={"labelSelector": "app=sentinel-sandbox"})
            if jobs_resp.status_code != 200:
                return 0, ["list_jobs_failed"]
            for job in jobs_resp.json().get("items") or []:
                name = job["metadata"]["name"]
                if name in active_ids:
                    continue
                created_raw = job["metadata"].get("creationTimestamp", "")
                status = job.get("status") or {}
                finished = bool(status.get("succeeded") or status.get("failed"))
                stale = False
                if created_raw:
                    try:
                        created_dt = datetime.fromisoformat(created_raw.replace("Z", "+00:00"))
                        stale = created_dt < cutoff
                    except ValueError:
                        stale = True
                if finished or stale:
                    res = self._delete_attempt_resources(client, name)
                    if res == "deleted":
                        deleted += 1
                    else:
                        failed.append(name)
        return deleted, failed


class LocalSubprocessBackend:
    """Strictly for offline unit tests and local verification harness (never used inside EKS)."""

    def __init__(self, runner_digest: str = "sha256:" + "0" * 64, runtime_ok: bool = True, timeout: int = 5) -> None:
        self.runner_digest = runner_digest
        self.runtime_ok = runtime_ok
        self.timeout = timeout
        self.active_dirs: dict[str, Path] = {}
        self.cleanup_should_fail = False
        self.orphan_ids: set[str] = set()

    def runtime_ready(self) -> tuple[bool, str]:
        return (True, "ok") if self.runtime_ok else (False, "runtime_unavailable")

    def execute(
        self,
        attempt_id: str,
        investigation_id: str,
        attempt: int,
        source: str,
        snapshot_json: str,
        cancel_event: threading.Event,
    ) -> ExecutionOutcome:
        import importlib.util

        started = time.monotonic()
        launcher_path = Path(__file__).resolve().parent.parent / "sandbox-runner" / "launcher.py"
        spec = importlib.util.spec_from_file_location("local_sandbox_launcher", launcher_path)
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)

        if cancel_event.is_set():
            return ExecutionOutcome(attempt_id, "cancelled", "cancelled", None, 0, 0, self.runner_digest, "deleted")

        with tempfile.TemporaryDirectory(prefix=f"{attempt_id}-") as tmp:
            base = Path(tmp)
            self.active_dirs[attempt_id] = base
            in_dir = base / "input"
            in_dir.mkdir()
            (in_dir / "program.py").write_text(source, encoding="utf-8")
            (in_dir / "snapshot.json").write_text(snapshot_json, encoding="utf-8")
            term = base / "termination-log"
            code = mod.run_launcher(in_dir, term, timeout_seconds=self.timeout)
            msg = json.loads(term.read_text(encoding="utf-8"))
            self.active_dirs.pop(attempt_id, None)

        total_ms = int((time.monotonic() - started) * 1000)
        duration_ms = int(msg.get("duration_ms", total_ms))
        overhead_ms = max(0, total_ms - duration_ms)
        cleanup = "cleanup_failed" if self.cleanup_should_fail else "deleted"
        if cancel_event.is_set():
            return ExecutionOutcome(attempt_id, "cancelled", "cancelled", None, duration_ms, overhead_ms, self.runner_digest, cleanup)
        if code == 0 and msg.get("ok") is True:
            return ExecutionOutcome(attempt_id, "completed", "ok", msg.get("result"), duration_ms, overhead_ms, self.runner_digest, cleanup)
        reason = str(msg.get("reason_code") or "execution_error")
        status = "timed_out" if reason == "execution_timeout" else "failed"
        return ExecutionOutcome(attempt_id, status, reason, None, duration_ms, overhead_ms, self.runner_digest, cleanup)

    def cancel(self, attempt_id: str) -> str:
        self.active_dirs.pop(attempt_id, None)
        return "deleted"

    def sweep_orphans(self, active_ids: set[str]) -> tuple[int, list[str]]:
        if self.cleanup_should_fail:
            return 0, sorted(self.orphan_ids or {"simulated-orphan"})
        stale = [aid for aid in list(self.orphan_ids) if aid not in active_ids]
        for aid in stale:
            self.orphan_ids.discard(aid)
        return len(stale), []


class AttemptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    investigation_id: str
    attempt: int
    kind: str
    source: str
    snapshot: dict[str, Any]


def create_broker_app(settings: BrokerSettings | None = None, backend: SandboxBackend | None = None) -> FastAPI:
    cfg = settings or BrokerSettings.from_env()
    if backend is None:
        if not os.getenv("KUBERNETES_SERVICE_HOST"):
            raise RuntimeError("Broker refuses to start without Kubernetes backend in production.")
        exec_backend: SandboxBackend = KubernetesJobBackend(cfg)
    else:
        exec_backend = backend

    lock = threading.Lock()
    active_cancels: dict[str, threading.Event] = {}
    completed_cache: dict[str, ExecutionOutcome] = {}
    dispatch_halted = {"value": False, "reason": ""}

    def _run_sweep() -> tuple[int, list[str]]:
        with lock:
            active_ids = set(active_cancels.keys())
        deleted, failed = exec_backend.sweep_orphans(active_ids)
        if failed:
            LOGGER.error("ALERT: Sandbox orphan cleanup failed for %s; halting dispatch", failed)
            dispatch_halted["value"] = True
            dispatch_halted["reason"] = "cleanup_failed"
        return deleted, failed

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        stop = asyncio.Event()
        # Reconcile/sweep orphans on startup
        await asyncio.to_thread(_run_sweep)

        async def sweeper():
            while not stop.is_set():
                try:
                    await asyncio.wait_for(stop.wait(), timeout=cfg.sweep_interval)
                except TimeoutError:
                    await asyncio.to_thread(_run_sweep)

        task = asyncio.create_task(sweeper())
        try:
            yield
        finally:
            stop.set()
            await task

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)

    def _authorize(authorization: str | None) -> None:
        if not cfg.token:
            raise HTTPException(503, "Broker authentication is not configured.")
        expected = f"Bearer {cfg.token}"
        if not authorization or not hmac.compare_digest(authorization, expected):
            raise HTTPException(401, "Unauthorized broker caller.")

    @app.get("/live")
    def live():
        return {"live": True}

    @app.get("/health")
    def health():
        if dispatch_halted["value"]:
            return JSONResponse({"ready": False, "reason": dispatch_halted["reason"]}, status_code=503)
        ok, reason = exec_backend.runtime_ready()
        return JSONResponse({"ready": ok, "reason": reason, "policy_version": POLICY_VERSION}, status_code=200 if ok else 503)

    @app.post("/v1/attempts")
    async def create_attempt(req: AttemptRequest, authorization: str | None = Header(default=None)):
        _authorize(authorization)
        if dispatch_halted["value"]:
            raise HTTPException(503, "Sandbox dispatch halted pending orphan cleanup recovery.")

        ok, reason = await asyncio.to_thread(exec_backend.runtime_ready)
        if not ok:
            raise HTTPException(503, f"Sandbox runtime not ready: {reason}")

        try:
            kind = validate_kind(req.kind)
            source = validate_source(req.source)
            snapshot = validate_snapshot_payload(req.snapshot)
        except DiagnosticValidationError as exc:
            raise HTTPException(400, f"{exc.reason_code}: {exc}") from None

        snapshot_json = canonical_json(snapshot)
        input_digest = sha256_digest(snapshot_json)
        attempt_id = deterministic_attempt_id(req.investigation_id, req.attempt, input_digest)

        with lock:
            if attempt_id in completed_cache:
                cached = completed_cache[attempt_id]
                return cached.__dict__
            if attempt_id in active_cancels:
                raise HTTPException(409, f"Attempt {attempt_id} is already in progress.")
            if len(active_cancels) >= cfg.max_concurrent:
                raise HTTPException(429, "Cluster sandbox concurrency limit reached.")
            cancel_ev = threading.Event()
            active_cancels[attempt_id] = cancel_ev

        try:
            outcome = await asyncio.to_thread(
                exec_backend.execute,
                attempt_id,
                req.investigation_id,
                req.attempt,
                source,
                snapshot_json,
                cancel_ev,
            )
            if outcome.cleanup_status != "deleted" and outcome.cleanup_status != "none":
                LOGGER.error("ALERT: Sandbox cleanup failed for %s; halting dispatch", attempt_id)
                dispatch_halted["value"] = True
                dispatch_halted["reason"] = "cleanup_failed"
            with lock:
                completed_cache[attempt_id] = outcome
                if len(completed_cache) > 128:
                    oldest = next(iter(completed_cache))
                    completed_cache.pop(oldest, None)
            return outcome.__dict__
        finally:
            with lock:
                active_cancels.pop(attempt_id, None)

    @app.delete("/v1/attempts/{attempt_id}")
    async def cancel_attempt(attempt_id: str, authorization: str | None = Header(default=None)):
        _authorize(authorization)
        with lock:
            ev = active_cancels.get(attempt_id)
            if ev is not None:
                ev.set()
        cleanup = await asyncio.to_thread(exec_backend.cancel, attempt_id)
        return {"attempt_id": attempt_id, "cleanup_status": cleanup}

    @app.post("/v1/sweep")
    async def sweep_now(authorization: str | None = Header(default=None)):
        _authorize(authorization)
        deleted, failed = await asyncio.to_thread(_run_sweep)
        if failed:
            return JSONResponse({"deleted": deleted, "failed": failed, "dispatch_halted": True}, status_code=503)
        return {"deleted": deleted, "failed": [], "dispatch_halted": dispatch_halted["value"]}

    return app


app = create_broker_app() if os.getenv("KUBERNETES_SERVICE_HOST") else None
