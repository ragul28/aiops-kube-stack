"""Allowlisted projection, AST validation, trusted verification, and audit records for isolated diagnostics."""

from __future__ import annotations

import ast
from dataclasses import dataclass
import hashlib
import json
import math
import numbers
import re
from typing import Any

from sentinel.tools import MAX_SERIES_LENGTH

SUPPORTED_KINDS = ("sustained_breach", "event_counts", "explore_metrics")
POLICY_VERSION = "009-gvisor-v1"

MAX_SOURCE_BYTES = 8 * 1024
MAX_SNAPSHOT_BYTES = 64 * 1024
MAX_RESULT_BYTES = 2 * 1024
EXECUTION_TIMEOUT_SECONDS = 15
END_TO_END_TIMEOUT_SECONDS = 120
MAX_CONCURRENT_SANDBOXES = 2

APPROVED_EVENT_CODES = (
    "timeout",
    "retry",
    "oom",
    "error_5xx",
    "throttle",
    "rebalance",
    "schema",
    "network",
    "other",
)

APPROVED_IMPORTS = frozenset({"json", "math", "statistics", "collections", "itertools"})
BLOCKED_CALLS = frozenset(
    {
        "__import__",
        "breakpoint",
        "compile",
        "delattr",
        "dir",
        "eval",
        "exec",
        "getattr",
        "globals",
        "input",
        "locals",
        "open",
        "setattr",
        "vars",
    }
)

_EVENT_CLASSIFIERS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("timeout", re.compile(r"\b(timeout|timed[\s_-]*out|deadline|stalled|hung)\b", re.IGNORECASE)),
    ("retry", re.compile(r"\b(retr(?:y|ies|ying)|backoff|deadletter|dlq|reclaim)\b", re.IGNORECASE)),
    ("oom", re.compile(r"\b(oom|oomkill(?:ed)?|exit\s*137|memorypressure|out of memory)\b", re.IGNORECASE)),
    ("error_5xx", re.compile(r"\b(5\d\d|5xx|bad gateway|service unavailable|internal server error)\b", re.IGNORECASE)),
    ("throttle", re.compile(r"\b(throttl\w*|rate[\s_-]*limit|429|capacity|rcu|contention|pool exhaustion)\b", re.IGNORECASE)),
    ("rebalance", re.compile(r"\b(rebalance|spot|interruption|preempt|evict\w*|drain\w*)\b", re.IGNORECASE)),
    ("schema", re.compile(r"\b(schema|parquet|null\s+\w+|validation|malformed|poison)\b", re.IGNORECASE)),
    ("network", re.compile(r"\b(egress|nat|cross-zone|networkin|bandwidth|packet|dns|socket)\b", re.IGNORECASE)),
)

_EVIDENCE_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,63}$")


class DiagnosticValidationError(ValueError):
    """Raised when a diagnostic request, snapshot, proposal, or output violates policy."""

    def __init__(self, reason_code: str, message: str) -> None:
        super().__init__(message)
        self.reason_code = reason_code


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":"))


def sha256_digest(text: str) -> str:
    return f"sha256:{hashlib.sha256(text.encode('utf-8')).hexdigest()}"


