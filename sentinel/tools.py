"""Sandboxed sensor series analysis backed by an embedded WebAssembly module."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sized
import math
import numbers
import struct

from wasmtime import (
    Config,
    Engine,
    Instance,
    Module,
    Store,
    Trap,
    WasmtimeError,
    wat2wasm,
)

MAX_MEMORY_PAGES = 1
WASM_PAGE_SIZE = 65_536
MAX_MEMORY_BYTES = MAX_MEMORY_PAGES * WASM_PAGE_SIZE

OUTPUT_OFFSET = 0
OUTPUT_STRUCT_FMT = "<ddi"
OUTPUT_STRUCT_SIZE = struct.calcsize(OUTPUT_STRUCT_FMT)

INPUT_OFFSET = 32
ELEMENT_SIZE = 8
MAX_SERIES_LENGTH = (MAX_MEMORY_BYTES - INPUT_OFFSET) // ELEMENT_SIZE

FUEL_BUDGET = 1_000_000

WAT_SOURCE = """
(module
  ;; Fixed 1-page (64 KiB) linear memory: min=1, max=1 (non-growable).
  ;; Layout:
  ;;   0..7   : f64 peak (output)
  ;;   8..15  : f64 mean (output)
  ;;   16..19 : i32 breaches (output)
  ;;   32..   : f64[count] input series (up to 8188 elements)
  (memory (export "memory") 1 1)

  ;; analyze(ptr: i32, count: i32, threshold: f64, out_ptr: i32) -> i32
  ;; Status codes:
  ;;   0 = success
  ;;   1 = invalid count or memory bounds
  ;;   2 = non-finite threshold or series element (NaN / +/-Inf)
  (func (export "analyze")
    (param $ptr i32)
    (param $count i32)
    (param $threshold f64)
    (param $out_ptr i32)
    (result i32)

    (local $addr i32)
    (local $end i32)
    (local $val f64)
    (local $peak f64)
    (local $sum f64)
    (local $comp f64)
    (local $t f64)
    (local $mean f64)
    (local $count_f64 f64)
    (local $breaches i32)

    ;; Validate count in [1, 8188]
    (if (i32.le_s (local.get $count) (i32.const 0))
      (then (return (i32.const 1)))
    )
    (if (i32.gt_u (local.get $count) (i32.const 8188))
      (then (return (i32.const 1)))
    )

    ;; Validate output region [out_ptr, out_ptr + 20) within 65536 bytes
    (if (i32.gt_u (local.get $out_ptr) (i32.const 65516))
      (then (return (i32.const 1)))
    )

    ;; Validate input region [ptr, ptr + count * 8) within [32, 65536]
    (if (i32.lt_u (local.get $ptr) (i32.const 32))
      (then (return (i32.const 1)))
    )
    (local.set $end
      (i32.add (local.get $ptr) (i32.shl (local.get $count) (i32.const 3)))
    )
    (if (i32.lt_u (local.get $end) (local.get $ptr))
      (then (return (i32.const 1)))
    )
    (if (i32.gt_u (local.get $end) (i32.const 65536))
      (then (return (i32.const 1)))
    )

    ;; Validate threshold is finite: (x - x) != 0.0 iff x is NaN or +/-Inf
    (if (f64.ne (f64.sub (local.get $threshold) (local.get $threshold)) (f64.const 0.0))
      (then (return (i32.const 2)))
    )

    ;; Load and validate first element to initialize accumulators
    (local.set $val (f64.load (local.get $ptr)))
    (if (f64.ne (f64.sub (local.get $val) (local.get $val)) (f64.const 0.0))
      (then (return (i32.const 2)))
    )

    (local.set $peak (local.get $val))
    (local.set $sum (local.get $val))
    (local.set $comp (f64.const 0.0))
    (local.set $breaches (f64.gt (local.get $val) (local.get $threshold)))
    (local.set $addr (i32.add (local.get $ptr) (i32.const 8)))

    ;; Process remaining elements when count > 1
    (if (i32.lt_u (local.get $addr) (local.get $end))
      (then
        (loop $loop
          (local.set $val (f64.load (local.get $addr)))

          ;; Reject non-finite elements inside guest
          (if (f64.ne (f64.sub (local.get $val) (local.get $val)) (f64.const 0.0))
            (then (return (i32.const 2)))
          )

          ;; Peak = max(peak, val)
          (local.set $peak (f64.max (local.get $peak) (local.get $val)))

          ;; Neumaier compensated summation for numerical stability
          (local.set $t (f64.add (local.get $sum) (local.get $val)))
          (if (f64.ge (f64.abs (local.get $sum)) (f64.abs (local.get $val)))
            (then
              (local.set $comp
                (f64.add
                  (local.get $comp)
                  (f64.add (f64.sub (local.get $sum) (local.get $t)) (local.get $val))
                )
              )
            )
            (else
              (local.set $comp
                (f64.add
                  (local.get $comp)
                  (f64.add (f64.sub (local.get $val) (local.get $t)) (local.get $sum))
                )
              )
            )
          )
          (local.set $sum (local.get $t))

          ;; Count strictly above threshold (val > threshold)
          (local.set $breaches
            (i32.add
              (local.get $breaches)
              (f64.gt (local.get $val) (local.get $threshold))
            )
          )

          (local.set $addr (i32.add (local.get $addr) (i32.const 8)))
          (br_if $loop (i32.lt_u (local.get $addr) (local.get $end)))
        )
      )
    )

    ;; Compute mean = (sum + comp) / count
    (local.set $count_f64 (f64.convert_i32_u (local.get $count)))
    (local.set $mean
      (f64.div (f64.add (local.get $sum) (local.get $comp)) (local.get $count_f64))
    )

    ;; Fallback to pre-scaled summation if intermediate sum overflowed
    (if (f64.ne (f64.sub (local.get $mean) (local.get $mean)) (f64.const 0.0))
      (then
        (local.set $sum (f64.const 0.0))
        (local.set $comp (f64.const 0.0))
        (local.set $addr (local.get $ptr))
        (loop $scaled_loop
          (local.set $val (f64.div (f64.load (local.get $addr)) (local.get $count_f64)))
          (local.set $t (f64.add (local.get $sum) (local.get $val)))
          (if (f64.ge (f64.abs (local.get $sum)) (f64.abs (local.get $val)))
            (then
              (local.set $comp
                (f64.add
                  (local.get $comp)
                  (f64.add (f64.sub (local.get $sum) (local.get $t)) (local.get $val))
                )
              )
            )
            (else
              (local.set $comp
                (f64.add
                  (local.get $comp)
                  (f64.add (f64.sub (local.get $val) (local.get $t)) (local.get $sum))
                )
              )
            )
          )
          (local.set $sum (local.get $t))
          (local.set $addr (i32.add (local.get $addr) (i32.const 8)))
          (br_if $scaled_loop (i32.lt_u (local.get $addr) (local.get $end)))
        )
        (local.set $mean (f64.add (local.get $sum) (local.get $comp)))
      )
    )

    ;; Store results at out_ptr: peak (f64), mean (f64), breaches (i32)
    (f64.store offset=0 (local.get $out_ptr) (local.get $peak))
    (f64.store offset=8 (local.get $out_ptr) (local.get $mean))
    (i32.store offset=16 (local.get $out_ptr) (local.get $breaches))

    (i32.const 0)
  )
)
"""

__all__ = [
    "FUEL_BUDGET",
    "INPUT_OFFSET",
    "MAX_MEMORY_BYTES",
    "MAX_MEMORY_PAGES",
    "MAX_SERIES_LENGTH",
    "OUTPUT_OFFSET",
    "WAT_SOURCE",
    "analyze",
    "analyze_python",
    "analyze_wasm",
]


def _validate_number(value: object, name: str) -> float:
    """Validate that a value is a finite real number (excluding booleans)."""
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError(f"{name} must be a real number, got {type(value).__name__}")
    try:
        num = float(value)
    except OverflowError as exc:
        raise ValueError(f"{name} overflows IEEE-754 float64") from exc
    if not math.isfinite(num):
        raise ValueError(f"{name} must be finite, got {value!r}")
    return num


def _validate_series(series: object) -> list[float]:
    """Validate an ordered iterable of finite real numbers within capacity."""
    if isinstance(series, (str, bytes, bytearray, memoryview, Mapping, set, frozenset)):
        raise TypeError(
            f"series must be an ordered iterable of real numbers, got {type(series).__name__}"
        )
    if not isinstance(series, Iterable):
        raise TypeError(
            f"series must be an iterable of real numbers, got {type(series).__name__}"
        )
    if isinstance(series, Sized):
        length = len(series)
        if length == 0:
            raise ValueError("series must not be empty")
        if length > MAX_SERIES_LENGTH:
            raise ValueError(
                f"series length {length} exceeds maximum supported capacity of {MAX_SERIES_LENGTH}"
            )

    values: list[float] = []
    for idx, item in enumerate(series):
        if idx >= MAX_SERIES_LENGTH:
            raise ValueError(
                f"series length exceeds maximum supported capacity of {MAX_SERIES_LENGTH}"
            )
        values.append(_validate_number(item, f"series[{idx}]"))

    if not values:
        raise ValueError("series must not be empty")
    return values


def _execute_in_fresh_sandbox(
    values: list[float],
    threshold: float,
    fuel_budget: int,
) -> dict[str, float | int]:
    """Instantiate a brand-new WASM sandbox and run the embedded analysis kernel."""
    if isinstance(fuel_budget, bool) or not isinstance(fuel_budget, int) or fuel_budget <= 0:
        raise ValueError("fuel_budget must be a positive integer")

    config = Config()
    config.consume_fuel = True

    engine = Engine(config)
    store = Store(engine)
    if hasattr(store, "set_limits"):
        store.set_limits(
            memory_size=MAX_MEMORY_BYTES,
            table_elements=0,
            instances=1,
            tables=0,
            memories=1,
        )
    if hasattr(store, "set_fuel"):
        store.set_fuel(fuel_budget)
    else:
        store.add_fuel(fuel_budget)

    wasm_bytes = wat2wasm(WAT_SOURCE)
    module = Module(engine, wasm_bytes)
    if list(module.imports):
        raise RuntimeError("WASM module must not declare any imports")

    instance = Instance(store, module, [])
    exports = instance.exports(store)
    memory = exports["memory"]
    analyze_fn = exports["analyze"]

    if memory.size(store) != MAX_MEMORY_PAGES or memory.data_len(store) != MAX_MEMORY_BYTES:
        raise RuntimeError("WASM memory size does not match fixed 1-page cap")

    count = len(values)
    payload = struct.pack(f"<{count}d", *values)
    memory.write(store, payload, INPUT_OFFSET)

    try:
        status = analyze_fn(store, INPUT_OFFSET, count, threshold, OUTPUT_OFFSET)
    except (Trap, WasmtimeError) as exc:
        raise RuntimeError(f"WASM sandbox execution failed: {exc}") from exc

    if status == 1:
        raise ValueError("WASM rejected invalid series length or memory bounds")
    if status == 2:
        raise ValueError("WASM rejected non-finite input value")
    if status != 0:
        raise RuntimeError(f"WASM returned unexpected status code: {status}")

    raw_output = memory.read(store, OUTPUT_OFFSET, OUTPUT_OFFSET + OUTPUT_STRUCT_SIZE)
    peak, mean, breaches = struct.unpack(OUTPUT_STRUCT_FMT, raw_output)

    if not (math.isfinite(peak) and math.isfinite(mean)):
        raise RuntimeError("WASM produced non-finite statistical output")
    if breaches < 0 or breaches > count:
        raise RuntimeError("WASM produced out-of-range breach count")

    return {
        "peak": float(peak),
        "mean": float(mean),
        "breaches": int(breaches),
    }


def _neumaier_sum(values: Iterable[float]) -> float:
    total = 0.0
    comp = 0.0
    for val in values:
        t = total + val
        if abs(total) >= abs(val):
            comp += (total - t) + val
        else:
            comp += (val - t) + total
        total = t
    return total + comp


def analyze_python(series: Iterable[float], threshold: float) -> dict[str, float | int]:
    """Pure trusted Python analyzer matching legacy WASM semantics exactly."""
    validated_threshold = _validate_number(threshold, "threshold")
    values = _validate_series(series)
    count = len(values)
    peak = max(values)
    breaches = sum(1 for val in values if val > validated_threshold)
    mean = _neumaier_sum(values) / float(count)
    if not math.isfinite(mean):
        mean = _neumaier_sum(val / float(count) for val in values)
    if not (math.isfinite(peak) and math.isfinite(mean)):
        raise RuntimeError("Analyzer produced non-finite statistical output")
    return {
        "peak": float(peak),
        "mean": float(mean),
        "breaches": int(breaches),
    }


def analyze_wasm(series: Iterable[float], threshold: float) -> dict[str, float | int]:
    """Legacy WebAssembly analyzer retained for parity regression testing."""
    validated_threshold = _validate_number(threshold, "threshold")
    validated_series = _validate_series(series)
    return _execute_in_fresh_sandbox(
        validated_series,
        validated_threshold,
        fuel_budget=FUEL_BUDGET,
    )


def analyze(series: Iterable[float], threshold: float) -> dict[str, float | int]:
    """Analyze a sensor series in trusted Python (starts zero sandbox pods).

    Args:
        series: Non-empty ordered iterable of finite real numbers.
        threshold: Finite real threshold; breaches count values strictly above it.

    Returns:
        Dictionary with keys ``"peak"`` (float), ``"mean"`` (float), and
        ``"breaches"`` (int).
    """
    return analyze_python(series, threshold)
