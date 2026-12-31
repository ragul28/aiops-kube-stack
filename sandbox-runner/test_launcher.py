"""Unit tests for the fixed one-shot sandbox runner launcher."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import tempfile
import unittest

LAUNCHER_PATH = Path(__file__).with_name("launcher.py")
_spec = importlib.util.spec_from_file_location("sandbox_launcher", LAUNCHER_PATH)
assert _spec and _spec.loader
launcher = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(launcher)


class LauncherTests(unittest.TestCase):
    def _run(self, program: str, snapshot: dict, timeout: int = 5) -> tuple[int, dict]:
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            in_dir = base / "input"
            in_dir.mkdir()
            (in_dir / "program.py").write_text(program, encoding="utf-8")
            (in_dir / "snapshot.json").write_text(json.dumps(snapshot), encoding="utf-8")
            term = base / "termination-log"
            code = launcher.run_launcher(in_dir, term, timeout_seconds=timeout)
            return code, json.loads(term.read_text(encoding="utf-8"))

    def test_valid_sustained_breach_program(self) -> None:
        program = (
            "def diagnose(s):\n"
            "    samples, th = s['samples'], s['threshold']\n"
            "    b = l = cur = st = 0\n"
            "    bs = be = None\n"
            "    for i, v in enumerate(samples):\n"
            "        if v > th:\n"
            "            b += 1\n"
            "            if cur == 0: st = i\n"
            "            cur += 1\n"
            "            if cur > l: l, bs, be = cur, st, i\n"
            "        else:\n"
            "            cur = 0\n"
            "    return {'kind': 'sustained_breach', 'breaches': b, 'longest_run': l, 'start_index': bs, 'end_index': be}\n"
        )
        code, msg = self._run(program, {"samples": [40, 85, 95, 80, 91], "threshold": 80, "events": []})
        self.assertEqual(code, 0)
        self.assertTrue(msg["ok"])
        self.assertEqual(msg["result"], {"kind": "sustained_breach", "breaches": 3, "longest_run": 2, "start_index": 1, "end_index": 2})

    def test_timeout_terminated_cleanly(self) -> None:
        code, msg = self._run("def diagnose(s):\n    while True: pass\n", {"samples": [1], "threshold": 0, "events": []}, timeout=1)
        self.assertNotEqual(code, 0)
        self.assertFalse(msg["ok"])
        self.assertEqual(msg["reason_code"], "execution_timeout")

    def test_oversized_output_rejected(self) -> None:
        code, msg = self._run("def diagnose(s): return {'blob': 'x' * 5000}\n", {"samples": [1], "threshold": 0, "events": []})
        self.assertNotEqual(code, 0)
        self.assertFalse(msg["ok"])
        self.assertEqual(msg["reason_code"], "result_oversized")

    def test_stderr_and_traceback_never_leaked(self) -> None:
        program = "import sys\ndef diagnose(s):\n    sys.stderr.write('SECRET_STDERR_LEAK')\n    raise RuntimeError('SECRET_EXC_LEAK')\n"
        code, msg = self._run(program, {"samples": [1], "threshold": 0, "events": []})
        self.assertNotEqual(code, 0)
        self.assertFalse(msg["ok"])
        dumped = json.dumps(msg)
        self.assertNotIn("SECRET_STDERR_LEAK", dumped)
        self.assertNotIn("SECRET_EXC_LEAK", dumped)
        self.assertEqual(msg["reason_code"], "execution_error")


if __name__ == "__main__":
    unittest.main()
