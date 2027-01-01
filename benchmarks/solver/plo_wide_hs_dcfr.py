"""Compare fixed and scheduled DCFR in the bounded wide PLO river game."""
import argparse
import hashlib
import json
import multiprocessing
import os
import platform
import resource
import subprocess
import sys
import time
from pathlib import Path

from benchmarks.solver import plo_wide_time_to_quality as wide
import numpy as np

METHODS = ("dcfr", "hs-dcfr-15", "hs-dcfr-30")
HORIZON = 1000


def hardware():
    cpu = platform.processor() or None
    memory = None
    if sys.platform == "darwin":
        try:
            cpu = subprocess.check_output(["sysctl", "-n", "machdep.cpu.brand_string"],
                                          text=True, timeout=5).strip() or cpu
            memory = int(subprocess.check_output(["sysctl", "-n", "hw.memsize"],
                                                 text=True, timeout=5))
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    if memory is None:
        try:
            memory = os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
        except (AttributeError, OSError, ValueError):
            pass
    return {"machine": platform.machine(), "cpu_model": cpu, "logical_cores": os.cpu_count(),
            "physical_memory_bytes": memory, "workers_per_case": 1, "blas_threads": 1}


def feasibility(combos):
    estimate = 40 * combos * combos
    return {"estimated_peak_matrix_bytes": estimate,
            "status": ("unsupported_memory_budget" if estimate > wide.MEMORY_BUDGET
                       else "measured")}


def parameters(method, iteration, horizon=HORIZON):
    if method not in METHODS or iteration < 1 or horizon < 1:
        raise ValueError("invalid DCFR schedule")
    if method == "dcfr":
        return 1.5, 0., 2.
    progress = min(iteration / horizon, 1.)
    gamma = 15. if method == "hs-dcfr-15" else 30.
    return 1. + 3.*progress, -1. - 2.*progress, gamma - 5.*progress


def discount(iteration, exponent):
    powered = iteration ** exponent
    return powered / (powered + 1.)


def solve(j, m, method, checkpoints, horizon=HORIZON):
    if (method not in METHODS or horizon < 1 or not checkpoints or checkpoints[0] < 1
            or tuple(sorted(set(checkpoints))) != tuple(checkpoints)):
        raise ValueError("invalid schedule or checkpoints")
    n = len(j)
    regrets = [np.zeros((2, n)) for _ in range(4)]
    averages = [np.zeros((2, n)) for _ in range(4)]
    records, solve_seconds, verify_seconds = [], 0., 0.
    initial_matvecs = getattr(j, "matvec_count", None)
    verification_matvecs = 0
    for t in range(1, max(checkpoints) + 1):
        start = time.perf_counter()
        alpha, beta, gamma = parameters(method, t, horizon)
        pos, neg = discount(t, alpha), discount(t, beta)
        weight = (t / (t + 1.)) ** gamma
        x, y, z, w = [wide.policy(r) for r in regrets]
        for avg, p, reach in zip(averages, (x, y, z, w), (1., 1., x, 1.)):
            avg[0] += weight*reach*p
            avg[1] += weight*reach*(1-p)
        qs = ((m @ y + z*(-5*(j @ (1-y))) + (1-z)*3*(m @ (1-y)),
               5*(j @ w) + 3*(m @ (1-w))),
              (-(m.T @ x), 5*(j.T @ (x*z)) - 3*(m.T @ (x*(1-z)))),
              (-5*(j @ (1-y)), 3*(m @ (1-y))),
              (-5*(j.T @ (1-x)), -3*(m.T @ (1-x))))
        for r, (a, b), p in zip(regrets, qs, (x, y, z, w)):
            v = p*a + (1-p)*b
            r *= np.where(r >= 0, pos, neg)
            r[0] += a-v
            r[1] += b-v
        solve_seconds += time.perf_counter()-start
        if t in checkpoints:
            start = time.perf_counter()
            before = getattr(j, "matvec_count", None)
            avg = [np.divide(a[0], a.sum(axis=0), out=np.full(n, .5),
                             where=a.sum(axis=0)>0) for a in averages]
            q = wide.quality(j, m, avg)
            verify_seconds += time.perf_counter()-start
            records.append({"iteration": t, "parameters": [alpha, beta, gamma],
                            "solve_seconds": solve_seconds,
                            "verification_seconds": verify_seconds, **q})
            if initial_matvecs is not None:
                verification_matvecs += j.matvec_count - before
                records[-1].update(
                    terminal_matvecs_during_solve=j.matvec_count - initial_matvecs - verification_matvecs,
                    terminal_matvecs_during_verification=verification_matvecs)
    hits = {}
    for target in wide.TARGETS:
        hit = next((r for r in records if r["exploitability_bb"] <= 10*target), None)
        hits[str(target)] = ({k: hit[k] for k in ("iteration", "solve_seconds",
                                                  "verification_seconds")} if hit else None)
    result = {"checkpoints": records, "targets_pot_fraction": hits,
            "stopping_reason": "fixed_horizon", "iterations": max(checkpoints),
            "precision": "float64", "infosets": 4*n,
            "terminal_evaluations_during_solve": 0,
            "dense_matvecs_during_solve": 12*max(checkpoints),
            "storage_bytes": {"joint": j.nbytes, "showdown": m.nbytes,
                              "averages": sum(a.nbytes for a in averages),
                              "regrets": sum(r.nbytes for r in regrets)}}
    if initial_matvecs is not None:
        result.update(terminal_matvecs_during_solve=records[-1]["terminal_matvecs_during_solve"],
                      terminal_matvecs_during_verification=verification_matvecs)
    return result