def _finite_float(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise DiagnosticValidationError("invalid_number", f"{label} must be a real number.")
    try:
        num = float(value)
    except OverflowError as exc:
        raise DiagnosticValidationError("invalid_number", f"{label} overflows float64.") from exc
    if not math.isfinite(num):
        raise DiagnosticValidationError("non_finite_value", f"{label} must be finite.")
    return num


def classify_event_text(text: str) -> str:
    """Classify an observation in trusted code without exposing raw text to the sandbox."""
    if not isinstance(text, str):
        return "other"
    for code, pattern in _EVENT_CLASSIFIERS:
        if pattern.search(text):
            return code
    return "other"


def validate_kind(kind: Any) -> str:
    if not isinstance(kind, str) or kind not in SUPPORTED_KINDS:
        raise DiagnosticValidationError(
            "unsupported_kind",
            f"Diagnostic kind must be one of {', '.join(SUPPORTED_KINDS)}.",
        )
    return kind


def build_snapshot(scenario: dict[str, Any], evidence: list[dict[str, Any]]) -> dict[str, Any]:
    """Construct a minimized, strictly allowlisted snapshot for sandbox execution.

    Excludes raw logs, prompts, credentials, resource names, personal identifiers, and runbooks.
    """
    if not isinstance(scenario, dict):
        raise DiagnosticValidationError("invalid_snapshot", "Scenario must be an object.")
    raw_series = scenario.get("series")
    if not isinstance(raw_series, list) or not raw_series:
        raise DiagnosticValidationError("invalid_snapshot", "Scenario series must be a non-empty list.")
    if len(raw_series) > MAX_SERIES_LENGTH:
        raise DiagnosticValidationError("snapshot_oversized", "Scenario series exceeds sample limit.")

    samples = [_finite_float(v, f"samples[{i}]") for i, v in enumerate(raw_series)]
    threshold = _finite_float(scenario.get("threshold"), "threshold")

    raw_times = scenario.get("relative_times")
    relative_times: list[float] | None = None
    if raw_times is not None:
        if not isinstance(raw_times, list) or len(raw_times) != len(samples):
            raise DiagnosticValidationError("invalid_snapshot", "relative_times must match samples length.")
        relative_times = []
        prev = -1.0
        for idx, t in enumerate(raw_times):
            val = _finite_float(t, f"relative_times[{idx}]")
            if val < 0 or val < prev:
                raise DiagnosticValidationError("invalid_snapshot", "relative_times must be non-negative monotonic.")
            relative_times.append(val)
            prev = val

    if not isinstance(evidence, list):
        raise DiagnosticValidationError("invalid_snapshot", "Evidence must be a list.")

    events: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for idx, item in enumerate(evidence):
        if not isinstance(item, dict):
            raise DiagnosticValidationError("invalid_snapshot", f"evidence[{idx}] must be an object.")
        eid = item.get("id")
        if not isinstance(eid, str) or not _EVIDENCE_ID_RE.match(eid):
            raise DiagnosticValidationError("invalid_evidence_id", f"Invalid opaque evidence ID at index {idx}.")
        if eid in seen_ids:
            raise DiagnosticValidationError("duplicate_evidence_id", f"Duplicate evidence ID {eid}.")
        seen_ids.add(eid)
        code = item.get("code")
        if code is not None:
            if not isinstance(code, str) or code not in APPROVED_EVENT_CODES:
                raise DiagnosticValidationError("invalid_event_code", f"Unapproved event code {code!r}.")
        else:
            code = classify_event_text(str(item.get("text", "")))
        events.append({"id": eid, "code": code})

    snapshot: dict[str, Any] = {
        "samples": samples,
        "threshold": threshold,
        "events": events,
    }
    if relative_times is not None:
        snapshot["relative_times"] = relative_times

    encoded = canonical_json(snapshot).encode("utf-8")
    if len(encoded) > MAX_SNAPSHOT_BYTES:
        raise DiagnosticValidationError(
            "snapshot_oversized",
            f"Projected snapshot is {len(encoded)} bytes, exceeding {MAX_SNAPSHOT_BYTES} bytes.",
        )
    return snapshot


def validate_snapshot_payload(payload: Any) -> dict[str, Any]:
    """Reject unknown fields, non-finite values, or oversized snapshot objects before scheduling."""
    if not isinstance(payload, dict):
        raise DiagnosticValidationError("invalid_snapshot", "Snapshot must be a JSON object.")
    allowed_keys = {"samples", "threshold", "events", "relative_times"}
    extra = set(payload.keys()) - allowed_keys
    if extra:
        raise DiagnosticValidationError("unknown_fields", f"Unexpected snapshot fields: {sorted(extra)}.")
    if "samples" not in payload or "threshold" not in payload or "events" not in payload:
        raise DiagnosticValidationError("invalid_snapshot", "Snapshot missing required keys.")
    raw_events = payload["events"]
    if not isinstance(raw_events, list):
        raise DiagnosticValidationError("invalid_snapshot", "Snapshot events must be a list.")
    for idx, ev in enumerate(raw_events):
        if not isinstance(ev, dict) or set(ev.keys()) != {"id", "code"}:
            raise DiagnosticValidationError(
                "unknown_fields", f"Snapshot event[{idx}] must contain only id and code."
            )
    scenario_like: dict[str, Any] = {"series": payload["samples"], "threshold": payload["threshold"]}
    if "relative_times" in payload and payload["relative_times"] is not None:
        scenario_like["relative_times"] = payload["relative_times"]
    return build_snapshot(scenario_like, raw_events)


def validate_source(source: Any) -> str:
    """Apply static AST hygiene checks before scheduling inside gVisor."""
    if not isinstance(source, str) or not source.strip():
        raise DiagnosticValidationError("invalid_source", "Diagnostic source must be non-empty Python code.")
    raw_bytes = source.encode("utf-8")
    if len(raw_bytes) > MAX_SOURCE_BYTES:
        raise DiagnosticValidationError(
            "source_oversized",
            f"Diagnostic source is {len(raw_bytes)} bytes, exceeding {MAX_SOURCE_BYTES} bytes.",
        )
    try:
        tree = ast.parse(source, mode="exec")
    except SyntaxError as exc:
        raise DiagnosticValidationError("syntax_error", f"Proposed Python code has invalid syntax: {exc.msg}.") from exc

    has_diagnose_fn = any(
        isinstance(node, ast.FunctionDef)
        and node.name == "diagnose"
        and len(node.args.args) == 1
        for node in tree.body
    )
    if not has_diagnose_fn:
        raise DiagnosticValidationError(
            "missing_diagnose_fn",
            "Proposed Python source must define top-level `def diagnose(snapshot):`.",
        )

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                root = alias.name.split(".", 1)[0]
                if root not in APPROVED_IMPORTS:
                    raise DiagnosticValidationError("disallowed_import", f"Import {alias.name!r} is not allowed.")
        elif isinstance(node, ast.ImportFrom):
            if node.level and node.level > 0:
                raise DiagnosticValidationError("disallowed_import", "Relative imports are not allowed.")
            root = (node.module or "").split(".", 1)[0]
            if root not in APPROVED_IMPORTS:
                raise DiagnosticValidationError("disallowed_import", f"Import from {node.module!r} is not allowed.")
        elif isinstance(node, ast.Call):
            if isinstance(node.func, ast.Name) and node.func.id in BLOCKED_CALLS:
                raise DiagnosticValidationError("disallowed_call", f"Call to {node.func.id!r} is not allowed.")
            if isinstance(node.func, ast.Attribute) and node.func.attr in BLOCKED_CALLS:
                raise DiagnosticValidationError("disallowed_call", f"Call to attribute {node.func.attr!r} is not allowed.")
        elif isinstance(node, ast.Attribute) and node.attr.startswith("__") and node.attr.endswith("__"):
            raise DiagnosticValidationError("disallowed_attribute", f"Dunder attribute {node.attr!r} is not allowed.")
        elif isinstance(node, ast.Name) and node.id.startswith("__") and node.id.endswith("__"):
            if node.id != "__name__":
                raise DiagnosticValidationError("disallowed_name", f"Dunder name {node.id!r} is not allowed.")

    return source


def validate_proposal(proposal: Any, expected_kind: str, allowed_evidence_ids: set[str]) -> dict[str, Any]:
    """Validate Nemotron's typed diagnostic proposal before scheduling."""
    if not isinstance(proposal, dict):
        raise DiagnosticValidationError("malformed_proposal", "Diagnostic proposal must be a JSON object.")
    expected_keys = {"kind", "source", "evidence_ids"}
    if set(proposal.keys()) != expected_keys:
        raise DiagnosticValidationError(
            "malformed_proposal",
            f"Proposal keys must be exactly {sorted(expected_keys)}.",
        )
    kind = validate_kind(proposal.get("kind"))
    if kind != expected_kind:
        raise DiagnosticValidationError("kind_mismatch", f"Proposed kind {kind!r} does not match {expected_kind!r}.")
    source = validate_source(proposal.get("source"))
    evidence_ids = proposal.get("evidence_ids")
    if (
        not isinstance(evidence_ids, list)
        or not evidence_ids
        or not all(isinstance(eid, str) and eid in allowed_evidence_ids for eid in evidence_ids)
    ):
        raise DiagnosticValidationError("unknown_evidence_id", "Proposal contains missing or unknown evidence_ids.")
    # Deduplicate while preserving order
    deduped = list(dict.fromkeys(evidence_ids))
    return {"kind": kind, "source": source, "evidence_ids": deduped}


def compute_reference(kind: str, snapshot: dict[str, Any]) -> dict[str, Any]:
    """Independently compute the ground-truth diagnostic result in trusted Python."""
    validate_kind(kind)
    valid_snapshot = validate_snapshot_payload(snapshot)
    samples = valid_snapshot["samples"]
    threshold = valid_snapshot["threshold"]
    events = valid_snapshot["events"]

    if kind == "sustained_breach":
        breaches = 0
        longest_run = 0
        best_start: int | None = None
        best_end: int | None = None
        cur_run = 0
        cur_start = 0
        for idx, val in enumerate(samples):
            if val > threshold:
                breaches += 1
                if cur_run == 0:
                    cur_start = idx
                cur_run += 1
                if cur_run > longest_run:
                    longest_run = cur_run
                    best_start = cur_start
                    best_end = idx
            else:
                cur_run = 0
        return {
            "kind": "sustained_breach",
            "breaches": breaches,
            "longest_run": longest_run,
            "start_index": best_start,
            "end_index": best_end,
            "sample_count": len(samples),
        }

    if kind == "explore_metrics":
        return {"kind": "explore_metrics", "sample_count": len(samples), "total_events": len(events)}

    counts: dict[str, int] = {}
    for ev in events:
        code = ev["code"]
        counts[code] = counts.get(code, 0) + 1
    return {
        "kind": "event_counts",
        "total_events": len(events),
        "counts": dict(sorted(counts.items())),
    }


def _strict_int(value: Any, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise DiagnosticValidationError("invalid_result_schema", f"{label} must be an integer.")
    return value


def verify_result(kind: str, snapshot: dict[str, Any], raw_output: Any) -> dict[str, Any]:
    """Validate bounded sandbox JSON output and independently verify every measurement."""
    validate_kind(kind)
    valid_snapshot = validate_snapshot_payload(snapshot)
    allowed_ids = {ev["id"] for ev in valid_snapshot["events"]}

    if isinstance(raw_output, (bytes, bytearray)):
        if len(raw_output) > MAX_RESULT_BYTES:
            raise DiagnosticValidationError("result_oversized", "Sandbox result exceeds 2 KiB limit.")
        try:
            raw_output = json.loads(raw_output.decode("utf-8"))
        except Exception as exc:
            raise DiagnosticValidationError("invalid_result_json", "Sandbox output is not valid UTF-8 JSON.") from exc
    elif isinstance(raw_output, str):
        if len(raw_output.encode("utf-8")) > MAX_RESULT_BYTES:
            raise DiagnosticValidationError("result_oversized", "Sandbox result exceeds 2 KiB limit.")
        try:
            raw_output = json.loads(raw_output)
        except Exception as exc:
            raise DiagnosticValidationError("invalid_result_json", "Sandbox output is not valid JSON.") from exc
    elif isinstance(raw_output, dict):
        try:
            encoded = canonical_json(raw_output).encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise DiagnosticValidationError("non_finite_value", "Sandbox output contains invalid or non-finite values.") from exc
        if len(encoded) > MAX_RESULT_BYTES:
            raise DiagnosticValidationError("result_oversized", "Sandbox result exceeds 2 KiB limit.")
    else:
        raise DiagnosticValidationError("invalid_result_schema", "Sandbox output must be a JSON object.")

    if not isinstance(raw_output, dict):
        raise DiagnosticValidationError("invalid_result_schema", "Sandbox output must be a JSON object.")

    expected = compute_reference(kind, valid_snapshot)

    if kind == "sustained_breach":
        allowed_keys = {"kind", "breaches", "longest_run", "start_index", "end_index", "evidence_ids"}
        extra = set(raw_output.keys()) - allowed_keys
        if extra:
            raise DiagnosticValidationError("extra_fields", f"Unexpected output fields: {sorted(extra)}.")
        required = {"kind", "breaches", "longest_run", "start_index", "end_index"}
        if not required.issubset(raw_output.keys()):
            raise DiagnosticValidationError("invalid_result_schema", "Missing required sustained_breach fields.")
        if raw_output["kind"] != "sustained_breach":
            raise DiagnosticValidationError("kind_mismatch", "Output kind mismatch.")
        breaches = _strict_int(raw_output["breaches"], "breaches")
        longest_run = _strict_int(raw_output["longest_run"], "longest_run")
        start_index = raw_output["start_index"]
        end_index = raw_output["end_index"]
        if start_index is not None:
            start_index = _strict_int(start_index, "start_index")
        if end_index is not None:
            end_index = _strict_int(end_index, "end_index")

        if (
            breaches != expected["breaches"]
            or longest_run != expected["longest_run"]
            or start_index != expected["start_index"]
            or end_index != expected["end_index"]
        ):
            raise DiagnosticValidationError(
                "verification_mismatch",
                "Sandbox sustained_breach output did not match independent trusted recomputation.",
            )
    elif kind == "explore_metrics":
        allowed_keys = {"kind", "metrics", "summary", "evidence_ids"}
        extra = set(raw_output.keys()) - allowed_keys
        if extra:
            raise DiagnosticValidationError("extra_fields", f"Unexpected output fields: {sorted(extra)}.")
        if raw_output.get("kind") != "explore_metrics":
            raise DiagnosticValidationError("kind_mismatch", "Output kind must be explore_metrics.")
        metrics = raw_output.get("metrics")
        if not isinstance(metrics, dict) or not metrics or len(metrics) > 20:
            raise DiagnosticValidationError("invalid_result_schema", "explore_metrics requires a non-empty metrics dict (<= 20 keys).")
        cleaned_metrics: dict[str, Any] = {}
        for k, v in metrics.items():
            if not isinstance(k, str) or not 1 <= len(k) <= 64:
                raise DiagnosticValidationError("invalid_result_schema", "Invalid metric key.")
            if isinstance(v, bool) or v is None or isinstance(v, int):
                cleaned_metrics[k] = v
            elif isinstance(v, float):
                if not math.isfinite(v):
                    raise DiagnosticValidationError("non_finite_value", f"Non-finite metric value for {k}.")
                cleaned_metrics[k] = round(v, 6)
            elif isinstance(v, str) and len(v) <= 120:
                cleaned_metrics[k] = v
            elif isinstance(v, list) and len(v) <= 16 and all(isinstance(x, (int, float)) and not isinstance(x, bool) and math.isfinite(float(x)) for x in v):
                cleaned_metrics[k] = [round(float(x), 6) if isinstance(x, float) else x for x in v]
            else:
                raise DiagnosticValidationError("invalid_result_schema", f"Unsupported metric value type for {k}.")
        summary_text = raw_output.get("summary")
        if summary_text is not None and (not isinstance(summary_text, str) or len(summary_text) > 280):
            raise DiagnosticValidationError("invalid_result_schema", "Invalid explore_metrics summary.")
        expected = {
            "kind": "explore_metrics",
            "metrics": cleaned_metrics,
            **({"summary": summary_text.strip()} if summary_text else {}),
        }
    else:
        allowed_keys = {"kind", "total_events", "counts", "evidence_ids"}
        extra = set(raw_output.keys()) - allowed_keys
        if extra:
            raise DiagnosticValidationError("extra_fields", f"Unexpected output fields: {sorted(extra)}.")
        if not {"kind", "counts"}.issubset(raw_output.keys()):
            raise DiagnosticValidationError("invalid_result_schema", "Missing required event_counts fields.")
        if raw_output["kind"] != "event_counts":
            raise DiagnosticValidationError("kind_mismatch", "Output kind mismatch.")
        counts = raw_output["counts"]
        if not isinstance(counts, dict):
            raise DiagnosticValidationError("invalid_result_schema", "counts must be an object.")
        cleaned_counts: dict[str, int] = {}
        for key, val in counts.items():
            if not isinstance(key, str) or key not in APPROVED_EVENT_CODES:
                raise DiagnosticValidationError("invalid_event_code", f"Unknown event category {key!r}.")
            cnt = _strict_int(val, f"counts[{key}]")
            if cnt < 0:
                raise DiagnosticValidationError("invalid_result_schema", f"Negative count for {key!r}.")
            if cnt > 0:
                cleaned_counts[key] = cnt
        if "total_events" in raw_output:
            total_events = _strict_int(raw_output["total_events"], "total_events")
            if total_events != expected["total_events"]:
                raise DiagnosticValidationError("verification_mismatch", "Sandbox total_events mismatch.")
        if cleaned_counts != expected["counts"]:
            raise DiagnosticValidationError(
                "verification_mismatch",
                "Sandbox event_counts output did not match independent trusted recomputation.",
            )

    evidence_ids = raw_output.get("evidence_ids")
    if evidence_ids is not None:
        if not isinstance(evidence_ids, list) or not all(isinstance(i, str) and i in allowed_ids for i in evidence_ids):
            raise DiagnosticValidationError("unknown_evidence_id", "Sandbox output referenced unknown evidence_ids.")
        verified_eids = list(dict.fromkeys(evidence_ids))
    else:
        verified_eids = [ev["id"] for ev in valid_snapshot["events"]]

    return {**expected, "evidence_ids": verified_eids}


def reference_program(kind: str) -> str:
    """Deterministic Python template illustrating the contract expected from Nemotron proposals."""
    validate_kind(kind)
    if kind == "sustained_breach":
        return (
            "import json\n"
            "def diagnose(snapshot):\n"
            "    samples = snapshot['samples']\n"
            "    threshold = snapshot['threshold']\n"
            "    breaches = 0\n"
            "    longest = 0\n"
            "    best_start = None\n"
            "    best_end = None\n"
            "    cur = 0\n"
            "    start = 0\n"
            "    for idx, val in enumerate(samples):\n"
            "        if val > threshold:\n"
            "            breaches += 1\n"
            "            if cur == 0:\n"
            "                start = idx\n"
            "            cur += 1\n"
            "            if cur > longest:\n"
            "                longest = cur\n"
            "                best_start = start\n"
            "                best_end = idx\n"
            "        else:\n"
            "            cur = 0\n"
            "    return {\n"
            "        'kind': 'sustained_breach',\n"
            "        'breaches': breaches,\n"
            "        'longest_run': longest,\n"
            "        'start_index': best_start,\n"
            "        'end_index': best_end,\n"
            "        'evidence_ids': [e['id'] for e in snapshot['events']],\n"
            "    }\n"
        )
    return (
        "from collections import Counter\n"
        "def diagnose(snapshot):\n"
        "    counts = Counter(e['code'] for e in snapshot['events'])\n"
        "    return {\n"
        "        'kind': 'event_counts',\n"
        "        'total_events': len(snapshot['events']),\n"
        "        'counts': dict(sorted(counts.items())),\n"
        "        'evidence_ids': [e['id'] for e in snapshot['events']],\n"
        "    }\n"
    )


@dataclass(frozen=True)
class AuditRecord:
    investigation_id: str
    attempt: int
    attempt_id: str
    kind: str
    actor: str
    status: str
    reason_code: str
    input_digest: str
    source_digest: str
    runner_digest: str
    policy_version: str
    duration_ms: int
    overhead_ms: int
    cleanup_status: str
    verified_result: dict[str, Any] | None = None
    evidence_ids: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "investigation_id": self.investigation_id,
            "attempt": self.attempt,
            "attempt_id": self.attempt_id,
            "question": self.kind,
            "kind": self.kind,
            "actor": self.actor,
            "status": self.status,
            "reason_code": self.reason_code,
            "input_digest": self.input_digest,
            "source_digest": self.source_digest,
            "runner_digest": self.runner_digest,
            "policy_version": self.policy_version,
            "duration_ms": self.duration_ms,
            "overhead_ms": self.overhead_ms,
            "cleanup_status": self.cleanup_status,
            "evidence_ids": list(self.evidence_ids),
        }
        if self.verified_result is not None:
            payload["verified_result"] = self.verified_result
        return payload


def classify_chat_sandbox_intent(message: str) -> str | None:
    """Decide whether a user's chat question calls for gVisor sandbox execution."""
    text = (message or "").lower()
    if any(k in text for k in ("sustained", "consecutive", "longest run", "longest breach", "how long", "breach window", "streak")):
        return "sustained_breach"
    if any(k in text for k in ("event count", "category count", "categories", "breakdown", "count by", "how many timeout", "how many retry")):
        return "event_counts"
    if any(
        k in text
        for k in (
            "sandbox",
            "gvisor",
            "harness",
            "percentile",
            "p50",
            "p90",
            "p95",
            "p99",
            "median",
            "std",
            "stddev",
            "variance",
            "moving average",
            "rolling",
            "slope",
            "rate of change",
            "what if",
            "what-if",
            "sensitivity",
            "simulate threshold",
            "calculate",
            "compute",
            "distribution",
            "histogram",
            "z-score",
            "outlier",
        )
    ):
        return "explore_metrics"
    return None


def deterministic_attempt_id(investigation_id: str, attempt: int, input_digest: str) -> str:
    raw = f"{investigation_id}:{attempt}:{input_digest}".encode("utf-8")
    return f"sbx-{hashlib.sha256(raw).hexdigest()[:20]}"
