#!/usr/bin/env python3
"""Cross-backend PLO4 time-to-target execution matrix (issue #627).

This module extends the #284 `plo4_time_to_target.py` harness with a
reproducible per-cell execution matrix.  The `pe-plo4-lane-a` driver exposes
CPU SIMD kernels and solver storage precision; other backends are recorded as
explicit unsupported cells instead of being silently substituted.  Every
measured cell writes a frozen profile that is evaluated independently by the
CPU FP64 `pe-plo4-certify` best-response tool.

The primary comparison rule is deliberately strict:

* the CPU FP64 scalar single-thread cell is the reference;
* a cell is ranked only when the target was reached, the independent
  certificate is certified, the certificate agrees with the reference within
  the predeclared tolerance, the game hash is unchanged, memory stays under
  the declared gate, and the requested implementation is the actual one;
* at most one acceleration axis may differ from the reference in a ranked
  cell (vary one factor at a time);
* noisy timings are written to the JSON report and never asserted by blocking
  CI tests.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import itertools
import json
import math
import os
import platform
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

import plo4_time_to_target as probe

SCHEMA = "pe-plo4-cross-backend-matrix/v1"
ISSUE = 627
RELATED_ISSUES = (284, 285, 348, 351, 355, 361, 626, 628, 631, 633)
DEFAULT_METHODS = ("cfr", "cfr_plus", "dcfr", "dcfr_hs15", "dcfr_hs30")
BACKENDS = ("cpu_ref", "cpu_par", "metal", "cuda", "hip", "opencl")
KERNELS = ("auto", "scalar", "neon", "avx2", "avx512")
PRECISIONS = ("f64", "f32", "mixed", "fixed16", "adaptive")
TRAVERSALS = ("full-vector",)
REFERENCE_AXES = {
    "backend": "cpu_ref",
    "simd_kernel": "scalar",
    "threads": 1,
    "precision": "f64",
    "traversal": "full-vector",
}
ACCELERATION_AXES = ("backend", "simd_kernel", "threads", "precision", "traversal")
PARITY_ABSOLUTE = 1.0e-6
PARITY_RELATIVE = 1.0e-6
MEMORY_BUDGET_MIB_DEFAULT = 256.0
TREE_FIXTURE = {
    "bet_fractions": (0.5, 1.0),
    "raise_fractions": (1.0,),
    "min_raise": 2.0,
}
BACKEND_STATUS = {
    "cpu_ref": {
        "supported": True,
        "reason": "",
    },
    "cpu_par": {
        "supported": False,
        "reason": (
            "cpu_par: pe-plo4-lane-a exposes one CPU thread only "
            "(cpu_threads=1); no certified parallel CPU backend selector "
            "exists in this lane"
        ),
    },
    "metal": {
        "supported": False,
        "reason": (
            "the Metal CFR update prototype (#631) is experimental, opt-in "
            "and a no-go for default use; it is not wired into the certified "
            "pe-plo4-lane-a frozen-profile path"
        ),
    },
    "cuda": {
        "supported": False,
        "reason": (
            "the CUDA prototype (#239) is not implemented or wired into the "
            "certified pe-plo4-lane-a frozen-profile path"
        ),
    },
    "hip": {
        "supported": False,
        "reason": "no HIP compute backend is available in this build",
    },
    "opencl": {
        "supported": False,
        "reason": (
            "no OpenCL certified frozen-profile solver path is available in "
            "pe-plo4-lane-a"
        ),
    },
}


class MatrixError(RuntimeError):
    pass


def _median(values: list[float]) -> float | None:
    present = [float(value) for value in values if value is not None]
    if not present:
        return None
    return float(statistics.median(present))


def stats(values: list[float | int | None]) -> dict[str, Any]:
    """Median/min/max and a simple dispersion summary over present values."""
    present = [
        float(value) for value in values
        if isinstance(value, (int, float)) and not isinstance(value, bool)
    ]
    if not present:
        return {
            "count": 0,
            "min": None,
            "median": None,
            "max": None,
            "range": None,
            "sample_stddev": None,
        }
    spread = max(present) - min(present)
    stdev = statistics.stdev(present) if len(present) > 1 else None
    return {
        "count": len(present),
        "min": min(present),
        "median": statistics.median(present),
        "max": max(present),
        "range": spread,
        "sample_stddev": stdev,
    }


def tolerance_policy() -> dict[str, Any]:
    return {
        "name": "predeclared-pe-355",
        "source": "issue #355 precision gate, matching #628 differential tolerance",
        "absolute": PARITY_ABSOLUTE,
        "relative": PARITY_RELATIVE,
        "formula": (
            "|actual - reference| <= absolute + relative * "
            "max(|actual|, |reference|)"
        ),
    }


def within_tolerance(actual: float, reference: float) -> bool:
    tolerance = PARITY_ABSOLUTE + PARITY_RELATIVE * max(
        abs(actual), abs(reference)
    )
    return abs(actual - reference) <= tolerance


def _coprime_step(preferred: int, total: int) -> int:
    step = preferred
    while math.gcd(step, total) != 1:
        step += 1
    return step


_RANGE_CACHE: dict[tuple[str, int], tuple[str, str, dict[str, Any]]] = {}


def deterministic_ranges(board: str, width: int) -> tuple[str, str, dict[str, Any]]:
    """Return two deterministic weighted ranges for a PLO4 river board.

    The combination order is lexicographic over the 47 remaining cards in
    `AKQJT98765432` x `shdc` order.  Each player walks that list with a fixed
    coprime stride and a fixed offset, which spreads combos over the deck and
    avoids the blocked-cluster failure of taking adjacent combinations.
    """
    if width <= 0:
        raise ValueError("width must be positive")
    if len(board) != 10:
        raise ValueError("board must hold five cards")
    board_cards = {board[index:index + 2] for index in range(0, 10, 2)}
    key = (board, width)
    if key in _RANGE_CACHE:
        return _RANGE_CACHE[key]
    deck = [
        rank + suit
        for rank in "AKQJT98765432"
        for suit in "shdc"
        if rank + suit not in board_cards
    ]
    combos = list(itertools.combinations(deck, 4))
    total = len(combos)
    if width > total:
        raise ValueError(f"width {width} exceeds {total} legal PLO4 hands")
    step0 = _coprime_step(7919, total)
    step1 = _coprime_step(15485863, total)
    offsets = (0, total // 2)
    texts: list[str] = []
    for player in range(2):
        step = step0 if player == 0 else step1
        offset = offsets[player]
        items = []
        for index in range(width):
            combo = combos[(offset + index * step) % total]
            items.append(
                "".join(combo) + ":" + str((index % 3) + 1)
            )
        texts.append(",".join(items))
    spec = {
        "kind": "deterministic-plo4-river-ranges/v1",
        "board": board,
        "width": width,
        "deck_order": "AKQJT98765432 x shdc, excluding board cards",
        "combination_order": "lexicographic combinations of 4 of 47 cards",
        "total_legal_hands": total,
        "steps": [step0, step1],
        "offsets": list(offsets),
        "weight_formula": "1 + (index % 3)",
    }
    result = (texts[0], texts[1], spec)
    _RANGE_CACHE[key] = result
    return result


def parse_solver_precision(text: Any) -> dict[str, str | None]:
    if not isinstance(text, str) or not text:
        return {"raw": None, "strategy": None, "updates": None}
    strategy = updates = None
    for part in text.split("+"):
        if "-" in part:
            value, name = part.split("-", 1)
            if name == "strategy":
                strategy = value
            elif name == "updates":
                updates = value
    return {
        "raw": text,
        "strategy": strategy,
        "updates": updates,
        "compute_precision": updates,
        "accumulator_precision": updates,
        "storage_precision": strategy,
    }


def probe_capabilities(solver: Path, repo: Path) -> dict[str, Any]:
    result = subprocess.run(
        [str(solver), "--list-simd-kernels"],
        cwd=repo,
        text=True,
        capture_output=True,
        check=False,
    )
    if result.returncode != 0:
        raise MatrixError(
            f"pe-plo4-lane-a --list-simd-kernels failed "
            f"({result.returncode}): {result.stderr.strip() or 'no diagnostic'}"
        )
    try:
        probe_doc = json.loads(result.stdout)
    except json.JSONDecodeError as exc:
        raise MatrixError(f"invalid SIMD capability JSON: {exc}") from exc
    if not isinstance(probe_doc, dict) or not isinstance(
        probe_doc.get("kernels"), dict
    ):
        raise MatrixError("SIMD capability JSON omitted kernels")
    return {
        "simd": probe_doc,
        "backends": {
            name: dict(status) for name, status in BACKEND_STATUS.items()
        },
    }


def parse_positive_ints(text: str) -> list[int]:
    values = []
    for item in text.split(","):
        item = item.strip()
        if not item:
            continue
        value = int(item)
        if value <= 0:
            raise argparse.ArgumentTypeError("values must be positive integers")
        values.append(value)
    if not values:
        raise argparse.ArgumentTypeError("at least one integer is required")
    return values


def parse_tokens(text: str) -> list[str]:
    values = [item.strip() for item in text.split(",") if item.strip()]
    if not values:
        raise argparse.ArgumentTypeError("at least one value is required")
    return values


def _validate_options(options: argparse.Namespace) -> None:
    for name in ("warmups", "repeats", "certify_iterations"):
        if getattr(options, name) <= 0 and name != "warmups":
            raise MatrixError(f"--{name.replace('_', '-')} must be positive")
    if options.warmups < 0:
        raise MatrixError("--warmups must not be negative")
    if not (options.memory_budget_mib > 0.0 and
            options.memory_budget_mib < float("inf")):
        raise MatrixError("--memory-budget-mib must be finite and positive")
    if options.widths is not None:
        widths = options.widths
    else:
        widths = [options.combos]
    if any(width <= 0 for width in widths):
        raise MatrixError("widths must be positive")
    if options.backends is not None:
        for backend in options.backends:
            if backend not in BACKENDS:
                raise MatrixError(
                    f"unknown backend {backend!r}; known: {', '.join(BACKENDS)}"
                )
    if options.simd_kernels is not None:
        for kernel in options.simd_kernels:
            if kernel not in KERNELS:
                raise MatrixError(
                    f"unknown SIMD kernel {kernel!r}; known: {', '.join(KERNELS)}"
                )
    if options.precisions is not None:
        for precision in options.precisions:
            if precision not in PRECISIONS:
                raise MatrixError(
                    f"unknown precision {precision!r}; known: "
                    f"{', '.join(PRECISIONS)}"
                )


def make_cell(
    *,
    spot: dict[str, Any],
    width: int,
    method: dict[str, Any],
    target_mbb: float | None,
    seed: int,
    backend: str,
    simd_kernel: str,
    threads: int,
    precision: str,
    traversal: str,
    iterations: int,
    interval: int,
    options: argparse.Namespace | None = None,
) -> dict[str, Any]:
    target = "fixed" if target_mbb is None else f"{target_mbb:.17g}"
    group_id = (
        f"{spot['id']}|w={width}|m={method['method']}|"
        f"t={target}|seed={seed}"
    )
    schedule = "fixed" if method.get("schedule") == "fixed" else (
        method.get("schedule") or "not_applicable"
    )
    return {
        "cell_id": "",
        "group_id": group_id,
        "spot": spot["id"],
        "street": spot.get("street"),
        "board": spot.get("board"),
        "width": width,
        "combos": width,
        "method": method["method"],
        "algorithm": method["algorithm"],
        "schedule": schedule,
        "role": method.get("role"),
        "ablation": method.get("ablation"),
        "target_mbb": target_mbb,
        "seed": seed,
        "backend": backend,
        "simd_kernel": simd_kernel,
        "threads": threads,
        "precision": precision,
        "traversal": traversal,
        "iterations_cap": iterations,
        "exploitability_interval": interval,
        "precision_error_budget": (
            getattr(options, "precision_error_budget", 1.0e-6)
            if options is not None else 1.0e-6
        ),
        "auto_added_reference": False,
        "status": "pending",
        "valid": False,
        "invalid_reasons": [],
        "reason": "",
        "reference_cell_id": None,
        "axes_differing_from_reference": [],
        "comparison_class": None,
        "target_reached": None,
        "runs": [],
        "metrics": {},
        "actual": {
            "backend": None,
            "simd_kernel": None,
            "threads": None,
            "precision": None,
            "traversal": None,
            "solver_precision": parse_solver_precision(None),
            "certificate_quantization": None,
        },
        "implementations": {
            "solve": None,
            "best_response": None,
            "certification": None,
        },
        "hybrid": False,
        "game": {},
        "commands": {},
        "range_spec": None,
        "warmups": {"count": 0, "seconds": []},
    }


def build_cells(
    options: argparse.Namespace,
    spots: list[dict[str, Any]],
    capabilities: dict[str, Any],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    """Build requested cells plus the CPU FP64 scalar reference per group."""
    methods = [
        probe.METHODS_BY_LABEL[label]
        for label in (options.methods or DEFAULT_METHODS)
    ]
    backends = options.backends or ["cpu_ref"]
    kernels = options.simd_kernels or ["scalar", "auto"]
    threads = options.threads or [1]
    precisions = options.precisions or [options.precision]
    traversals = options.traversals or ["full-vector"]
    widths = options.widths if options.widths is not None else [options.combos]
    targets: list[float | None] = (
        [None] if options.fixed_horizon else list(options.targets)
    )
    seeds = options.seeds

    cells: list[dict[str, Any]] = []
    seen: set[tuple[Any, ...]] = set()

    def add_cell(
        spot: dict[str, Any], width: int, method: dict[str, Any],
        target: float | None, seed: int, backend: str, kernel: str,
        thread_count: int, precision: str, traversal: str,
        auto_reference: bool = False,
    ) -> dict[str, Any]:
        cell = make_cell(
            spot=spot, width=width, method=method, target_mbb=target,
            seed=seed, backend=backend, simd_kernel=kernel,
            threads=thread_count, precision=precision,
            traversal=traversal, iterations=options.iterations,
            interval=options.interval, options=options,
        )
        cell["auto_added_reference"] = auto_reference
        cells.append(cell)
        return cell

    for spot in spots:
        for width in sorted(widths):
            for method in methods:
                for seed in seeds:
                    for target in targets:
                        group_key = (
                            spot["id"], width, method["method"], target, seed
                        )
                        requested_axes = set()
                        for backend in backends:
                            for kernel in kernels:
                                for thread_count in threads:
                                    for precision in precisions:
                                        for traversal in traversals:
                                            key = group_key + (
                                                backend, kernel, thread_count,
                                                precision, traversal,
                                            )
                                            if key in seen:
                                                continue
                                            seen.add(key)
                                            add_cell(
                                                spot, width, method, target,
                                                seed, backend, kernel,
                                                thread_count, precision,
                                                traversal,
                                            )
                                            requested_axes.add(
                                                (backend, kernel, thread_count,
                                                 precision, traversal)
                                            )
                        reference_key = group_key + (
                            REFERENCE_AXES["backend"],
                            REFERENCE_AXES["simd_kernel"],
                            REFERENCE_AXES["threads"],
                            REFERENCE_AXES["precision"],
                            REFERENCE_AXES["traversal"],
                        )
                        if reference_key not in seen:
                            seen.add(reference_key)
                            add_cell(
                                spot, width, method, target, seed,
                                REFERENCE_AXES["backend"],
                                REFERENCE_AXES["simd_kernel"],
                                REFERENCE_AXES["threads"],
                                REFERENCE_AXES["precision"],
                                REFERENCE_AXES["traversal"],
                                auto_reference=True,
                            )

    method_order = {label: index for index, label in enumerate(probe.METHOD_LABELS)}
    spot_order = {spot["id"]: index for index, spot in enumerate(probe.SPOTS)}
    cells.sort(key=lambda cell: (
        cell["width"],
        spot_order.get(cell["spot"], 999),
        method_order.get(cell["method"], 999),
        -1.0 if cell["target_mbb"] is None else cell["target_mbb"],
        cell["seed"],
        cell["backend"],
        cell["simd_kernel"],
        cell["threads"],
        cell["precision"],
        cell["traversal"],
    ))
    reference_by_group: dict[str, str] = {}
    for index, cell in enumerate(cells, start=1):
        cell["cell_id"] = f"cell-{index:04d}"
    for cell in cells:
        if all(cell[axis] == value for axis, value in REFERENCE_AXES.items()):
            reference_by_group[cell["group_id"]] = cell["cell_id"]
    for cell in cells:
        cell["reference_cell_id"] = reference_by_group.get(cell["group_id"])
        cell["axes_differing_from_reference"] = axes_difference(cell)
    return cells, reference_by_group


def axes_difference(cell: dict[str, Any]) -> list[str]:
    return [
        axis for axis, expected in REFERENCE_AXES.items()
        if cell.get(axis) != expected
    ]


def classify_cell_request(
    cell: dict[str, Any],
    spot: dict[str, Any],
    capabilities: dict[str, Any],
) -> tuple[str, str]:
    """Return ('pending', '') or ('unsupported', reason) before execution."""
    if spot.get("street") != "river":
        return (
            "unsupported",
            "matrix v1 covers heads-up PLO4 river only; this spot is "
            f"{spot.get('street')!r}",
        )
    if cell["traversal"] not in TRAVERSALS:
        return (
            "unsupported",
            "pe-plo4-lane-a implements deterministic full-vector traversal "
            f"only; requested traversal {cell['traversal']!r}",
        )
    backend = capabilities.get("backends", {}).get(cell["backend"])
    if not backend or not backend.get("supported"):
        reason = (
            backend.get("reason") if isinstance(backend, dict) else ""
        ) or f"backend {cell['backend']!r} is not supported"
        return "unsupported", reason
    if cell["backend"] == "cpu_ref" and cell["threads"] != 1:
        return (
            "unsupported",
            "pe-plo4-lane-a is single-threaded by contract "
            f"(requested threads={cell['threads']})",
        )
    kernel = capabilities.get("simd", {}).get("kernels", {}).get(
        cell["simd_kernel"]
    )
    if cell["simd_kernel"] == "auto":
        return "pending", ""
    if not isinstance(kernel, dict) or not kernel.get("available"):
        reason = (
            kernel.get("reason") if isinstance(kernel, dict) else ""
        ) or f"SIMD kernel {cell['simd_kernel']!r} is unavailable"
        return "unsupported", reason
    return "pending", ""


def validate_lane_contract(
    cell: dict[str, Any],
    report: dict[str, Any],
    capabilities: dict[str, Any],
) -> list[str]:
    """Reject silent fallback, precision changes and wrong implementation."""
    reasons: list[str] = []
    if not isinstance(report, dict):
        return ["invalid_solver_report"]
    schema = report.get("schema")
    if not isinstance(schema, str) or not schema.startswith("pe-plo4-lane-a/"):
        reasons.append(f"unexpected_solver_schema:{schema!r}")
    requested_precision = cell["precision"]
    reported_precision = report.get("precision")
    if reported_precision != requested_precision:
        reasons.append(
            f"precision_mismatch:requested={requested_precision!r},"
            f"reported={reported_precision!r}"
        )
    actual_kernel = report.get("solver_kernel")
    requested_kernel = cell["simd_kernel"]
    if actual_kernel not in KERNELS or actual_kernel == "auto":
        reasons.append(f"unknown_solver_kernel:{actual_kernel!r}")
    elif requested_kernel != "auto" and actual_kernel != requested_kernel:
        reasons.append(
            f"silent_kernel_fallback:requested={requested_kernel!r},"
            f"actual={actual_kernel!r}"
        )
    elif requested_kernel == "auto":
        selected = capabilities.get("simd", {}).get("selected")
        if selected and actual_kernel != selected:
            reasons.append(
                f"auto_kernel_mismatch:probe={selected!r},"
                f"actual={actual_kernel!r}"
            )
    reported_threads = report.get("cpu_threads")
    if reported_threads != cell["threads"]:
        reasons.append(
            f"thread_mismatch:requested={cell['threads']!r},"
            f"reported={reported_threads!r}"
        )
    solver_precision = report.get("solver_precision")
    if not isinstance(solver_precision, str) or not solver_precision:
        reasons.append("missing_solver_precision")
    metrics = report.get("metrics")
    if not isinstance(metrics, dict):
        reasons.append("missing_solver_metrics")
    else:
        for key in (
            "exploitability_mbb_per_game", "nash_conv", "storage_bytes",
            "infosets", "full_vector_update_passes",
        ):
            value = metrics.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                reasons.append(f"missing_metric:{key}")
            elif not math.isfinite(float(value)):
                reasons.append(f"non_finite_metric:{key}")
    progress = report.get("progress")
    if not isinstance(progress, dict) or not isinstance(
        progress.get("iteration"), int
    ):
        reasons.append("missing_solver_progress")
    timing = report.get("timing")
    if not isinstance(timing, dict):
        reasons.append("missing_solver_timing")
    else:
        for key in ("solve_seconds", "br_seconds", "elapsed_seconds"):
            value = timing.get(key)
            if not isinstance(value, (int, float)) or isinstance(value, bool):
                reasons.append(f"missing_timing:{key}")
    return reasons


def parity_reasons(
    metric_name: str, actual: float, reference: float
) -> list[str]:
    if within_tolerance(float(actual), float(reference)):
        return []
    difference = abs(float(actual) - float(reference))
    tolerance = PARITY_ABSOLUTE + PARITY_RELATIVE * max(
        abs(float(actual)), abs(float(reference))
    )
    return [
        f"parity_mismatch:{metric_name}:actual={actual!r},"
        f"reference={reference!r},difference={difference!r},"
        f"tolerance={tolerance!r}"
    ]


def ranking_eligibility(
    cell: dict[str, Any],
    reference_cell: dict[str, Any] | None,
) -> list[str]:
    """Return every reason a cell must stay out of the ranking."""
    reasons: list[str] = []
    if reference_cell is None:
        reasons.append("reference_missing")
    elif not reference_cell.get("valid"):
        reasons.append("reference_invalid")
    if cell.get("status") != "measured":
        reasons.append(f"not_measured:{cell.get('status')!r}")
    if not cell.get("valid"):
        reasons.extend(cell.get("invalid_reasons") or ["invalid_cell"])
    if cell.get("target_mbb") is None:
        reasons.append("no_target")
    elif cell.get("target_reached") is not True:
        reasons.append("target_not_reached")
    if reference_cell is not None:
        diffs = axes_difference(cell)
        if len(diffs) > 1:
            reasons.append("multi_axis_change:" + ",".join(diffs))
    metrics = cell.get("metrics") or {}
    probes = (
        "certified_end_to_end_seconds",
        "solve_wall_seconds",
    )
    for key in probes:
        value = (metrics.get(key) or {}).get("median")
        if not isinstance(value, (int, float)) or value <= 0.0:
            reasons.append(f"missing_ranking_metric:{key}")
    if metrics.get("certificate_all_certified") is not True:
        reasons.append("certificate_not_certified")
    if metrics.get("memory_within_budget") is not True:
        reasons.append("memory_budget_not_satisfied")
    if metrics.get("parity_ok") is not True:
        reasons.append("parity_not_verified")
    # Keep the output stable and avoid duplicate explanations.
    deduped: list[str] = []
    for reason in reasons:
        if reason not in deduped:
            deduped.append(reason)
    return deduped


def rank_group(
    reference_cell: dict[str, Any] | None,
    cells: list[dict[str, Any]],
) -> dict[str, Any]:
    """Rank valid one-axis cells by certified end-to-end median time."""
    ranked: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    for cell in cells:
        reasons = ranking_eligibility(cell, reference_cell)
        metrics = cell.get("metrics") or {}
        end = (metrics.get("certified_end_to_end_seconds") or {}).get("median")
        if reasons:
            excluded.append({
                "cell_id": cell.get("cell_id"),
                "reasons": reasons,
                "certified_end_to_end_seconds_median": end,
            })
            continue
        ranked.append({
            "cell_id": cell.get("cell_id"),
            "backend": cell.get("backend"),
            "simd_kernel": (cell.get("actual") or {}).get("simd_kernel")
            or cell.get("simd_kernel"),
            "requested_simd_kernel": cell.get("simd_kernel"),
            "threads": cell.get("threads"),
            "precision": cell.get("precision"),
            "comparison_class": cell.get("comparison_class"),
            "axes_differing_from_reference": axes_difference(cell),
            "certified_end_to_end_seconds_median": end,
            "solve_wall_seconds_median":
                (metrics.get("solve_wall_seconds") or {}).get("median"),
            "time_to_target_seconds_median":
                (metrics.get("time_to_target_seconds") or {}).get("median"),
            "certification_seconds_median":
                (metrics.get("certification_seconds") or {}).get("median"),
            "certificate_exploitability_mbb_per_game":
                (metrics.get("exploitability_mbb_per_game") or {}).get("median"),
            "peak_rss_bytes_max":
                (metrics.get("peak_rss_bytes") or {}).get("max"),
        })
    ranked.sort(key=lambda row: (
        row["certified_end_to_end_seconds_median"],
        row["cell_id"],
    ))
    reference_end = None
    if reference_cell is not None:
        reference_end = (
            (reference_cell.get("metrics") or {})
            .get("certified_end_to_end_seconds", {})
            .get("median")
        )
    for index, row in enumerate(ranked, start=1):
        row["rank"] = index
        row["speedup_end_to_end_vs_reference"] = (
            reference_end / row["certified_end_to_end_seconds_median"]
            if reference_end and row["certified_end_to_end_seconds_median"]
            else None
        )
    winner = ranked[0] if ranked else None
    return {
        "winner": winner,
        "ranking": ranked,
        "excluded": excluded,
        "reference_cell_id": (
            reference_cell.get("cell_id") if reference_cell else None
        ),
        "reference_certified_end_to_end_seconds_median": reference_end,
    }


def _sha256_file(path: Path) -> str | None:
    if not path.is_file():
        return None
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _git_output(repo: Path, args: list[str]) -> str | None:
    try:
        result = subprocess.run(
            ["git", *args], cwd=repo, text=True, capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    return result.stdout.strip()


def collect_environment(
    options: argparse.Namespace,
    solver: Path,
    certify: Path,
    repo: Path,
    capabilities: dict[str, Any],
) -> dict[str, Any]:
    return {
        "host": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
            "processor": platform.processor(),
            "cpu_model": probe.cpu_model(),
            "logical_cpus": os.cpu_count(),
            "python": platform.python_version(),
        },
        "build": {
            "runner": "benchmarks/solver/plo4_time_to_target.py --matrix",
            "matrix_schema": SCHEMA,
            "repo": str(repo),
            "repo_commit": _git_output(repo, ["rev-parse", "HEAD"]),
            "solver": str(solver),
            "solver_sha256": _sha256_file(solver),
            "certify": str(certify),
            "certify_sha256": _sha256_file(certify),
            "capability_probe": capabilities.get("simd"),
            "backend_discovery": capabilities.get("backends"),
        },
        "cli": {
            "argv": [str(arg) for arg in sys.argv],
            "methods": list(options.methods or DEFAULT_METHODS),
            "backends": list(options.backends or ["cpu_ref"]),
            "simd_kernels": list(options.simd_kernels or ["scalar", "auto"]),
            "threads": list(options.threads or [1]),
            "precisions": list(options.precisions or [options.precision]),
            "traversals": list(options.traversals or ["full-vector"]),
            "widths": list(
                options.widths if options.widths is not None
                else [options.combos]
            ),
            "seeds": list(options.seeds),
            "targets_mbb_per_game": (
                [] if options.fixed_horizon else list(options.targets)
            ),
            "fixed_horizon": bool(options.fixed_horizon),
            "iterations": options.iterations,
            "interval": options.interval,
            "warmups": options.warmups,
            "repeats": options.repeats,
            "certify_iterations": options.certify_iterations,
            "memory_budget_mib": options.memory_budget_mib,
            "omit_checkpoints": bool(options.omit_checkpoints),
        },
    }


def _parse_iso_with_csv(stdout: str) -> list[dict[str, Any]]:
    rows = []
    for row in csv.DictReader(io.StringIO(stdout)):
        rows.append({
            "backend": row.get("backend"),
            "kernel": row.get("kernel"),
            "batch": int(row["batch"]) if row.get("batch") else None,
            "actions": int(row["actions"]) if row.get("actions") else None,
            "combos": int(row["combos"]) if row.get("combos") else None,
            "ns_per_element": (
                float(row["ns_per_element"])
                if row.get("ns_per_element") else None
            ),
            "elements_per_s": (
                float(row["elements_per_s"])
                if row.get("elements_per_s") else None
            ),
        })
    return rows


def run_kernel_throughput(
    bench: Path,
    repo: Path,
    kernels: list[str],
    threads: list[int],
) -> dict[str, Any]:
    """Measure dense kernel throughput separately from certified results."""
    probes: list[dict[str, Any]] = []
    for kernel in kernels:
        for thread_count in threads:
            command = [
                str(bench), "--backend", "cpu_ref", "--threads",
                str(thread_count), "--simd-kernel", kernel, "--csv", "--quick",
            ]
            result = subprocess.run(
                command, cwd=repo, text=True, capture_output=True, check=False
            )
            entry: dict[str, Any] = {
                "command": command,
                "requested_kernel": kernel,
                "threads": thread_count,
                "available": result.returncode == 0,
                "reason": result.stderr.strip() if result.returncode != 0 else "",
                "resolved_kernel": None,
                "precision": None,
                "rows": [],
            }
            if result.returncode == 0:
                for line in result.stderr.splitlines():
                    if line.startswith("solver_simd="):
                        for item in line.split("=", 1)[1].split():
                            if ":" in item:
                                key, value = item.split(":", 1)
                                if key == "selected":
                                    entry["resolved_kernel"] = value
                                elif key == "precision":
                                    entry["precision"] = value
                entry["rows"] = _parse_iso_with_csv(result.stdout)
            probes.append(entry)
    return {
        "schema": "pe-plo4-corner-kernel-throughput/v1",
        "note": (
            "microbenchmark throughput only; these timings do not enter the "
            "end-to-end certified ranking"
        ),
        "probes": probes,
    }


def _range_files(
    workdir: Path, board: str, width: int
) -> tuple[Path, Path, dict[str, Any]]:
    text0, text1, spec = deterministic_ranges(board, width)
    range_dir = workdir / "ranges"
    range_dir.mkdir(parents=True, exist_ok=True)
    safe_board = board.replace(" ", "")
    path0 = range_dir / f"{safe_board}-{width}-p0.txt"
    path1 = range_dir / f"{safe_board}-{width}-p1.txt"
    if not path0.exists():
        path0.write_text(text0, encoding="utf-8")
    if not path1.exists():
        path1.write_text(text1, encoding="utf-8")
    return path0, path1, spec


def _lane_command(
    solver: Path,
    spot: dict[str, Any],
    cell: dict[str, Any],
    options: argparse.Namespace,
    range0: str,
    range1: str,
    manifest: str,
    profile: str,
    output: str,
) -> list[str]:
    method = probe.METHODS_BY_LABEL[cell["method"]]
    command = [
        str(solver),
        "--board", spot["board"],
        "--pot", f"{spot['pot']:.17g}",
        "--invested", "0",
        "--stack", f"{spot['stack']:.17g}",
        "--big-blind", f"{probe.BIG_BLIND:.17g}",
        "--bet-fractions", ",".join(
            f"{value:.17g}" for value in TREE_FIXTURE["bet_fractions"]
        ),
        "--raise-fractions", ",".join(
            f"{value:.17g}" for value in TREE_FIXTURE["raise_fractions"]
        ),
        "--min-raise", f"{TREE_FIXTURE['min_raise']:.17g}",
        "--combos", str(cell["width"]),
        "--first-to-act", str(probe.FIRST_TO_ACT),
        "--iterations", str(options.iterations),
        "--exploitability-interval", str(options.interval),
        "--range0", f"@{range0}",
        "--range1", f"@{range1}",
        "--algorithm", method["algorithm"],
        "--precision", cell["precision"],
        "--simd-kernel", cell["simd_kernel"],
        "--seed", str(cell["seed"]),
        "--tree-manifest", manifest,
        "--frozen-strategy", profile,
        "--output", output,
    ]
    if cell["target_mbb"] is not None:
        command += ["--target-mbb", f"{cell['target_mbb']:.17g}"]
    if method.get("ablation") is not None:
        command += ["--ablation", method["ablation"]]
    if method.get("schedule") is not None:
        command += ["--dcfr-schedule", method["schedule"]]
    if cell["precision"] == "adaptive":
        command += [
            "--precision-error-budget",
            f"{cell['precision_error_budget']:.17g}",
        ]
    return command


def _certify_command(
    certify: Path,
    range0: str,
    range1: str,
    manifest: str,
    profile: str,
    max_iterations: int,
) -> list[str]:
    return [
        str(certify),
        "--tree-manifest", manifest,
        "--frozen-strategy", profile,
        "--range0", f"@{range0}",
        "--range1", f"@{range1}",
        "--max-iterations", str(max_iterations),
    ]


def _template_command(command: list[str], replacements: dict[str, str]) -> list[str]:
    result = []
    for part in command:
        value = part
        for actual, placeholder in replacements.items():
            value = value.replace(actual, placeholder)
        result.append(value)
    return result


def _windows_peak_rss_bytes(process: subprocess.Popen) -> int | None:
    """Return a Windows child's peak working set in bytes (PSAPI)."""
    try:
        import ctypes
        from ctypes import wintypes

        class ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", wintypes.DWORD),
                ("PageFaultCount", wintypes.DWORD),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        psapi = ctypes.windll.psapi
        psapi.GetProcessMemoryInfo.argtypes = [
            wintypes.HANDLE,
            ctypes.POINTER(ProcessMemoryCounters),
            wintypes.DWORD,
        ]
        psapi.GetProcessMemoryInfo.restype = wintypes.BOOL
        if not psapi.GetProcessMemoryInfo(
            process._handle, ctypes.byref(counters), counters.cb
        ):
            return None
        value = int(counters.PeakWorkingSetSize)
        return value if value > 0 else None
    except (AttributeError, OSError, ValueError):
        return None


