#!/usr/bin/env python3
"""Issue #631: run and validate the Metal CFR+/DCFR update probe.

The C probe (`pe-metal-cfr-bench`) compares batched CFR+ and DCFR updates and
frozen regret-matching policies across CPU FP64, NEON, CPU parallel and Metal
(per-dispatch and persistent-buffer contexts) on identical inputs. This driver
validates the `pe-metal-cfr-bench/v1` document, optionally runs a quick check
for CTest, adds host/build metadata, computes crossover and decision summaries,
and writes the published JSON artifact.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import platform
import subprocess
import sys
from pathlib import Path
from typing import Any

SCHEMA = "pe-metal-cfr-bench/v1"
ISSUE = 631
MODES = {"cfr_plus", "dcfr"}
BACKENDS = {
    "cpu_ref_fp64",
    "cpu_ref_neon",
    "cpu_par_4",
    "metal_transient",
    "metal_persistent",
}
REQUIRED_UNSUPPORTED = {
    "policy=exponential",
    "regret=legacy_exp",
    "regret=linear",
    "regret=predictive_plus",
    "regret=predictive_discounted_plus",
    "regret=wop",
    "regret=vad",
    "averaging=importance",
}
ERROR_TOLERANCE = 1.0e-3
STRATEGY_TOLERANCE = 2.0e-4


class ProbeValidationError(RuntimeError):
    pass


def require(condition: bool, message: str) -> None:
    if not condition:
        raise ProbeValidationError(message)


def finite_number(value: Any, label: str) -> float:
    require(isinstance(value, (int, float)) and not isinstance(value, bool),
            f"{label} is not a number")
    number = float(value)
    require(math.isfinite(number), f"{label} is not finite: {value!r}")
    return number


def nonnegative(value: Any, label: str) -> float:
    number = finite_number(value, label)
    require(number >= 0.0, f"{label} is negative: {number!r}")
    return number


def validate_backend(backend: Any, label: str, iterations: int,
                     expect_metal: bool) -> None:
    require(isinstance(backend, dict), f"{label} is not an object")
    name = backend.get("name")
    require(name in BACKENDS, f"{label}: unknown backend {name!r}")
    require(isinstance(backend.get("available"), bool),
            f"{label}: available is not a bool")
    require(isinstance(backend.get("reason"), str),
            f"{label}: reason is not a string")
    require(backend.get("precision") == "f32-strategy+f64-updates"
            or (expect_metal and backend.get("precision") ==
                "f32-strategy+f32-updates"),
            f"{label}: unexpected precision {backend.get('precision')!r}")
    if not backend["available"]:
        require(backend["reason"] != "", f"{label}: unavailable without reason")
        return
    nonnegative(backend.get("create_seconds"), f"{label}.create_seconds")
    nonnegative(backend.get("warmup_seconds"), f"{label}.warmup_seconds")
    median = nonnegative(backend.get("median_update_seconds"),
                         f"{label}.median_update_seconds")
    total = nonnegative(backend.get("total_update_seconds"),
                        f"{label}.total_update_seconds")
    timed = nonnegative(backend.get("timed_update_seconds"),
                        f"{label}.timed_update_seconds")
    require(median <= total + 1.0e-12, f"{label}: median exceeds total")
    require(timed <= total + 1.0e-12, f"{label}: timed exceeds total")
    nonnegative(backend.get("strategy_seconds"), f"{label}.strategy_seconds")
    require(backend.get("host_storage_bytes", 0) > 0,
            f"{label}: host_storage_bytes missing")
    regret_error = nonnegative(backend.get("max_abs_regret_error"),
                               f"{label}.max_abs_regret_error")
    average_error = nonnegative(backend.get("max_abs_average_error"),
                                f"{label}.max_abs_average_error")
    strategy_error = nonnegative(backend.get("max_abs_strategy_error"),
                                 f"{label}.max_abs_strategy_error")
    require(regret_error <= ERROR_TOLERANCE,
            f"{label}: regret error {regret_error} exceeds tolerance")
    require(average_error <= ERROR_TOLERANCE,
            f"{label}: average error {average_error} exceeds tolerance")
    require(strategy_error <= STRATEGY_TOLERANCE,
            f"{label}: strategy error {strategy_error} exceeds tolerance")
    if not expect_metal:
        require("metrics" not in backend, f"{label}: CPU backend has metrics")
        return
    require("device" in backend and isinstance(backend["device"], dict),
            f"{label}: missing Metal device block")
    require("metrics" in backend and isinstance(backend["metrics"], dict),
            f"{label}: missing Metal metrics block")
    device = backend["device"]
    require(isinstance(device.get("name"), str) and device["name"] != "",
            f"{label}: device name missing")
    require(isinstance(device.get("os_version"), str),
            f"{label}: device os_version missing")
    require(isinstance(device.get("unified_memory"), bool),
            f"{label}: device unified_memory missing")
    require(device.get("storage_precision_bits") == 32 and
            device.get("arithmetic_precision_bits") == 32,
            f"{label}: Metal precision must be declared 32-bit")
    require(device.get("native_fp64_supported") is False,
            f"{label}: Metal must not advertise native FP64")
    nonnegative(device.get("page_size"), f"{label}.device.page_size")
    require(device.get("page_size", 0) > 0, f"{label}: page_size is zero")
    require(nonnegative(device.get("compilation_seconds"),
                        f"{label}.device.compilation_seconds") > 0.0,
            f"{label}: compilation time not recorded")
    metrics = backend["metrics"]
    require(metrics.get("failed_dispatches") == 0,
            f"{label}: failed Metal dispatches")
    require(metrics.get("fallback_dispatches") == 0,
            f"{label}: unexpected duplicate fallback on SoA workload")
    expected_dispatches = iterations - 1
    require(metrics.get("dispatches") == expected_dispatches,
            f"{label}: {metrics.get('dispatches')} dispatches, expected "
            f"{expected_dispatches}")
    require(metrics.get("synchronizations", 0) >= expected_dispatches,
            f"{label}: synchronizations not recorded")
    require(metrics.get("sync_calls", 0) == expected_dispatches,
            f"{label}: sync calls not recorded per iteration")
    phases = 0.0
    for key in ("setup_seconds", "dispatch_seconds", "writeback_seconds",
                "sync_seconds"):
        phases += nonnegative(metrics.get(key), f"{label}.{key}")
    phases += nonnegative(backend.get("host_pack_seconds"),
                          f"{label}.host_pack_seconds")
    require(phases <= timed + 1.0e-6,
            f"{label}: phases ({phases}) exceed timed wall ({timed})")
    require(nonnegative(metrics.get("dispatch_seconds"),
                        f"{label}.dispatch_seconds") > 0.0,
            f"{label}: dispatch time not recorded")
    require(metrics.get("host_to_device_bytes", 0) > 0,
            f"{label}: host_to_device_bytes not recorded")
    nonnegative(metrics.get("device_to_host_bytes"),
                f"{label}.device_to_host_bytes")
    nonnegative(metrics.get("mapped_bytes"), f"{label}.mapped_bytes")
    nonnegative(metrics.get("peak_transient_mapped_bytes"),
                f"{label}.peak_transient_mapped_bytes")
    owned = nonnegative(metrics.get("owned_buffer_bytes"),
                        f"{label}.owned_buffer_bytes")
    peak_owned = nonnegative(metrics.get("peak_owned_buffer_bytes"),
                             f"{label}.peak_owned_buffer_bytes")
    peak_transient = nonnegative(metrics.get("peak_transient_buffer_bytes"),
                                 f"{label}.peak_transient_buffer_bytes")
    unique_resident = nonnegative(metrics.get("unique_resident_bytes"),
                                  f"{label}.unique_resident_bytes")
    require(peak_owned >= owned, f"{label}: peak owned below owned")
    require(unique_resident >= owned,
            f"{label}: unique resident below owned buffers")
    require(unique_resident - owned <= 8192,
            f"{label}: mapped aliases appear double counted")
    if name == "metal_transient":
        require(owned == 0.0,
                f"{label}: transient context kept owned buffers ({owned})")
        require(peak_transient > 0.0,
                f"{label}: transient peak allocation not recorded")
    if name == "metal_persistent":
        require(owned > 0.0,
                f"{label}: persistent context allocated no buffers")
        require(peak_transient == 0.0,
                f"{label}: persistent context used transient buffers")


def validate_case(case: Any, label: str, expect_metal: bool = False) -> None:
    require(isinstance(case, dict), f"{label} is not an object")
    mode = case.get("mode")
    require(mode in MODES, f"{label}: unknown mode {mode!r}")
    groups = case.get("groups")
    require(isinstance(groups, int) and groups > 0,
            f"{label}: groups invalid")
    require(case.get("actions") == 5 and case.get("combos") == 256,
            f"{label}: unexpected workload shape")
    require(case.get("total_slots") == groups * 5 * 256,
            f"{label}: total_slots mismatch")
    iterations = case.get("iterations")
    require(isinstance(iterations, int) and iterations >= 2,
            f"{label}: iterations invalid")
    backends = case.get("backends")
    require(isinstance(backends, list), f"{label}: backends is not a list")
    by_name = {entry.get("name"): entry for entry in backends
               if isinstance(entry, dict)}
    require(set(by_name) == BACKENDS,
            f"{label}: backend set {sorted(by_name)} != expected")
    require(by_name["cpu_ref_fp64"].get("available") is True,
            f"{label}: cpu_ref_fp64 unavailable: "
            f"{by_name['cpu_ref_fp64'].get('reason')!r}")
    if expect_metal:
        require(by_name["metal_transient"].get("available") is True and
                by_name["metal_persistent"].get("available") is True,
                f"{label}: Metal backends unavailable")
    baseline = by_name["cpu_ref_fp64"]
    require(finite_number(baseline.get("max_abs_regret_error"),
                          f"{label}.baseline.regret_error") <= 1.0e-12 and
            finite_number(baseline.get("max_abs_average_error"),
                          f"{label}.baseline.average_error") <= 1.0e-12 and
            finite_number(baseline.get("max_abs_strategy_error"),
                          f"{label}.baseline.strategy_error") <= 1.0e-12,
            f"{label}: cpu_ref baseline must compare to itself")
    for name, backend in by_name.items():
        validate_backend(backend, f"{label}.{name}", iterations,
                         expect_metal=(name.startswith("metal_")))


def build_summary(probe: dict[str, Any]) -> dict[str, Any]:
    parity_ok = True
    for case in probe.get("cases", []) + probe.get("crossover", []):
        for backend in case.get("backends", []):
            if not backend.get("available"):
                continue
            for key, tolerance in (
                    ("max_abs_regret_error", ERROR_TOLERANCE),
                    ("max_abs_average_error", ERROR_TOLERANCE),
                    ("max_abs_strategy_error", STRATEGY_TOLERANCE)):
                if float(backend.get(key, 0.0)) > tolerance:
                    parity_ok = False
    per_mode: dict[str, Any] = {}
    all_modes_faster = True
    for mode in sorted(MODES):
        case = next((c for c in probe["cases"] if c["mode"] == mode), None)
        if case is None:
            raise ProbeValidationError(f"missing main case for mode {mode}")
        by_name = {b["name"]: b for b in case["backends"]}
        cpu_ref = by_name["cpu_ref_fp64"]
        metal = by_name["metal_persistent"]
        cpu_par = by_name["cpu_par_4"]
        speed_ref = (cpu_ref["median_update_seconds"] /
                     metal["median_update_seconds"])
        speed_par = (cpu_par["median_update_seconds"] /
                     metal["median_update_seconds"]
                     if cpu_par["available"] else None)
        faster_ref = speed_ref > 1.0
        faster_par = speed_par is not None and speed_par > 1.0
        if not faster_ref or (cpu_par["available"] and not faster_par):
            all_modes_faster = False
        rows = sorted((row for row in probe.get("crossover", [])
                       if row["mode"] == mode),
                      key=lambda row: row["total_slots"])
        crossover_ref = None
        crossover_par = None
        for row in rows:
            row_backends = {b["name"]: b for b in row["backends"]}
            m = row_backends.get("metal_persistent", {})
            ref = row_backends.get("cpu_ref_fp64", {})
            par = row_backends.get("cpu_par_4", {})
            if not m.get("available") or not ref.get("available"):
                continue
            if (crossover_ref is None and
                    m["median_update_seconds"] <
                    ref["median_update_seconds"]):
                crossover_ref = row["total_slots"]
            if (crossover_par is None and par.get("available") and
                    m["median_update_seconds"] <
                    par["median_update_seconds"]):
                crossover_par = row["total_slots"]
        per_mode[mode] = {
            "total_slots": case["total_slots"],
            "iterations": case["iterations"],
            "metal_persistent_vs_cpu_ref_fp64_speedup": speed_ref,
            "metal_persistent_vs_cpu_par_4_speedup": speed_par,
            "metal_persistent_vs_cpu_ref_neon_speedup": (
                by_name["cpu_ref_neon"]["median_update_seconds"] /
                metal["median_update_seconds"]
                if by_name["cpu_ref_neon"]["available"] else None),
            "crossover_slots_vs_cpu_ref_fp64": crossover_ref,
            "crossover_slots_vs_cpu_par_4": crossover_par,
            "max_abs_regret_error": metal["max_abs_regret_error"],
            "max_abs_average_error": metal["max_abs_average_error"],
            "max_abs_strategy_error": metal["max_abs_strategy_error"],
        }
    if all_modes_faster:
        decision = {
            "go_no_go": "go",
            "enable_by_default": False,
            "reason": ("parity passed and persistent Metal beat both CPU "
                       "controls on the main workload; keep opt-in until a "
                       "full solver end-to-end campaign confirms the gain"),
        }
    else:
        decision = {
            "go_no_go": "no_go",
            "enable_by_default": False,
            "reason": ("parity passed but Metal did not beat the CPU controls "
                       "on the main workload; keep the experimental opt-in"),
        }
    return {
        "parity_ok": parity_ok,
        "per_mode": per_mode,
        "decision": decision,
    }


def validate_probe(probe: Any, check: bool) -> None:
    require(isinstance(probe, dict), "probe output is not an object")
    require(probe.get("schema") == SCHEMA,
            f"wrong schema {probe.get('schema')!r}")
    require(probe.get("issue") == ISSUE, f"wrong issue {probe.get('issue')!r}")
    available = probe.get("available")
    require(isinstance(available, bool), "available is not a bool")
    require(isinstance(probe.get("reason"), str), "reason is not a string")
    if not available:
        if check:
            return
        raise ProbeValidationError(
            f"Metal probe unavailable: {probe.get('reason')!r}")
    require(probe.get("reason") == "", "available probe has a refusal reason")
    precision = probe.get("precision", {})
    require(precision.get("declared") == "f32-strategy+f32-updates",
            f"unexpected Metal precision {precision.get('declared')!r}")
    require(precision.get("cpu_reference") ==
            "f32-strategy+f64-updates",
            "unexpected CPU reference precision")
    require(precision.get("native_fp64_supported") is False,
            "Metal must not advertise native FP64")
    require(precision.get("metal_storage_bits") == 32 and
            precision.get("metal_arithmetic_bits") == 32,
            "Metal storage/arithmetic precision must be 32-bit")
    build = probe.get("build", {})
    require(isinstance(build.get("compiler"), str) and
            build["compiler"] != "", "build compiler missing")
    require(isinstance(build.get("optimized"), bool),
            "build optimized flag missing")
    device = probe.get("device")
    require(isinstance(device, dict), "top-level device block missing")
    require(isinstance(device.get("name"), str) and device["name"] != "",
            "top-level device name missing")
    require(isinstance(device.get("os_version"), str),
            "top-level os_version missing")
    require(isinstance(device.get("unified_memory"), bool),
            "top-level unified_memory missing")
    require(device.get("storage_precision_bits") == 32 and
            device.get("arithmetic_precision_bits") == 32 and
            device.get("native_fp64_supported") is False,
            "top-level device precision is not F32/no-FP64")
    require(nonnegative(device.get("compilation_seconds"),
                        "device.compilation_seconds") > 0.0,
            "top-level compilation time missing")

    unsupported = probe.get("unsupported")
    require(isinstance(unsupported, list) and unsupported,
            "unsupported list missing")
    seen = {}
    for entry in unsupported:
        require(isinstance(entry, dict), "unsupported entry is not an object")
        case = entry.get("case")
        require(isinstance(case, str) and case != "",
                "unsupported entry has no case name")
        require(entry.get("supported") is False,
                f"{case}: advertised as supported")
        reason = entry.get("reason")
        require(isinstance(reason, str) and reason != "",
                f"{case}: refusal has no explicit reason")
        seen[case] = reason
    missing = REQUIRED_UNSUPPORTED - set(seen)
    require(not missing,
            f"unsupported list missing explicit entries: {sorted(missing)}")

    cases = probe.get("cases")
    require(isinstance(cases, list) and len(cases) >= 2,
            "cases missing")
    modes = set()
    for index, case in enumerate(cases):
        validate_case(case, f"cases[{index}]", expect_metal=True)
        modes.add(case["mode"])
    require(modes == MODES, f"cases do not cover both modes: {sorted(modes)}")

    crossover = probe.get("crossover")
    require(isinstance(crossover, list), "crossover is not a list")
    for index, row in enumerate(crossover):
        validate_case(row, f"crossover[{index}]", expect_metal=True)
    if crossover:
        for mode in MODES:
            require(any(row["mode"] == mode for row in crossover),
                    f"crossover missing mode {mode}")


def host_metadata(build_dir: Path | None) -> dict[str, Any]:
    metadata: dict[str, Any] = {
        "system": platform.system(),
        "release": platform.release(),
        "machine": platform.machine(),
        "processor": platform.processor(),
        "cpu_count": os.cpu_count(),
        "python": platform.python_version(),
    }
    mac_version = platform.mac_ver()[0]
    if mac_version:
        metadata["mac_version"] = mac_version
    if build_dir is not None:
        cache = build_dir / "CMakeCache.txt"
        if cache.exists():
            values = {}
            for line in cache.read_text().splitlines():
                if ":" not in line or line.startswith(("#", "//")):
                    continue
                key, _, value = line.partition("=")
                values[key.split(":")[0]] = value
            metadata["build_type"] = values.get(
                "CMAKE_BUILD_TYPE", values.get("CMAKE_CONFIGURATION_TYPES", ""))
            metadata["c_compiler"] = values.get("CMAKE_C_COMPILER", "")
    return metadata


def run_probe(bench: Path, args: argparse.Namespace) -> dict[str, Any]:
    command = [str(bench)]
    if args.quick or args.check:
        command.append("--quick")
    if args.skip_crossover:
        command.append("--skip-crossover")
    if args.iterations is not None:
        command.extend(["--iterations", str(args.iterations)])
    if args.crossover_iterations is not None:
        command.extend(["--crossover-iterations",
                        str(args.crossover_iterations)])
    result = subprocess.run(command, text=True, capture_output=True,
                            check=False, timeout=300)
    if result.returncode != 0:
        raise ProbeValidationError(
            f"probe failed ({result.returncode}): {result.stderr.strip()}")
    try:
        return json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise ProbeValidationError(f"invalid probe JSON: {exc}") from exc


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--bench", required=True, type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--build-dir", type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--skip-crossover", action="store_true")
    parser.add_argument("--iterations", type=int)
    parser.add_argument("--crossover-iterations", type=int)
    args = parser.parse_args()

    try:
        probe = run_probe(args.bench.resolve(), args)
        validate_probe(probe, args.check)
        if not probe.get("available"):
            reason = probe.get("reason", "unknown")
            if args.check:
                print(f"pe_metal_cfr_parity: Metal unavailable, skipped: "
                      f"{reason}")
                return 77
            raise ProbeValidationError(
                f"Metal probe unavailable: {reason}")
        probe["host"] = host_metadata(args.build_dir)
        if args.check:
            print("pe_metal_cfr_parity: Metal parity and contract checks "
                  "passed")
            return 0
        probe["summary"] = build_summary(probe)
        if args.out is not None:
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(probe, indent=2) + "\n")
            print(f"wrote {args.out}")
        else:
            print(json.dumps(probe, indent=2))
        return 0
    except ProbeValidationError as exc:
        print(f"pe_metal_cfr_parity: FAILED: {exc}", file=sys.stderr)
        return 1
    except (OSError, subprocess.TimeoutExpired) as exc:
        print(f"pe_metal_cfr_parity: FAILED: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
