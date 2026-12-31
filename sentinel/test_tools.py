"""Unit tests for sentinel.tools WebAssembly-sandboxed sensor analysis."""

from __future__ import annotations

from fractions import Fraction
import itertools
import math
import struct
import unittest
from unittest import mock

from wasmtime import Config, Engine, Instance, Module, Store, WasmtimeError, wat2wasm

import sentinel.tools as tools
from sentinel.scenarios import SCENARIOS
from sentinel.tools import analyze, analyze_wasm


class TestAnalyzeComputation(unittest.TestCase):
    """Verify peak, mean, and strict breach counting computed inside WASM."""

    def test_basic_series_and_return_types(self) -> None:
        result = analyze([1.0, 2.0, 3.0, 4.0, 5.0], 3.0)
        self.assertIsInstance(result, dict)
        self.assertEqual(set(result.keys()), {"peak", "mean", "breaches"})
        self.assertIsInstance(result["peak"], float)
        self.assertIsInstance(result["mean"], float)
        self.assertIsInstance(result["breaches"], int)
        self.assertNotIsInstance(result["breaches"], bool)
        self.assertEqual(result["peak"], 5.0)
        self.assertEqual(result["mean"], 3.0)
        self.assertEqual(result["breaches"], 2)

    def test_single_element_strict_threshold(self) -> None:
        equal_result = analyze([42.5], 42.5)
        self.assertEqual(equal_result, {"peak": 42.5, "mean": 42.5, "breaches": 0})

        above_result = analyze([42.5], 42.4)
        self.assertEqual(above_result, {"peak": 42.5, "mean": 42.5, "breaches": 1})

    def test_strictly_above_threshold_boundary(self) -> None:
        result = analyze([10.0, 10.0, 10.000001, 9.999999], 10.0)
        self.assertAlmostEqual(result["peak"], 10.000001, places=12)
        self.assertAlmostEqual(result["mean"], 10.0, places=12)
        self.assertEqual(result["breaches"], 1)

    def test_all_negative_values(self) -> None:
        result = analyze([-10.0, -5.0, -20.0], -8.0)
        self.assertEqual(result["peak"], -5.0)
        self.assertAlmostEqual(result["mean"], -35.0 / 3.0, places=12)
        self.assertEqual(result["breaches"], 1)

    def test_mixed_numeric_types_and_iterables(self) -> None:
        list_result = analyze([1, 2.5, -3, Fraction(9, 2)], 2)
        self.assertEqual(list_result["peak"], 4.5)
        self.assertAlmostEqual(list_result["mean"], 1.25, places=12)
        self.assertEqual(list_result["breaches"], 2)

        tuple_result = analyze((1.5, 2.5, 3.5), 2.5)
        self.assertEqual(tuple_result, {"peak": 3.5, "mean": 2.5, "breaches": 1})

        gen_result = analyze((x * 0.5 for x in range(1, 5)), 1.0)
        self.assertEqual(gen_result, {"peak": 2.0, "mean": 1.25, "breaches": 2})

        range_result = analyze(range(1, 6), 0)
        self.assertEqual(range_result, {"peak": 5.0, "mean": 3.0, "breaches": 5})

    def test_zeros_and_signed_zero(self) -> None:
        result = analyze([-0.0, 0.0], 0.0)
        self.assertEqual(result["peak"], 0.0)
        self.assertEqual(result["mean"], 0.0)
        self.assertEqual(result["breaches"], 0)

    def test_compensated_summation_precision(self) -> None:
        result = analyze([1e16, 1.0, -1e16], 0.0)
        self.assertEqual(result["peak"], 1e16)
        self.assertAlmostEqual(result["mean"], 1.0 / 3.0, places=12)
        self.assertEqual(result["breaches"], 2)

    def test_large_values_avoid_sum_overflow(self) -> None:
        result = analyze([1e308, 1e308], 0.0)
        self.assertEqual(result["peak"], 1e308)
        self.assertTrue(math.isfinite(result["mean"]))
        self.assertTrue(math.isclose(result["mean"], 1e308, rel_tol=1e-12))
        self.assertEqual(result["breaches"], 2)

    def test_max_supported_series_length(self) -> None:
        n = tools.MAX_SERIES_LENGTH
        series = [float(i) for i in range(n)]
        result = analyze(series, 100.0)
        self.assertEqual(result["peak"], float(n - 1))
        self.assertAlmostEqual(result["mean"], (n - 1) / 2.0, places=9)
        self.assertEqual(result["breaches"], n - 101)