def worker(pipe, library, data, n, method, checkpoints, repeats):
    try:
        start = time.perf_counter()
        j, m, meta = wide.matrices(wide.bind_rank(library), data, n)
        setup = time.perf_counter()-start
        runs = [solve(j, m, method, checkpoints) for _ in range(repeats)]
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        pipe.send((True, {"meta": meta, "showdown_pairs_precomputed": meta["legal_pairs"],
                          "setup_seconds": setup, "runs": runs,
                          "peak_rss_bytes": int(peak if sys.platform == "darwin" else peak*1024)}))
    except Exception as exc:
        pipe.send((False, repr(exc)))
    finally:
        pipe.close()


def isolated(library, data, n, method, checkpoints, repeats):
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=worker, args=(send, str(library), data, n, method,
                                              checkpoints, repeats))
    process.start()
    send.close()
    try:
        ok, result = receive.recv()
    finally:
        receive.close()
        process.join()
    if not ok or process.exitcode:
        raise RuntimeError(f"worker failed: {result}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rank-library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    cases = []
    for width in (5, 6):
        for board in wide.BOARDS:
            data = wide.fixture(board, width, 2000)
            for n in wide.SIZES:
                gate = feasibility(n)
                if gate["status"] != "measured":
                    cases.append({"hole_cards": width, "board": board, "combos": n, **gate})
                    continue
                checkpoints = (8, 32, 128, 256, 512, 1024) if n == 512 else (8, 32, 128, 256)
                results = {method: isolated(args.rank_library.resolve(), data, n, method,
                                            checkpoints, args.repeats) for method in METHODS}
                fixture_hash = hashlib.sha256(json.dumps(
                    data, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
                cases.append({"hole_cards": width, "board": board, "combos": n, **gate,
                              "fixture_sha256": fixture_hash,
                              "methods": results, "summaries": {
                                  method: wide.summarize(result["runs"])
                                  for method, result in results.items()}})
    report = {"schema": "pe-plo-wide-hs-dcfr/v1", "platform": platform.platform(),
              "python": platform.python_version(), "numpy": np.__version__,
              "hardware": hardware(),
              "game": {"pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
                       "tree": "check/bet-pot, check/bet-pot, fold/call; no raises",
                       "prior": "product of seat weights conditioned on disjoint hands"},
              "terminal_count_scope": "showdown pairs precomputed once per case/method; solve uses dense matvecs",
              "rank_library_sha256": hashlib.sha256(args.rank_library.read_bytes()).hexdigest(),
              "horizon": HORIZON, "repeats": args.repeats,
              "memory_budget_bytes": wide.MEMORY_BUDGET,
              "schedule": "progress=min(t/horizon,1); alpha=1+3p; beta=-1-2p; gamma=15 or 30 minus 5p",
              "update": "discount old regrets by sign then add advantage; average delta weighted (t/(t+1))^gamma",
              "scope": "bounded simultaneous research traversal; exact legal BR; RSS per case and method",
              "metric": "NashConv/2 in BB; targets are fractions of initial 10 BB pot",
              "repetitions": "deterministic fixture and solver; repeated wall timings", "cases": cases}
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
