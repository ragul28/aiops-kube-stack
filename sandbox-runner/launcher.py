#!/usr/bin/env python3
"""Fixed one-shot sandbox launcher for SentinelOps isolated diagnostics.

Reads immutable inputs from /input/program.py and /input/snapshot.json, executes the
proposed diagnose(snapshot) function in a resource-limited child interpreter with
stderr discarded, and writes a single <= 2 KiB JSON message to /dev/termination-log.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import resource
import subprocess
import sys
import time

MAX_SOURCE_BYTES = 8 * 1024
MAX_SNAPSHOT_BYTES = 64 * 1024
MAX_RESULT_BYTES = 2 * 1024
DEFAULT_TIMEOUT_SECONDS = 15
MEMORY_LIMIT_BYTES = 512 * 1024 * 1024
SCRATCH_LIMIT_BYTES = 32 * 1024 * 1024
MAX_OPEN_FILES = 32

_CHILD_HARNESS = r"""
import importlib.util
import json
import math
import sys

def _reject_non_finite(obj):
    if isinstance(obj, float):
        if not math.isfinite(obj):
            raise ValueError("non_finite")
    elif isinstance(obj, dict):
        for v in obj.values():
            _reject_non_finite(v)
    elif isinstance(obj, list):
        for v in obj:
            _reject_non_finite(v)

program_path, snapshot_path = sys.argv[1], sys.argv[2]
with open(snapshot_path, "r", encoding="utf-8") as fh:
    snapshot = json.load(fh)

spec = importlib.util.spec_from_file_location("diagnostic_program", program_path)
if spec is None or spec.loader is None:
    raise RuntimeError("load_failed")
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
fn = getattr(module, "diagnose", None)
if not callable(fn):
    raise RuntimeError("missing_diagnose_fn")
result = fn(snapshot)
if not isinstance(result, dict):
    raise TypeError("result_not_object")
_reject_non_finite(result)
sys.stdout.write(json.dumps(result, ensure_ascii=False, allow_nan=False, sort_keys=True, separators=(",", ":")))
sys.stdout.flush()
"""


def _write_termination(path: Path, payload: dict) -> None:
    encoded = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")
    if len(encoded) > MAX_RESULT_BYTES:
        encoded = json.dumps({"ok": False, "reason_code": "result_oversized"}).encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(encoded)


def _apply_child_limits(timeout_seconds: int) -> None:
    cpu_limit = max(1, int(timeout_seconds))
    try:
        resource.setrlimit(resource.RLIMIT_CPU, (cpu_limit, cpu_limit))
    except (OSError, ValueError):
        pass
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (SCRATCH_LIMIT_BYTES, SCRATCH_LIMIT_BYTES))
    except (OSError, ValueError):
        pass
    try:
        resource.setrlimit(resource.RLIMIT_NOFILE, (MAX_OPEN_FILES, MAX_OPEN_FILES))
    except (OSError, ValueError):
        pass
    if sys.platform.startswith("linux"):
        try:
            resource.setrlimit(resource.RLIMIT_AS, (MEMORY_LIMIT_BYTES, MEMORY_LIMIT_BYTES))
        except (OSError, ValueError):
            pass


def run_launcher(
    input_dir: Path | None = None,
    termination_log: Path | None = None,
    timeout_seconds: int | None = None,
) -> int:
    in_dir = input_dir or Path(os.getenv("SANDBOX_INPUT_DIR", "/input"))
    term_path = termination_log or Path(os.getenv("TERMINATION_LOG_PATH", "/dev/termination-log"))
    timeout = timeout_seconds if timeout_seconds is not None else int(os.getenv("SANDBOX_TIMEOUT_SECONDS", str(DEFAULT_TIMEOUT_SECONDS)))
    timeout = max(1, min(timeout, DEFAULT_TIMEOUT_SECONDS))

    program_path = in_dir / "program.py"
    snapshot_path = in_dir / "snapshot.json"

    try:
        prog_bytes = program_path.read_bytes()
        snap_bytes = snapshot_path.read_bytes()
    except OSError:
        _write_termination(term_path, {"ok": False, "reason_code": "missing_input"})
        return 1

    if not prog_bytes or len(prog_bytes) > MAX_SOURCE_BYTES:
        _write_termination(term_path, {"ok": False, "reason_code": "source_oversized"})
        return 1
    if not snap_bytes or len(snap_bytes) > MAX_SNAPSHOT_BYTES:
        _write_termination(term_path, {"ok": False, "reason_code": "snapshot_oversized"})
        return 1

    env = {
        "PATH": "/usr/bin:/bin",
        "TMPDIR": "/tmp",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONNOUSERSITE": "1",
        "PYTHONUTF8": "1",
    }

    started = time.monotonic()
    try:
        completed = subprocess.run(
            [sys.executable, "-I", "-B", "-c", _CHILD_HARNESS, str(program_path), str(snapshot_path)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=env,
            cwd="/tmp",
            timeout=timeout,
            check=False,
            preexec_fn=lambda: _apply_child_limits(timeout),
        )
    except subprocess.TimeoutExpired:
        elapsed_ms = int((time.monotonic() - started) * 1000)
        _write_termination(term_path, {"ok": False, "reason_code": "execution_timeout", "duration_ms": elapsed_ms})
        return 124

    elapsed_ms = int((time.monotonic() - started) * 1000)
    if completed.returncode != 0:
        timed_out = completed.returncode in (-24, 152) or (
            completed.returncode in (-9, 137) and elapsed_ms >= max(500, (timeout * 1000) - 500)
        )
        reason = "execution_timeout" if timed_out else "execution_error"
        _write_termination(term_path, {"ok": False, "reason_code": reason, "duration_ms": elapsed_ms})
        return 124 if timed_out else 1

    raw_stdout = completed.stdout
    if len(raw_stdout) > MAX_RESULT_BYTES:
        _write_termination(term_path, {"ok": False, "reason_code": "result_oversized", "duration_ms": elapsed_ms})
        return 1

    try:
        parsed = json.loads(raw_stdout.decode("utf-8"))
    except Exception:
        _write_termination(term_path, {"ok": False, "reason_code": "invalid_result_json", "duration_ms": elapsed_ms})
        return 1

    if not isinstance(parsed, dict):
        _write_termination(term_path, {"ok": False, "reason_code": "invalid_result_schema", "duration_ms": elapsed_ms})
        return 1

    envelope = {"ok": True, "duration_ms": elapsed_ms, "result": parsed}
    if len(json.dumps(envelope, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode("utf-8")) > MAX_RESULT_BYTES:
        _write_termination(term_path, {"ok": False, "reason_code": "result_oversized", "duration_ms": elapsed_ms})
        return 1

    _write_termination(term_path, envelope)
    return 0


if __name__ == "__main__":
    raise SystemExit(run_launcher())