class TestAnalyzeValidation(unittest.TestCase):
    """Verify strict rejection of empty, non-finite, oversized, and ill-typed inputs."""

    def test_rejects_empty_series(self) -> None:
        for empty in ([], (), (x for x in ())):
            with self.subTest(empty=type(empty).__name__):
                with self.assertRaises(ValueError):
                    analyze(empty, 0.0)

    def test_rejects_nan_and_inf_in_series(self) -> None:
        bad_values = [float("nan"), float("inf"), float("-inf")]
        for bad in bad_values:
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    analyze([1.0, bad, 2.0], 0.0)

    def test_rejects_nan_and_inf_threshold(self) -> None:
        for bad in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(threshold=bad):
                with self.assertRaises(ValueError):
                    analyze([1.0, 2.0], bad)

    def test_rejects_overflowing_integers(self) -> None:
        with self.assertRaises(ValueError):
            analyze([10**400], 0.0)
        with self.assertRaises(ValueError):
            analyze([1.0], 10**400)

    def test_rejects_series_exceeding_memory_capacity(self) -> None:
        with self.assertRaises(ValueError):
            analyze([0.0] * (tools.MAX_SERIES_LENGTH + 1), 0.0)

        with self.assertRaises(ValueError):
            analyze(itertools.repeat(1.0), 0.0)

    def test_rejects_booleans_and_non_numeric_elements(self) -> None:
        bad_elements = [True, False, None, "1.5", 1 + 2j, object()]
        for bad in bad_elements:
            with self.subTest(element=bad):
                with self.assertRaises(TypeError):
                    analyze([1.0, bad], 0.0)

    def test_rejects_invalid_threshold_types(self) -> None:
        for bad in (True, False, None, "0.0", 1 + 2j, [0.0]):
            with self.subTest(threshold=bad):
                with self.assertRaises(TypeError):
                    analyze([1.0, 2.0], bad)  # type: ignore[arg-type]

    def test_rejects_invalid_series_containers(self) -> None:
        bad_containers = [
            None,
            42,
            3.14,
            True,
            "123",
            b"123",
            bytearray(b"123"),
            memoryview(b"123"),
            {"a": 1.0, "b": 2.0},
            {1.0, 2.0},
            frozenset({1.0, 2.0}),
        ]
        for container in bad_containers:
            with self.subTest(container=type(container).__name__):
                with self.assertRaises(TypeError):
                    analyze(container, 0.0)  # type: ignore[arg-type]