def _run_command(
    command: list[str], repo: Path, timeout: int = 1200
) -> tuple[int, str, str, float, int | None]:
    started = time.perf_counter()
    try:
        process = subprocess.Popen(
            command,
            cwd=repo,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    except OSError as exc:
        return 127, "", str(exc), time.perf_counter() - started, None
    try:
        stdout, stderr = process.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        process.kill()
        process.communicate()
        return (
            124, "", f"timeout after {timeout} s",
            time.perf_counter() - started, None,
        )
    elapsed = time.perf_counter() - started
    peak = _windows_peak_rss_bytes(process) if os.name == "nt" else None
    return process.returncode, stdout, stderr, elapsed, peak


def _dict_number(value: Any) -> float | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        result = float(value)
        return result if math.isfinite(result) else None
    return None


def _certificate_metrics(certificate: dict[str, Any]) -> dict[str, Any] | None:
    if not isinstance(certificate, dict):
        return None
    exploitability = certificate.get("exploitability")
    nashconv = certificate.get("nashconv")
    policy_value = certificate.get("policy_value")
    br_value = certificate.get("br_value")
    exp = _dict_number(
        exploitability.get("mbb_per_game") if isinstance(exploitability, dict)
        else None
    )
    nc = _dict_number(
        nashconv.get("chips") if isinstance(nashconv, dict) else None
    )
    if exp is None or nc is None:
        return None
    return {
        "exploitability_mbb_per_game": exp,
        "nash_conv_chips": nc,
        "ev_policy_value_chips": (
            policy_value.get("chips") if isinstance(policy_value, dict) else None
        ),
        "ev_br_value_chips": (
            br_value.get("chips") if isinstance(br_value, dict) else None
        ),
        "policy_value_mbb_per_game": (
            policy_value.get("mbb_per_game")
            if isinstance(policy_value, dict) else None
        ),
    }


def valid_sampled_storage(metrics: dict[str, Any]) -> bool:
    storage = _dict_number(metrics.get("storage_bytes"))
    peak = _dict_number(metrics.get("sampled_peak_storage_bytes"))
    return (storage is not None and storage > 0 and peak is not None and
            peak >= storage and
            metrics.get("storage_peak_scope") == "exact_br_checkpoints_and_final")


def execute_cell(
    cell: dict[str, Any],
    spot: dict[str, Any],
    options: argparse.Namespace,
    *,
    solver: Path,
    certify: Path,
    repo: Path,
    capabilities: dict[str, Any],
    workdir: Path,
    range_files: dict[tuple[str, int], tuple[Path, Path, dict[str, Any]]],
) -> None:
    status, reason = classify_cell_request(cell, spot, capabilities)
    if status != "pending":
        cell["status"] = status
        cell["reason"] = reason
        cell["invalid_reasons"] = [reason]
        return

    range_key = (spot["board"], cell["width"])
    if range_key not in range_files:
        range_files[range_key] = _range_files(
            workdir, spot["board"], cell["width"]
        )
    range0, range1, range_spec = range_files[range_key]
    cell["range_spec"] = range_spec
    cell_dir = workdir / cell["cell_id"]
    cell_dir.mkdir(parents=True, exist_ok=True)
    invalid: list[str] = []

    def record_run(label: str) -> dict[str, Any] | None:
        nonlocal invalid
        manifest = cell_dir / f"{label}-manifest.json"
        profile = cell_dir / f"{label}-profile.json"
        report_path = cell_dir / f"{label}-report.json"
        command = _lane_command(
            solver, spot, cell, options, str(range0), str(range1),
            str(manifest), str(profile), str(report_path),
        )
        code, _stdout, stderr, elapsed, process_peak_rss = _run_command(
            command, repo
        )
        if code != 0:
            detail = stderr.strip() or "no diagnostic"
            invalid.append(
                f"solver_failed:{label}:exit={code}:{detail[:400]}"
            )
            return None
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            invalid.append(f"solver_report_unreadable:{label}:{exc}")
            return None
        contract_reasons = validate_lane_contract(cell, report, capabilities)
        if contract_reasons:
            invalid.extend(f"{reason}:{label}" for reason in contract_reasons)
        try:
            manifest_doc = json.loads(
                manifest.read_text(encoding="utf-8")
            )
        except (OSError, json.JSONDecodeError) as exc:
            invalid.append(f"manifest_unreadable:{label}:{exc}")
            return None
        tree_hash = manifest_doc.get("tree_hash")
        range_hashes = [
            entry.get("hash") for entry in manifest_doc.get("ranges", [])
            if isinstance(entry, dict)
        ]
        metrics = report.get("metrics") if isinstance(
            report.get("metrics"), dict
        ) else {}
        progress = report.get("progress") if isinstance(
            report.get("progress"), dict
        ) else {}
        timing = report.get("timing") if isinstance(
            report.get("timing"), dict
        ) else {}
        actual_kernel = report.get("solver_kernel")
        solver_precision = report.get("solver_precision")

        cert_manifest = str(manifest)
        cert_profile = str(profile)
        cert_command = _certify_command(
            certify, str(range0), str(range1), cert_manifest, cert_profile,
            options.certify_iterations,
        )
        cert_code, cert_stdout, cert_stderr, cert_elapsed, _cert_peak = (
            _run_command(cert_command, repo)
        )
        certificate: dict[str, Any] | None = None
        certificate_error = ""
        if cert_code != 0:
            detail = cert_stderr.strip() or "no diagnostic"
            certificate_error = f"certification_failed_exit={cert_code}:{detail[:400]}"
        else:
            try:
                certificate = json.loads(cert_stdout)
            except json.JSONDecodeError as exc:
                certificate_error = f"certificate_json_invalid:{exc}"
        cert_metrics = _certificate_metrics(certificate)
        if certificate is not None and cert_metrics is None:
            certificate_error = "certificate_missing_metrics"
        if certificate_error:
            invalid.append(f"{certificate_error}:{label}")
        if certificate is not None:
            if (certificate.get("verdict") != "certified" or
                    certificate.get("converged") is not True):
                invalid.append(
                    f"certificate_not_certified:{label}:"
                    f"verdict={certificate.get('verdict')!r},"
                    f"reason={certificate.get('reason')!r}"
                )
            if certificate.get("tree_hash") != tree_hash:
                invalid.append(f"certificate_tree_hash_mismatch:{label}")
            if list(certificate.get("range_hashes", [])) != range_hashes:
                invalid.append(f"certificate_range_hash_mismatch:{label}")
            strategy_hash = certificate.get("strategy_hash")
            if not (isinstance(strategy_hash, str) and
                    strategy_hash.startswith("sha256:") and
                    len(strategy_hash) == 71):
                invalid.append(f"certificate_strategy_hash_invalid:{label}")
            margin = _dict_number(metrics.get("exploitability_mbb_per_game"))
            if margin is not None and cert_metrics is not None:
                invalid.extend(
                    f"{reason}:{label}"
                    for reason in parity_reasons(
                        "certificate_exploitability",
                        cert_metrics["exploitability_mbb_per_game"],
                        margin,
                    )
                )
            lane_nash = _dict_number(metrics.get("nash_conv"))
            if lane_nash is not None and cert_metrics is not None:
                invalid.extend(
                    f"{reason}:{label}"
                    for reason in parity_reasons(
                        "certificate_nash_conv",
                        cert_metrics["nash_conv_chips"],
                        lane_nash,
                    )
                )

        reached = (
            bool(progress.get("target_reached"))
            if cell["target_mbb"] is not None else None
        )
        if cell["target_mbb"] is not None and not reached:
            invalid.append(f"target_not_reached:{label}")
        peak_rss = _dict_number(report.get("peak_rss_bytes"))
        peak_rss_source = "solver_report"
        if peak_rss is None and process_peak_rss is not None:
            peak_rss = float(process_peak_rss)
            peak_rss_source = "windows_psapi"
        storage = _dict_number(metrics.get("storage_bytes"))
        sampled_peak = _dict_number(metrics.get("sampled_peak_storage_bytes"))
        if not valid_sampled_storage(metrics):
            invalid.append(f"invalid_sampled_storage_peak:{label}")
        budget_bytes = options.memory_budget_mib * 1024.0 * 1024.0
        if peak_rss is None:
            invalid.append(f"missing_peak_rss:{label}")
        elif peak_rss > budget_bytes:
            invalid.append(
                f"memory_budget_exceeded:peak_rss={peak_rss:.0f},"
                f"budget={budget_bytes:.0f}:{label}"
            )
        if sampled_peak is not None and sampled_peak > budget_bytes:
            invalid.append(
                f"memory_budget_exceeded:sampled_storage={sampled_peak:.0f},"
                f"budget={budget_bytes:.0f}:{label}"
            )
        if storage is not None and storage > budget_bytes:
            invalid.append(
                f"memory_budget_exceeded:storage={storage:.0f},"
                f"budget={budget_bytes:.0f}:{label}"
            )
        if not isinstance(metrics.get("full_vector_update_passes_available"), bool):
            invalid.append(f"missing_update_pass_availability:{label}")

        checkpoints = report.get("checkpoints")
        bracket = (
            probe.target_bracket(checkpoints, cell["target_mbb"])
            if cell["target_mbb"] is not None and isinstance(checkpoints, list)
            else None
        )
        lane_run = {
            "label": label,
            "solve_wall_seconds": elapsed,
            "certification_seconds": cert_elapsed,
            "end_to_end_seconds": elapsed + cert_elapsed,
            "solve_seconds": _dict_number(timing.get("solve_seconds")),
            "br_seconds": _dict_number(timing.get("br_seconds")),
            "iterations": progress.get("iteration"),
            "measurement_iteration": metrics.get("measurement_iteration"),
            "complete": bool(progress.get("complete")),
            "reached": reached,
            "stopping_reason": probe.stopping_reason(
                progress, cell["target_mbb"]
            ),
            "exploitability_mbb_per_game": _dict_number(
                metrics.get("exploitability_mbb_per_game")
            ),
            "nash_conv_chips": _dict_number(metrics.get("nash_conv")),
            "solver_precision": solver_precision,
            "solver_kernel": actual_kernel,
            "cpu_threads": report.get("cpu_threads"),
            "precision": report.get("precision"),
            "infosets": metrics.get("infosets"),
            "storage_bytes": storage,
            "sampled_peak_storage_bytes": sampled_peak,
            "storage_peak_scope": metrics.get("storage_peak_scope"),
            "storage_memory": metrics.get("storage_memory"),
            "adaptive_usage": (metrics.get("storage_memory") or {}).get("adaptive_usage"),
            "peak_rss_bytes": peak_rss,
            "peak_rss_source": peak_rss_source,
            "terminal_value_batches": metrics.get("terminal_value_batches"),
            "terminal_value_slots": metrics.get("terminal_value_slots"),
            "tree_hash": tree_hash,
            "range_hashes": range_hashes,
            "target_bracket": bracket,
            "certificate": certificate,
            "certificate_metrics": cert_metrics,
        }
        cell["runs"].append(lane_run)
        cell["game"] = {
            "tree_hash": tree_hash,
            "range_hashes": range_hashes,
        }
        return lane_run

    def run_warmup(warmup_index: int) -> bool:
        manifest = cell_dir / f"warmup-{warmup_index}-manifest.json"
        profile = cell_dir / f"warmup-{warmup_index}-profile.json"
        report_path = cell_dir / f"warmup-{warmup_index}-report.json"
        command = _lane_command(
            solver, spot, cell, options, str(range0), str(range1),
            str(manifest), str(profile), str(report_path),
        )
        code, _stdout, stderr, elapsed, _warmup_peak = _run_command(
            command, repo
        )
        if code != 0:
            detail = stderr.strip() or "no diagnostic"
            invalid.append(
                f"warmup_failed:exit={code}:{detail[:400]}"
            )
            return False
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            invalid.append(f"warmup_report_unreadable:{exc}")
            return False
        contract_reasons = validate_lane_contract(
            cell, report, capabilities
        )
        if contract_reasons:
            invalid.extend(
                f"warmup_{reason}" for reason in contract_reasons
            )
            return False
        cell["warmups"]["seconds"].append(elapsed)
        return True

    for warmup_index in range(options.warmups):
        if not run_warmup(warmup_index):
            break
    cell["warmups"]["count"] = len(cell["warmups"]["seconds"])

    for repeat in range(options.repeats):
        record_run(f"run-{repeat}")

    # Collect command templates for reproducibility.
    manifest_placeholder = "<manifest.json>"
    profile_placeholder = "<profile.json>"
    report_placeholder = "<report.json>"
    warmup_manifest = str(cell_dir / "warmup-0-manifest.json")
    warmup_profile = str(cell_dir / "warmup-0-profile.json")
    warmup_report = str(cell_dir / "warmup-0-report.json")
    run_manifest = str(cell_dir / "run-0-manifest.json")
    run_profile = str(cell_dir / "run-0-profile.json")
    run_report = str(cell_dir / "run-0-report.json")
    lane_template = _template_command(
        _lane_command(
            solver, spot, cell, options, str(range0), str(range1),
            warmup_manifest, warmup_profile, warmup_report,
        ),
        {
            str(range0): "<range0.txt>",
            str(range1): "<range1.txt>",
            warmup_manifest: manifest_placeholder,
            warmup_profile: profile_placeholder,
            warmup_report: report_placeholder,
        },
    )
    cert_template = _template_command(
        _certify_command(
            certify, str(range0), str(range1), warmup_manifest,
            warmup_profile, options.certify_iterations,
        ),
        {
            str(range0): "<range0.txt>",
            str(range1): "<range1.txt>",
            warmup_manifest: manifest_placeholder,
            warmup_profile: profile_placeholder,
        },
    )
    cell["commands"] = {
        "solve": lane_template,
        "certify": cert_template,
        "range_files": {
            "player0": "<range0.txt>",
            "player1": "<range1.txt>",
        },
        "range_generator": deterministic_ranges(
            spot["board"], cell["width"]
        )[2],
        "note": (
            "replace range placeholders with files generated by the printed "
            "range_generator; manifest/profile/report are output paths"
        ),
    }

    if not cell["runs"]:
        cell["status"] = "failed"
        cell["reason"] = invalid[0] if invalid else "no successful run"
        cell["invalid_reasons"] = sorted(set(invalid))
        return

    # Aggregate the repeats.  Only successful lane reports contribute.
    runs = cell["runs"]
    valid_cert_runs = [
        run for run in runs
        if isinstance(run.get("certificate_metrics"), dict) and
        isinstance(run.get("certificate"), dict) and
        run["certificate"].get("verdict") == "certified" and
        run["certificate"].get("converged") is True
    ]
    lane_runs = [run for run in runs if run.get("tree_hash")]
    metrics_summary: dict[str, Any] = {
        "solve_wall_seconds": stats([r.get("solve_wall_seconds") for r in lane_runs]),
        "solve_seconds": stats([r.get("solve_seconds") for r in lane_runs]),
        "br_seconds": stats([r.get("br_seconds") for r in lane_runs]),
        "certification_seconds": stats(
            [r.get("certification_seconds") for r in runs]
        ),
        "certified_end_to_end_seconds": stats(
            [r.get("end_to_end_seconds") for r in valid_cert_runs]
        ),
        "exploitability_mbb_per_game": stats(
            [r.get("exploitability_mbb_per_game") for r in lane_runs]
        ),
        "nash_conv_chips": stats(
            [r.get("nash_conv_chips") for r in lane_runs]
        ),
        "certificate_exploitability_mbb_per_game": stats(
            [
                (r.get("certificate_metrics") or {}).get(
                    "exploitability_mbb_per_game"
                )
                for r in valid_cert_runs
            ]
        ),
        "certificate_nash_conv_chips": stats(
            [
                (r.get("certificate_metrics") or {}).get("nash_conv_chips")
                for r in valid_cert_runs
            ]
        ),
        "iterations": stats([r.get("iterations") for r in lane_runs]),
        "measurement_iteration": stats(
            [r.get("measurement_iteration") for r in lane_runs]
        ),
        "peak_rss_bytes": stats([r.get("peak_rss_bytes") for r in lane_runs]),
        "storage_bytes": stats([r.get("storage_bytes") for r in lane_runs]),
        **({"sampled_peak_storage_bytes": stats(
            [r.get("sampled_peak_storage_bytes") for r in lane_runs]
        )} if any(r.get("sampled_peak_storage_bytes") is not None
                  for r in lane_runs) else {}),
        "adaptive_controller_bytes": stats([
            (r.get("adaptive_usage") or {}).get("controller_bytes") for r in lane_runs
        ]),
        "adaptive_f64_fallbacks": stats([
            (r.get("adaptive_usage") or {}).get("f64_fallbacks") for r in lane_runs
        ]),
        "adaptive_f64_commit_fraction": stats([
            (u["f64_commits"] / total if total else None)
            for r in lane_runs if (u := r.get("adaptive_usage"))
            for total in [u["fixed16_commits"] + u["f32_commits"] + u["f64_commits"]]
        ]),
        "device_allocation_bytes": None,
        "transfer_bytes": 0,
        "synchronization_seconds": 0.0,
        "energy_joules": None,
        "energy_note": "energy is not measurable from this CPU-only lane",
        "certificate_all_certified": (
            len(valid_cert_runs) == len(runs) and len(runs) > 0
        ),
        "parity_ok": True,
        "memory_within_budget": True,
        "memory_budget_bytes": options.memory_budget_mib * 1024.0 * 1024.0,
    }
    if cell["target_mbb"] is not None and all(
        run.get("reached") is True for run in lane_runs
    ) and lane_runs:
        metrics_summary["time_to_target_seconds"] = metrics_summary[
            "solve_wall_seconds"
        ]
        metrics_summary["certified_end_to_end_to_target_seconds"] = (
            metrics_summary["certified_end_to_end_seconds"]
        )
    else:
        metrics_summary["time_to_target_seconds"] = stats([])
        metrics_summary["certified_end_to_end_to_target_seconds"] = stats([])
    cell["metrics"] = metrics_summary
    budget_bytes = metrics_summary["memory_budget_bytes"]
    rss = [r.get("peak_rss_bytes") for r in lane_runs]
    storage = [r.get("storage_bytes") for r in lane_runs]
    cell["metrics"]["memory_within_budget"] = bool(
        rss and all(value is not None and value <= budget_bytes for value in rss)
        and all(
            value is None or value <= budget_bytes for value in storage
        )
    )
    cell["metrics"]["certificate_all_certified"] = (
        len(valid_cert_runs) == len(runs) and len(runs) > 0
    )
    cell["target_reached"] = (
        all(run.get("reached") is True for run in lane_runs)
        if cell["target_mbb"] is not None and lane_runs else None
    )
    # Actual and requested implementation records.
    first_lane = lane_runs[0] if lane_runs else runs[0]
    first_cert = next(
        (run.get("certificate") for run in runs
         if isinstance(run.get("certificate"), dict)),
        None,
    )
    cell["actual"] = {
        "backend": "cpu_ref" if lane_runs else None,
        "simd_kernel": first_lane.get("solver_kernel"),
        "threads": first_lane.get("cpu_threads"),
        "precision": first_lane.get("precision"),
        "traversal": "full-vector" if lane_runs else None,
        "solver_precision": parse_solver_precision(
            first_lane.get("solver_precision")
        ),
        "certificate_quantization": (
            first_cert.get("quantization") if first_cert else None
        ),
    }
    kernel_actual = first_lane.get("solver_kernel")
    cell["implementations"] = {
        "solve": f"cpu_ref:{kernel_actual}" if lane_runs else None,
        "best_response": (
            "cpu_fp64_exact" if first_cert is not None else None
        ),
        "certification": (
            "cpu_fp64_exact" if first_cert is not None else None
        ),
        "hybrid": False,
    }
    cell["hybrid"] = False
    cell["status"] = "measured" if lane_runs else "failed"
    cell["reason"] = ""
    cell["invalid_reasons"] = sorted(set(invalid))
    cell["valid"] = not cell["invalid_reasons"]


def _normalize_game_hashes(cells: list[dict[str, Any]]) -> None:
    """Check game hashes inside every group and reject differences."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for cell in cells:
        groups.setdefault(cell["group_id"], []).append(cell)
    for group_id, group_cells in groups.items():
        reference = next(
            (
                cell for cell in group_cells
                if all(cell[axis] == value for axis, value in REFERENCE_AXES.items())
            ),
            None,
        )
        reference_hash = (
            (reference or {}).get("game", {}).get("tree_hash")
        )
        reference_ranges = (
            (reference or {}).get("game", {}).get("range_hashes")
        )
        if reference is None or reference_hash is None:
            continue
        for cell in group_cells:
            if cell.get("status") != "measured":
                continue
            game = cell.get("game") or {}
            if game.get("tree_hash") != reference_hash:
                cell["invalid_reasons"].append(
                    "game_hash_mismatch:tree_hash"
                )
            if game.get("range_hashes") != reference_ranges:
                cell["invalid_reasons"].append(
                    "game_hash_mismatch:range_hashes"
                )
            cell["invalid_reasons"] = sorted(set(cell["invalid_reasons"]))
            cell["valid"] = not cell["invalid_reasons"]


def _apply_parity(cells: list[dict[str, Any]]) -> None:
    """Compare every measured cell with its group's CPU FP64 reference."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for cell in cells:
        groups.setdefault(cell["group_id"], []).append(cell)
    for group_cells in groups.values():
        reference = None
        for cell in group_cells:
            if (cell.get("status") == "measured" and
                    all(cell.get(axis) == value
                        for axis, value in REFERENCE_AXES.items())):
                reference = cell
                break
        if reference is None:
            for cell in group_cells:
                if cell.get("status") == "measured":
                    cell["invalid_reasons"].append("reference_not_measured")
                    cell["invalid_reasons"] = sorted(set(cell["invalid_reasons"]))
                    cell["valid"] = False
                    cell["metrics"]["parity_ok"] = False
            continue
        ref_metrics = reference.get("metrics") or {}
        if not reference.get("valid"):
            for cell in group_cells:
                if cell is reference or cell.get("status") != "measured":
                    continue
                cell["invalid_reasons"].append("reference_invalid")
                cell["invalid_reasons"] = sorted(set(cell["invalid_reasons"]))
                cell["valid"] = False
                cell["metrics"]["parity_ok"] = False
            continue
        ref_exploit = (
            ref_metrics.get("certificate_exploitability_mbb_per_game") or {}
        ).get("median")
        ref_nash = (
            ref_metrics.get("certificate_nash_conv_chips") or {}
        ).get("median")
        for cell in group_cells:
            if cell.get("status") != "measured":
                continue
            if cell is reference:
                cell["metrics"]["parity_ok"] = True
                continue
            reasons: list[str] = []
            if ref_exploit is None or ref_nash is None:
                reasons.append("reference_metrics_missing")
            for run in cell.get("runs", []):
                cert_metrics = run.get("certificate_metrics")
                if not isinstance(cert_metrics, dict):
                    continue
                if ref_exploit is not None:
                    reasons.extend(parity_reasons(
                        "vs_reference_exploitability",
                        cert_metrics["exploitability_mbb_per_game"],
                        ref_exploit,
                    ))
                if ref_nash is not None:
                    reasons.extend(parity_reasons(
                        "vs_reference_nash_conv",
                        cert_metrics["nash_conv_chips"],
                        ref_nash,
                    ))
            if reasons:
                cell["invalid_reasons"] = sorted(
                    set(cell["invalid_reasons"] + reasons)
                )
                cell["valid"] = False
                cell["metrics"]["parity_ok"] = False
            else:
                cell["metrics"]["parity_ok"] = True


def finalize_cells(cells: list[dict[str, Any]]) -> dict[str, Any]:
    """Run group-level checks and build the ranking/summary sections."""
    _normalize_game_hashes(cells)
    _apply_parity(cells)
    groups: dict[str, list[dict[str, Any]]] = {}
    for cell in cells:
        groups.setdefault(cell["group_id"], []).append(cell)
    ranking_groups: list[dict[str, Any]] = []
    comparisons: list[dict[str, Any]] = []
    for group_id, group_cells in groups.items():
        reference = None
        for cell in group_cells:
            if all(cell.get(axis) == value
                   for axis, value in REFERENCE_AXES.items()):
                reference = cell
                break
        for cell in group_cells:
            diffs = axes_difference(cell)
            cell["axes_differing_from_reference"] = diffs
            if not diffs:
                cell["comparison_class"] = "reference"
            elif len(diffs) > 1:
                cell["comparison_class"] = "multi_axis"
            elif "backend" in diffs:
                cell["comparison_class"] = "cross_backend"
            else:
                cell["comparison_class"] = "within_device"
        group_ranking = rank_group(reference, group_cells)
        group_ranking["group_id"] = group_id
        ranking_groups.append(group_ranking)
        for row in group_ranking["ranking"]:
            if row["cell_id"] == (
                reference.get("cell_id") if reference else None
            ):
                continue
            comparisons.append({
                "group_id": group_id,
                **row,
            })
    valid_cells = [cell for cell in cells if cell.get("valid")]
    measured_cells = [cell for cell in cells if cell.get("status") == "measured"]
    unsupported_cells = [
        cell for cell in cells if cell.get("status") == "unsupported"
    ]
    failed_cells = [cell for cell in cells if cell.get("status") == "failed"]
    winners = [
        group["winner"] for group in ranking_groups
        if isinstance(group.get("winner"), dict)
    ]
    return {
        "ranking": {
            "metric": "certified_end_to_end_seconds_median",
            "direction": "lower_is_better",
            "rule": (
                "only valid cells with a reached target, a certified "
                "frozen policy, parity within tolerance, a fixed game hash, "
                "memory below the gate and at most one acceleration axis "
                "different from the CPU FP64 reference are ranked"
            ),
            "groups": ranking_groups,
            "valid_cells_never_excluded_silently": True,
        },
        "comparisons": comparisons,
        "summary": {
            "cells": len(cells),
            "measured_cells": len(measured_cells),
            "valid_cells": len(valid_cells),
            "invalid_cells": len(cells) - len(valid_cells) - len(unsupported_cells),
            "unsupported_cells": len(unsupported_cells),
            "failed_cells": len(failed_cells),
            "group_count": len(ranking_groups),
            "winner_count": len(winners),
            "winners": winners,
            "reference_cells": [
                cell["cell_id"] for cell in cells
                if all(cell.get(axis) == value
                       for axis, value in REFERENCE_AXES.items())
            ],
            "accelerated_comparison_count": len(comparisons),
            "invalid_cell_ids": [
                cell["cell_id"] for cell in cells
                if cell.get("status") != "unsupported" and not cell.get("valid")
            ],
            "unsupported_cell_ids": [
                cell["cell_id"] for cell in unsupported_cells
            ],
            "note": (
                "invalid, unsupported, failed, uncertified, missed-target or "
                "multi-axis cells are excluded from ranking; raw metrics stay "
                "in the per-cell records"
            ),
        },
    }


def render_markdown(document: dict[str, Any]) -> str:
    lines = [
        f"# PLO4 cross-backend matrix ({document['schema']})",
        "",
        f"cells: {document['summary']['cells']} "
        f"(valid {document['summary']['valid_cells']}, "
        f"unsupported {document['summary']['unsupported_cells']}, "
        f"failed {document['summary']['failed_cells']})",
        "",
    ]
    for group in document["ranking"]["groups"]:
        lines.append(f"## {group['group_id']}")
        winner = group.get("winner")
        if winner:
            lines.append(
                f"- winner: {winner['cell_id']} "
                f"({winner['backend']}, {winner['simd_kernel']}, "
                f"{winner['precision']}, "
                f"{winner['certified_end_to_end_seconds_median']:.6f} s)"
            )
        else:
            lines.append("- winner: none (no eligible valid cell)")
        if group["excluded"]:
            lines.append(
                f"- excluded cells: {len(group['excluded'])}"
            )
        lines.append("")
    return "\n".join(lines)


def run(options: argparse.Namespace) -> int:
    _validate_options(options)
    output = Path(options.output) if options.output else Path(
        "build/plo4-cross-backend-matrix.json"
    )
    output.parent.mkdir(parents=True, exist_ok=True)
    solver = Path(options.solver).resolve()
    if not solver.is_file():
        print(f"missing solver: {solver}", file=sys.stderr)
        return 2
    certify = (
        Path(options.certify).resolve() if options.certify
        else solver.with_name("pe-plo4-certify")
    )
    if not certify.is_file():
        print(f"missing certifier: {certify}", file=sys.stderr)
        return 2
    repo = Path(options.repo).resolve()
    if not repo.is_dir():
        repo = Path.cwd()

    try:
        capabilities = probe_capabilities(solver, repo)
        spots = [probe.spot_by_id(identifier) for identifier in options.spot]
        cells, reference_by_group = build_cells(options, spots, capabilities)
    except MatrixError as exc:
        print(f"matrix setup failed: {exc}", file=sys.stderr)
        return 1

    with tempfile.TemporaryDirectory(prefix="pe627-matrix-") as raw_tmp:
        workdir = Path(raw_tmp)
        range_files: dict[tuple[str, int], tuple[Path, Path, dict[str, Any]]] = {}
        spots_by_id = {spot["id"]: spot for spot in spots}
        for cell in cells:
            spot = spots_by_id[cell["spot"]]
            execute_cell(
                cell, spot, options, solver=solver, certify=certify,
                repo=repo, capabilities=capabilities, workdir=workdir,
                range_files=range_files,
            )

    final = finalize_cells(cells)
    environment = collect_environment(
        options, solver, certify, repo, capabilities
    )
    kernel_throughput = None
    if options.compute_bench:
        bench = Path(options.compute_bench).resolve()
        if bench.is_file():
            kernel_throughput = run_kernel_throughput(
                bench, repo,
                list(options.simd_kernels or ["scalar", "auto"]),
                list(options.threads or [1]),
            )
        else:
            kernel_throughput = {
                "schema": "pe-plo4-corner-kernel-throughput/v1",
                "available": False,
                "reason": f"missing compute benchmark: {bench}",
                "probes": [],
            }
        if kernel_throughput is not None:
            kernel_throughput["available"] = (
                kernel_throughput.get("available", True)
            )
    document = {
        "schema": SCHEMA,
        "issue": ISSUE,
        "related_issues": list(RELATED_ISSUES),
        "environment": environment,
        "tolerances": tolerance_policy(),
        "resource_gates": {
            "memory_budget_mib": options.memory_budget_mib,
            "memory_budget_bytes": options.memory_budget_mib * 1024.0 * 1024.0,
            "peak_rss_required": True,
            "source": "issue #285 256 MiB process-memory budget",
        },
        "fixture": {
            "game": "heads-up PLO4 river",
            "tree": dict(TREE_FIXTURE),
            "range_generator": {
                "kind": "deterministic-plo4-river-ranges/v1",
                "note": "see each cell.range_spec for the exact width",
            },
            "game_hash_rule": (
                "tree_hash and ordered range_hashes must match the CPU FP64 "
                "reference inside every comparison group"
            ),
        },
        "cells": cells,
        "ranking": final["ranking"],
        "comparisons": final["comparisons"],
        "summary": final["summary"],
        "kernel_throughput": kernel_throughput,
        "verification": {
            "independent_best_response": "pe-plo4-certify CPU FP64 exact BR",
            "frozen_strategy": "each measured cell writes a frozen profile",
            "parity_tolerance": tolerance_policy(),
            "invalid_cells_never_ranked": True,
            "timings_not_ci_blocking": True,
        },
    }
    with output.open("w", encoding="utf-8") as stream:
        json.dump(document, stream, indent=2, sort_keys=True)
        stream.write("\n")
    print(render_markdown(document))
    print(f"wrote {output}")
    return 0 if any(cell.get("valid") for cell in cells) else 1


if __name__ == "__main__":
    raise SystemExit(
        "run through benchmarks/solver/plo4_time_to_target.py --matrix"
    )
