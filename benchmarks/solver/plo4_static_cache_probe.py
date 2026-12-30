#!/usr/bin/env python3
"""Compare full, static-layout and delta C operators on live CFR traces."""
import argparse
import ctypes as C
import hashlib
import json
import math
import platform
import resource
import statistics
import sys
import time
from pathlib import Path

from plo4_delta_cfr_trace_probe import (DeltaMetrics, F64, I64, MASKS, REACH, STRENGTH,
                                       U64, Vec, bind_library, board_mask, check_status,
                                       load_trace)


def prefix_error_bound(reach, width, pot):
    """Conservative absolute roundoff estimate for finite, normal arithmetic.

    The prefix contains at most R = len(reach)*2**width additions and
    has absolute magnitude at most B = 2**width*sum(reach). Each query
    combines at most four prefixes. The final reduction has at most
    8*2**width additional operations along any dependency path.
    """
    q = 1 << width
    u = sys.float_info.epsilon
    steps = len(reach)*q + 8*q + 16
    if steps*u >= 1:
        raise ValueError("roundoff estimate unavailable")
    gamma = steps*u / (1-steps*u)
    mass = 4*q*q*math.fsum(reach)*gamma
    return mass*pot, mass


def bind_static(path):
    lib = C.CDLL(str(path))
    lib.static_cache_create.argtypes = [MASKS, STRENGTH, C.c_size_t, MASKS, STRENGTH,
                                       C.c_size_t, U64, C.c_uint]
    lib.static_cache_create.restype = C.c_void_p
    lib.static_cache_update.argtypes = [C.c_void_p, REACH, F64, REACH, REACH]
    lib.static_cache_update.restype = C.c_int
    lib.static_cache_bytes.argtypes = [C.c_void_p]
    lib.static_cache_bytes.restype = C.c_size_t
    lib.static_cache_destroy.argtypes = [C.c_void_p]
    return lib


def replay(native, static, meta, events):
    n = meta["combos"]
    masks = [(U64 * n)(*map(int, p["masks"])) for p in meta["players"]]
    ranks = [(I64 * n)(*map(int, p["strength"])) for p in meta["players"]]
    reaches = [[(F64 * n)(*map(float, r)) for r in e["reach"]] for e in events]
    dead = board_mask(meta["board"])

    def run(method):
        outputs = [[((F64 * n)(), (F64 * n)()) for _ in range(2)] for _ in events]
        operators, resident, setup = {}, 0, 0.
        started = time.perf_counter()
        try:
            for eidx, event in enumerate(events):
                pot = float(event["pot"])
                for hero in range(2):
                    share, mass = outputs[eidx][hero]
                    reach = reaches[eidx][1 - hero]
                    if method == "full":
                        v = Vec(share, n)
                        check_status(native.pe_showdown_wide_mass(
                            masks[hero], ranks[hero], n, masks[1-hero], ranks[1-hero],
                            reach, n, dead, pot, 4, C.byref(v), mass, None), "full")
                    elif method == "static":
                        if hero not in operators:
                            before = time.perf_counter()
                            op = static.static_cache_create(masks[hero], ranks[hero], n,
                                masks[1-hero], ranks[1-hero], n, dead, 4)
                            setup += time.perf_counter() - before
                            if not op:
                                raise RuntimeError("static cache allocation failed")
                            operators[hero] = op
                            resident += static.static_cache_bytes(op)
                        check_status(static.static_cache_update(operators[hero], reach,
                                     pot, share, mass), "static")
                    else:
                        key = (hero, event["terminal_ordinal"], pot)
                        if key not in operators:
                            op = C.c_void_p()
                            before = time.perf_counter()
                            check_status(native.pe_showdown_delta_create(C.byref(op),
                                masks[hero], ranks[hero], n, masks[1-hero], ranks[1-hero],
                                n, reach, dead, pot, 4, None), "delta create")
                            setup += time.perf_counter() - before
                            operators[key] = op
                        else:
                            check_status(native.pe_showdown_delta_update(operators[key], reach),
                                         "delta update")
                        metrics = DeltaMetrics()
                        check_status(native.pe_showdown_delta_snapshot(operators[key], share, n,
                                     mass, n, C.byref(metrics)), "delta snapshot")
            elapsed = time.perf_counter() - started
            if method == "delta":
                for op in operators.values():
                    metrics = DeltaMetrics()
                    scratch = (F64 * n)()
                    check_status(native.pe_showdown_delta_snapshot(op, scratch, n, scratch, n,
                                 C.byref(metrics)), "delta metrics")
                    resident += metrics.resident_bytes
            return outputs, {"seconds": elapsed, "setup_seconds": setup,
                             "resident_bytes": resident, "operators": len(operators)}
        finally:
            for op in operators.values():
                if method == "static":
                    static.static_cache_destroy(op)
                elif method == "delta":
                    native.pe_showdown_delta_destroy(op)

    return run


def campaign(native, static, path, repeats):
    meta, events = load_trace(path)
    run = replay(native, static, meta, events)
    # Warm all paths, then rotate order across repetitions.
    methods = ("full", "static", "delta")
    timings = {m: [] for m in methods}
    for m in methods:
        run(m)
    max_error = [0., 0.]
    for repeat in range(repeats):
        order = methods[repeat % 3:] + methods[:repeat % 3]
        outputs = {}
        for m in order:
            outputs[m], timing = run(m)
            timings[m].append(timing)
        for m in ("static", "delta"):
            for eidx, (reference, candidate) in enumerate(zip(outputs["full"], outputs[m])):
                for hero, (ref_pair, cand_pair) in enumerate(zip(reference, candidate)):
                    bound = prefix_error_bound(events[eidx]["reach"][1-hero], 4,
                                               float(events[eidx]["pot"]))
                    for axis, (a, b) in enumerate(zip(ref_pair, cand_pair)):
                        for x, y in zip(a, b):
                            error = abs(x-y)
                            max_error[axis] = max(max_error[axis], error)
                            if not math.isfinite(error) or error > 1e-8 * (1 + abs(x)):
                                raise ArithmeticError(f"{m} disagrees with full sweep")
                            if m == "static" and error > bound[axis] + 1e-8 * (1 + abs(x)):
                                raise ArithmeticError("static error exceeds roundoff estimate")
    return {"trace_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
            "algorithm": meta["algorithm"], "schedule": meta["dcfr_schedule"],
            "board": meta["board"], "combos": meta["combos"], "seed": meta["seed"],
            "events": len(events), "repeats": repeats, "max_share_mass_error": max_error,
            "methods": {m: {"runs": rows, "median_seconds":
                        statistics.median(r["seconds"] for r in rows)}
                        for m, rows in timings.items()}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--solver-library", type=Path, required=True)
    parser.add_argument("--static-library", type=Path, required=True)
    parser.add_argument("--trace", type=Path, action="append", required=True)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    native = bind_library(args.solver_library.resolve())
    static = bind_static(args.static_library.resolve())
    report = {"schema": "plo4-static-cache-probe/v1", "platform": platform.platform(),
              "scope": "C operators; total replay includes setup and output writes",
              "solver_library_sha256": hashlib.sha256(args.solver_library.read_bytes()).hexdigest(),
              "static_library_sha256": hashlib.sha256(args.static_library.read_bytes()).hexdigest(),
              "cases": [campaign(native, static, p, args.repeats) for p in args.trace]}
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report["process_peak_rss_bytes"] = int(peak if sys.platform == "darwin" else peak * 1024)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, sort_keys=True)
        out.write("\n")


if __name__ == "__main__":
    main()