class TestWasmSandbox(unittest.TestCase):
    """Verify WASM isolation, no-import/no-WASI guarantees, memory cap, and fuel budget."""

    def _instantiate_direct(self, fuel: int = tools.FUEL_BUDGET):
        config = Config()
        config.consume_fuel = True
        engine = Engine(config)
        store = Store(engine)
        if hasattr(store, "set_fuel"):
            store.set_fuel(fuel)
        else:
            store.add_fuel(fuel)
        module = Module(engine, wat2wasm(tools.WAT_SOURCE))
        instance = Instance(store, module, [])
        return store, module, instance

    def test_no_imports_and_no_wasi(self) -> None:
        _, module, _ = self._instantiate_direct()
        self.assertEqual(list(module.imports), [])
        lower_wat = tools.WAT_SOURCE.lower()
        self.assertNotIn("(import", lower_wat)
        self.assertNotIn("wasi", lower_wat)

    def test_fixed_capped_memory_cannot_grow(self) -> None:
        store, _, instance = self._instantiate_direct()
        memory = instance.exports(store)["memory"]
        self.assertEqual(memory.size(store), tools.MAX_MEMORY_PAGES)
        self.assertEqual(memory.data_len(store), tools.MAX_MEMORY_BYTES)
        with self.assertRaises(WasmtimeError):
            memory.grow(store, 1)

    def test_fresh_sandbox_per_call(self) -> None:
        created_stores: list[Store] = []
        created_instances: list[Instance] = []
        orig_store = tools.Store
        orig_instance = tools.Instance

        def spy_store(*args, **kwargs):
            s = orig_store(*args, **kwargs)
            created_stores.append(s)
            return s

        def spy_instance(*args, **kwargs):
            inst = orig_instance(*args, **kwargs)
            created_instances.append(inst)
            return inst

        with (
            mock.patch.object(tools, "Store", side_effect=spy_store),
            mock.patch.object(tools, "Instance", side_effect=spy_instance),
        ):
            r1 = analyze_wasm([1.0, 2.0, 3.0], 1.5)
            r2 = analyze_wasm([10.0, 20.0], 15.0)

        self.assertEqual(len(created_stores), 2)
        self.assertIsNot(created_stores[0], created_stores[1])
        self.assertEqual(len(created_instances), 2)
        self.assertIsNot(created_instances[0], created_instances[1])
        self.assertEqual(r1, {"peak": 3.0, "mean": 2.0, "breaches": 2})
        self.assertEqual(r2, {"peak": 20.0, "mean": 15.0, "breaches": 1})

    def test_fuel_budget_enforced(self) -> None:
        with mock.patch.object(tools, "FUEL_BUDGET", 5):
            with self.assertRaises(RuntimeError):
                analyze_wasm([1.0, 2.0, 3.0, 4.0, 5.0], 2.0)

    def test_trusted_python_uses_zero_wasm_sandboxes(self) -> None:
        with mock.patch.object(tools, "_execute_in_fresh_sandbox") as spy:
            result = analyze([40.0, 85.0, 95.0, 80.0, 91.0], 80.0)
        spy.assert_not_called()
        self.assertEqual(result["peak"], 95.0)
        self.assertEqual(result["breaches"], 3)
        self.assertAlmostEqual(result["mean"], 78.2, places=12)

    def test_golden_boundary_and_extreme_parity_against_wasm(self) -> None:
        cases = [
            ("spec_sustained", [40.0, 85.0, 95.0, 80.0, 91.0], 80.0),
            ("single_eq", [42.5], 42.5),
            ("strict_boundary", [10.0, 10.0, 10.000001, 9.999999], 10.0),
            ("all_negative", [-10.0, -5.0, -20.0], -8.0),
            ("signed_zero", [-0.0, 0.0], 0.0),
            ("neumaier_cancellation", [1e16, 1.0, -1e16], 0.0),
            ("extreme_overflow", [1e308, 1e308], 0.0),
            ("extreme_subnormal", [1e-308, 2e-308, 3e-308], 1.5e-308),
            ("max_len", [float(i) for i in range(tools.MAX_SERIES_LENGTH)], 100.0),
        ]
        for sc in SCENARIOS:
            cases.append((f"scenario_{sc['id']}", sc["series"], sc["threshold"]))
        for name, series, threshold in cases:
            with self.subTest(case=name):
                py_res = analyze(series, threshold)
                wasm_res = analyze_wasm(series, threshold)
                self.assertEqual(py_res["peak"], wasm_res["peak"])
                self.assertEqual(py_res["breaches"], wasm_res["breaches"])
                self.assertTrue(
                    math.isclose(py_res["mean"], wasm_res["mean"], rel_tol=1e-12, abs_tol=1e-12),
                    f"{py_res['mean']} != {wasm_res['mean']}",
                )

    def test_real_math_executes_directly_inside_wasm(self) -> None:
        store, _, instance = self._instantiate_direct()
        exports = instance.exports(store)
        memory = exports["memory"]
        wasm_analyze = exports["analyze"]

        series = [2.5, 7.5, 5.0, 10.0]
        memory.write(store, struct.pack("<4d", *series), tools.INPUT_OFFSET)
        status = wasm_analyze(store, tools.INPUT_OFFSET, 4, 5.0, tools.OUTPUT_OFFSET)
        self.assertEqual(status, 0)

        raw = memory.read(store, tools.OUTPUT_OFFSET, tools.OUTPUT_OFFSET + 20)
        peak, mean, breaches = struct.unpack("<ddi", raw)
        self.assertEqual(peak, 10.0)
        self.assertEqual(mean, 6.25)
        self.assertEqual(breaches, 2)

    def test_wasm_guest_defense_in_depth_validation(self) -> None:
        store, _, instance = self._instantiate_direct()
        exports = instance.exports(store)
        memory = exports["memory"]
        wasm_analyze = exports["analyze"]

        # Invalid count = 0
        self.assertEqual(
            wasm_analyze(store, tools.INPUT_OFFSET, 0, 1.0, tools.OUTPUT_OFFSET), 1
        )
        # Invalid count > max
        self.assertEqual(
            wasm_analyze(
                store, tools.INPUT_OFFSET, tools.MAX_SERIES_LENGTH + 1, 1.0, tools.OUTPUT_OFFSET
            ),
            1,
        )
        # Non-finite threshold
        memory.write(store, struct.pack("<1d", 1.0), tools.INPUT_OFFSET)
        self.assertEqual(
            wasm_analyze(store, tools.INPUT_OFFSET, 1, float("nan"), tools.OUTPUT_OFFSET), 2
        )
        # Non-finite element in guest memory
        memory.write(store, struct.pack("<2d", 1.0, float("inf")), tools.INPUT_OFFSET)
        self.assertEqual(
            wasm_analyze(store, tools.INPUT_OFFSET, 2, 0.0, tools.OUTPUT_OFFSET), 2
        )


if __name__ == "__main__":
    unittest.main()
