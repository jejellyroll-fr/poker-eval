#!/usr/bin/env python3
"""Replay live PLO4 CFR reach JSONL through the full and delta operators."""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import math
import platform
import resource
import statistics
import sys
import time
from pathlib import Path
from typing import Any


class Vec(ctypes.Structure):
    _fields_ = [("v", ctypes.POINTER(ctypes.c_double)), ("n", ctypes.c_size_t)]


class DeltaConfig(ctypes.Structure):
    _fields_ = [("max_incremental_fraction", ctypes.c_double)]


class DeltaMetrics(ctypes.Structure):
    _fields_ = [
        ("update_count", ctypes.c_uint64),
        ("rebuild_count", ctypes.c_uint64),
        ("changed_opponents_total", ctypes.c_uint64),
        ("compatible_pairs_total", ctypes.c_uint64),
        ("changed_opponents_last_update", ctypes.c_uint64),
        ("compatible_pairs_last_update", ctypes.c_uint64),
        ("rebuilt_last_update", ctypes.c_int),
        ("changed_fraction_last_update", ctypes.c_double),
        ("incremental_fraction_threshold", ctypes.c_double),
        ("resident_bytes", ctypes.c_size_t),
        ("peak_transient_bytes", ctypes.c_size_t),
        ("max_share_error_bound", ctypes.c_double),
        ("max_mass_error_bound", ctypes.c_double),
    ]


U64 = ctypes.c_uint64
I64 = ctypes.c_int64
F64 = ctypes.c_double
MASKS = ctypes.POINTER(U64)
STRENGTH = ctypes.POINTER(I64)
REACH = ctypes.POINTER(F64)


def load_trace(path: Path) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    with path.open(encoding="utf-8") as source:
        rows = [json.loads(line) for line in source if line.strip()]
    if not rows or rows[0].get("schema") != "pe-plo4-cfr-reaches/v1":
        raise ValueError(f"{path}: unsupported or missing trace metadata")
    metadata, events = rows[0], rows[1:]
    if not events:
        raise ValueError(f"{path}: trace has no showdown events")
    combos = metadata["combos"]
    if any(len(player["masks"]) != combos for player in metadata["players"]):
        raise ValueError(f"{path}: metadata combo widths do not match")
    if any(any(len(reach) != combos for reach in event["reach"]) for event in events):
        raise ValueError(f"{path}: event reach widths do not match")
    return metadata, events


def board_mask(board: str) -> int:
    ranks = "23456789TJQKA"
    suits = "cdhs"
    cards = [board[index : index + 2] for index in range(0, len(board), 2)]
    if len(board) != 10 or len(cards) != 5:
        raise ValueError("trace board must contain five two-character cards")
    result = 0
    for card in cards:
        rank = ranks.find(card[0])
        suit = suits.find(card[1])
        if rank < 0 or suit < 0:
            raise ValueError(f"invalid card in trace board: {card}")
        bit = 1 << (rank + 13 * suit)
        if result & bit:
            raise ValueError(f"duplicate card in trace board: {card}")
        result |= bit
    return result


def bind_library(library_path: Path) -> ctypes.CDLL:
    lib = ctypes.CDLL(str(library_path))
    lib.pe_showdown_wide_mass.argtypes = [
        MASKS,
        STRENGTH,
        ctypes.c_size_t,
        MASKS,
        STRENGTH,
        REACH,
        ctypes.c_size_t,
        U64,
        F64,
        ctypes.c_uint,
        ctypes.POINTER(Vec),
        REACH,
        ctypes.c_void_p,
    ]
    lib.pe_showdown_wide_mass.restype = ctypes.c_int
    lib.pe_showdown_delta_create.argtypes = [
        ctypes.POINTER(ctypes.c_void_p),
        MASKS,
        STRENGTH,
        ctypes.c_size_t,
        MASKS,
        STRENGTH,
        ctypes.c_size_t,
        REACH,
        U64,
        F64,
        ctypes.c_uint,
        ctypes.POINTER(DeltaConfig),
    ]
    lib.pe_showdown_delta_create.restype = ctypes.c_int
    lib.pe_showdown_delta_update.argtypes = [ctypes.c_void_p, REACH]
    lib.pe_showdown_delta_update.restype = ctypes.c_int
    lib.pe_showdown_delta_snapshot.argtypes = [
        ctypes.c_void_p,
        REACH,
        ctypes.c_size_t,
        REACH,
        ctypes.c_size_t,
        ctypes.POINTER(DeltaMetrics),
    ]
    lib.pe_showdown_delta_snapshot.restype = ctypes.c_int
    lib.pe_showdown_delta_destroy.argtypes = [ctypes.c_void_p]
    return lib


def check_status(status: int, operation: str) -> None:
    if status != 0:
        raise RuntimeError(f"{operation} failed with pe_solver_status={status}")


def one_replay(lib: ctypes.CDLL, metadata: dict[str, Any], events: list[dict[str, Any]],
               *, delta_first: bool = False) -> dict[str, Any]:
    combos = metadata["combos"]
    masks = [
        (U64 * combos)(*(int(value) for value in player["masks"]))
        for player in metadata["players"]
    ]
    strengths = [
        (I64 * combos)(*(int(value) for value in player["strength"]))
        for player in metadata["players"]
    ]
    reaches = [
        [(F64 * combos)(*(float(value) for value in event["reach"][player])) for player in range(2)]
        for event in events
    ]
    output_storage = [
        [((F64 * combos)(), (F64 * combos)()) for _ in range(2)]
        for _ in events
    ]
    dead = board_mask(metadata["board"])

    def run_full() -> float:
        start = time.perf_counter()
        for event_index, event in enumerate(events):
            for hero in range(2):
                shares, masses = output_storage[event_index][hero]
                values = Vec(shares, combos)
                check_status(
                    lib.pe_showdown_wide_mass(
                        masks[hero], strengths[hero], combos, masks[1 - hero],
                        strengths[1 - hero], reaches[event_index][1 - hero], combos,
                        dead, float(event["pot"]), 4, ctypes.byref(values), masses, None,
                    ), "full sweep",
                )
        return time.perf_counter() - start

    full_seconds = None if delta_first else run_full()

    operators: dict[tuple[int, float, int], ctypes.c_void_p] = {}
    # Keep snapshots for validation after timing. Reusing the same metrics
    # object also aliases final_metrics across operators, corrupting totals.
    delta_storage = [
        [((F64 * combos)(), (F64 * combos)(), DeltaMetrics()) for _ in range(2)]
        for _ in events
    ]
    fractions: list[float] = []
    final_metrics: dict[tuple[int, float, int], DeltaMetrics] = {}
    max_share_error = 0.0
    max_mass_error = 0.0
    max_share_bound = 0.0
    max_mass_bound = 0.0
    start = time.perf_counter()
    try:
        for event_index, event in enumerate(events):
            for hero in range(2):
                key = (int(event["terminal_ordinal"]), float(event["pot"]), hero)
                opponent_reach = reaches[event_index][1 - hero]
                operator = operators.get(key)
                if operator is None:
                    operator = ctypes.c_void_p()
                    check_status(
                        lib.pe_showdown_delta_create(
                            ctypes.byref(operator),
                            masks[hero],
                            strengths[hero],
                            combos,
                            masks[1 - hero],
                            strengths[1 - hero],
                            combos,
                            opponent_reach,
                            dead,
                            float(event["pot"]),
                            4,
                            None,
                        ),
                        "delta create",
                    )
                    operators[key] = operator
                else:
                    check_status(lib.pe_showdown_delta_update(operator, opponent_reach), "delta update")
                delta_shares, delta_masses, metrics = delta_storage[event_index][hero]
                check_status(
                    lib.pe_showdown_delta_snapshot(
                        operator,
                        delta_shares,
                        combos,
                        delta_masses,
                        combos,
                        ctypes.byref(metrics),
                    ),
                    "delta snapshot",
                )
                if (not math.isfinite(metrics.max_share_error_bound) or
                        not math.isfinite(metrics.max_mass_error_bound) or
                        metrics.max_share_error_bound < 0 or metrics.max_mass_error_bound < 0):
                    raise AssertionError("invalid delta error bound")
                final_metrics[key] = metrics
                max_share_bound = max(max_share_bound, metrics.max_share_error_bound)
                max_mass_bound = max(max_mass_bound, metrics.max_mass_error_bound)
                if metrics.update_count:
                    fractions.append(metrics.changed_fraction_last_update)
    finally:
        for operator in operators.values():
            lib.pe_showdown_delta_destroy(operator)
    delta_seconds = time.perf_counter() - start
    if delta_first:
        full_seconds = run_full()
    # Validation is deliberately outside both timed operator paths.
    for event_index in range(len(events)):
        for hero in range(2):
            delta_shares, delta_masses, metrics = delta_storage[event_index][hero]
            exact_shares, exact_masses = output_storage[event_index][hero]
            for combo in range(combos):
                share_error = abs(delta_shares[combo] - exact_shares[combo])
                mass_error = abs(delta_masses[combo] - exact_masses[combo])
                if not math.isfinite(share_error) or not math.isfinite(mass_error):
                    raise AssertionError("non-finite replay output")
                max_share_error = max(max_share_error, share_error)
                max_mass_error = max(max_mass_error, mass_error)
                if share_error > metrics.max_share_error_bound or mass_error > metrics.max_mass_error_bound:
                    raise AssertionError(
                        f"delta exceeded its reported bound at event {event_index}, hero {hero}, combo {combo}"
                    )
    return {
        "full_seconds": full_seconds,
        "delta_seconds": delta_seconds,
        "speedup": full_seconds / delta_seconds if delta_seconds else None,
        "median_changed_fraction": statistics.median(fractions) if fractions else 0.0,
        "operator_resident_bytes": sum(metric.resident_bytes for metric in final_metrics.values()),
        "operator_peak_transient_bytes": max(
            (metric.peak_transient_bytes for metric in final_metrics.values()), default=0
        ),
        "rebuild_count": sum(metric.rebuild_count for metric in final_metrics.values()),
        "update_count": sum(metric.update_count for metric in final_metrics.values()),
        "max_share_error": max_share_error,
        "max_mass_error": max_mass_error,
        "max_share_error_bound": max_share_bound,
        "max_mass_error_bound": max_mass_bound,
        "operator_count": len(operators),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True, help="libpoker_solver shared library")
    parser.add_argument("--trace", action="append", type=Path, required=True, help="reach JSONL; repeat for each algorithm")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--warmups", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1 or args.warmups < 0:
        parser.error("--repeats must be positive and --warmups nonnegative")

    lib = bind_library(args.library.resolve())
    reports = []
    for path in args.trace:
        metadata, events = load_trace(path)
        for i in range(args.warmups):
            one_replay(lib, metadata, events, delta_first=bool(i % 2))
        runs = [one_replay(lib, metadata, events, delta_first=bool(i % 2))
                for i in range(args.repeats)]
        reports.append(
            {
                "trace": path.name,
                "trace_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
                "algorithm": metadata["algorithm"],
                "dcfr_schedule": metadata["dcfr_schedule"],
                "dcfr_horizon": metadata["dcfr_horizon"],
                "seed": metadata["seed"],
                "board": metadata["board"],
                "combos": metadata["combos"],
                "iterations": len({int(event["iteration"]) for event in events}),
                "terminal_events": len(events),
                "paired_hero_calls": 2 * len(events),
                "median_full_seconds": statistics.median(run["full_seconds"] for run in runs),
                "median_delta_seconds": statistics.median(run["delta_seconds"] for run in runs),
                "median_speedup": statistics.median(run["speedup"] for run in runs),
                "median_changed_fraction": statistics.median(run["median_changed_fraction"] for run in runs),
                "operator_resident_bytes": runs[0]["operator_resident_bytes"],
                "operator_peak_transient_bytes": runs[0]["operator_peak_transient_bytes"],
                "rebuild_count": runs[0]["rebuild_count"],
                "update_count": runs[0]["update_count"],
                "max_share_error": max(run["max_share_error"] for run in runs),
                "max_mass_error": max(run["max_mass_error"] for run in runs),
                "max_share_error_bound": max(run["max_share_error_bound"] for run in runs),
                "max_mass_error_bound": max(run["max_mass_error_bound"] for run in runs),
                "operator_count": runs[0]["operator_count"],
                "repeats": args.repeats,
                "warmups": args.warmups,
                "timings": [{"first": "delta" if i % 2 else "full",
                             **{key: run[key] for key in ("full_seconds", "delta_seconds", "speedup")}}
                            for i, run in enumerate(runs)],
            }
        )
    report = {"schema": "pe-plo4-delta-cfr-trace-probe/v2", "reports": reports,
              "library_sha256": hashlib.sha256(args.library.read_bytes()).hexdigest(),
              "probe_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
              "platform": platform.platform(), "machine": platform.machine(),
              "timing_scope": "native calls via ctypes, including delta lifecycle and snapshots; "
                              "input preparation and cross-path validation excluded"}
    peak_rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["peak_rss_bytes"] = int(peak_rss if sys.platform == "darwin" else peak_rss * 1024)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
