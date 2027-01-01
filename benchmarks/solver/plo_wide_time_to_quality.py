#!/usr/bin/env python3
"""Bounded PLO5/6 river time-to-quality research benchmark.

The solver uses an explicit compatible-pair matrix. It is an experimental
simultaneous CFR implementation, with a matrix-based legal best response.
"""
import argparse
import ctypes as C
import gzip
import hashlib
import itertools
import multiprocessing
import json
import os
import platform
import random
import resource
import statistics
import sys
import time
from pathlib import Path

for variable in ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS",
                 "VECLIB_MAXIMUM_THREADS"):
    os.environ[variable] = "1"

import numpy as np

RANKS, SUITS = "23456789TJQKA", "cdhs"
BOARDS = ("Ks9d4c2hTs", "AhQh8c7d2s", "7c7dJcQs3h")
SIZES = (512, 2000, 10000, 25000, 40000)
CHECKPOINTS = (8, 16, 32, 64, 128, 256)
TARGETS = (.001, .0005, .0001)
MEMORY_BUDGET = 512 * 1024**2
METHODS = ("cfr+", "dcfr")


def mask(cards):
    result = 0
    for card in cards:
        bit = 1 << (RANKS.index(card[0]) + 13 * SUITS.index(card[1]))
        if result & bit:
            raise ValueError("duplicate card")
        result |= bit
    return result


def board_cards(board):
    return tuple(board[i:i+2] for i in range(0, len(board), 2))


def fixture_seed(board, width, seat):
    return 284000 + width * 100 + BOARDS.index(board) * 2 + seat


def fixture(board, width, count):
    dead = mask(board_cards(board))
    deck = [i for i in range(52) if not dead >> i & 1]
    seats = []
    for seat in range(2):
        rng = random.Random(fixture_seed(board, width, seat))
        hands, seen = [], set()
        while len(hands) < count:
            hand = sum(1 << i for i in rng.sample(deck, width))
            if hand not in seen:
                seen.add(hand)
                hands.append(hand)
        weights = [1 + ((h ^ (seat + 17)) % 7) / 7 for h in hands]
        seats.append({"masks": hands, "weights": weights})
    return {"board": board, "hole_cards": width, "seats": seats,
            "pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
            "tree": "check/bet-pot, check/bet-pot, fold/call; no raises",
            "prior": "product of seat weights conditioned on disjoint hands"}


def bind_rank(path):
    lib = C.CDLL(str(path))
    lib.wide_rank_many.argtypes = [C.POINTER(C.c_uint64), C.c_size_t, C.c_uint64,
                                   C.POINTER(C.c_int64)]
    lib.wide_rank_many.restype = C.c_int
    return lib


def ranks(lib, hands, board):
    n = len(hands)
    source = (C.c_uint64 * n)(*hands)
    out = (C.c_int64 * n)()
    if lib.wide_rank_many(source, n, board, out):
        raise ValueError("rank evaluation failed")
    return np.array(out, dtype=np.int64)


def matrices(lib, data, n):
    board = mask(board_cards(data["board"]))
    hands = [np.array(s["masks"][:n], dtype=np.uint64) for s in data["seats"]]
    weights = [np.array(s["weights"][:n], dtype=float) for s in data["seats"]]
    strength = [ranks(lib, h.tolist(), board) for h in hands]
    legal = (hands[0][:, None] & hands[1][None, :]) == 0
    joint = legal * weights[0][:, None] * weights[1][None, :]
    mass = float(joint.sum())
    if mass <= 0:
        raise ValueError("no compatible mass")
    joint /= mass
    signs = np.sign(strength[0][:, None] - strength[1][None, :])
    showdown = joint * (5 * signs)
    return joint, showdown, {"legal_pairs": int(legal.sum()), "unnormalized_mass": mass}


def policy(regrets):
    positive = np.maximum(regrets, 0)
    total = positive.sum(axis=0)
    return np.divide(positive[0], total, out=np.full_like(total, .5), where=total > 0)


def quality(j, m, p):
    x, y, z, w = p
    qf = -5 * (j @ (1-y))
    qc = 3 * (m @ (1-y))
    check = m @ y + z*qf + (1-z)*qc
    bet = 5*(j @ w) + 3*(m @ (1-w))
    root = float((x*check + (1-x)*bet).sum())
    br0 = float((np.maximum(m @ y + np.maximum(qf, qc), bet)).sum())
    ip_check = -(m.T @ x)
    ip_bet = 5*(j.T @ (x*z)) - 3*(m.T @ (x*(1-z)))
    ip_fold = -5*(j.T @ (1-x))
    ip_call = -3*(m.T @ (1-x))
    br1 = float((np.maximum(ip_check, ip_bet) + np.maximum(ip_fold, ip_call)).sum())
    exploitability = max(0., (br0+br1)/2)
    return {"oop_ev_bb": root, "unilateral_gains_bb": [max(0., br0-root), max(0., br1+root)],
            "exploitability_bb": exploitability,
            "exploitability_mbb_per_game": 1000 * exploitability}


class CountingOperator:
    """Count actual terminal products, including transposed products."""
    def __init__(self, operator, counter):
        self.operator, self.counter = operator, counter

    def __len__(self):
        return len(self.operator)

    @property
    def nbytes(self):
        return self.operator.nbytes

    @property
    def T(self):
        return CountingOperator(self.operator.T, self.counter)

    def __matmul__(self, vector):
        self.counter[0] += 1
        return self.operator @ vector


def solve(j, m, method, checkpoints=CHECKPOINTS):
    if method not in METHODS or not checkpoints or checkpoints[0] < 1:
        raise ValueError("unsupported method or checkpoints")
    counter = [0]
    j, m = CountingOperator(j, counter), CountingOperator(m, counter)
    solve_products = 0
    n = len(j)
    regrets = [np.zeros((2, n)) for _ in range(4)]
    averages = [np.zeros((2, n)) for _ in range(4)]
    records, solve_seconds, verify_seconds = [], 0., 0.
    for t in range(1, max(checkpoints)+1):
        start = time.perf_counter()
        x, y, z, w = [policy(r) for r in regrets]
        for avg, p, reach in zip(averages, (x, y, z, w), (1., 1., x, 1.)):
            weight = t if method == "cfr+" else t*t
            avg[0] += weight*reach*p
            avg[1] += weight*reach*(1-p)
        qs = ((m @ y + z*(-5*(j @ (1-y))) + (1-z)*3*(m @ (1-y)),
               5*(j @ w) + 3*(m @ (1-w))),
              (-(m.T @ x), 5*(j.T @ (x*z)) - 3*(m.T @ (x*(1-z)))),
              (-5*(j @ (1-y)), 3*(m @ (1-y))),
              (-5*(j.T @ (1-x)), -3*(m.T @ (1-x))))
        for r, (a, b), p in zip(regrets, qs, (x, y, z, w)):
            v = p*a + (1-p)*b
            if method == "dcfr":
                alpha = t**1.5 / (t**1.5+1)
                r *= np.where(r > 0, alpha, .5)
                r[0] += a-v
                r[1] += b-v
            else:
                r[0] = np.maximum(0, r[0]+a-v)
                r[1] = np.maximum(0, r[1]+b-v)
        solve_seconds += time.perf_counter()-start
        solve_products = counter[0] - sum(r["verification_matvecs"] for r in records)
        if t in checkpoints:
            start = time.perf_counter()
            avg = [np.divide(a[0], a.sum(axis=0), out=np.full(n, .5),
                             where=a.sum(axis=0)>0) for a in averages]
            before_quality = counter[0]
            q = quality(j, m, avg)
            verification_matvecs = counter[0] - before_quality
            verify_seconds += time.perf_counter()-start
            records.append({"iteration": t, "solve_seconds": solve_seconds,
                            "verification_seconds": verify_seconds,
                            "dense_matvecs": counter[0], "verification_matvecs": verification_matvecs, **q})
    targets = {}
    for target in TARGETS:
        hit = next((r for r in records if r["exploitability_bb"] <= 10*target), None)
        targets[str(target)] = None if hit is None else {
            "iteration": hit["iteration"], "solve_seconds": hit["solve_seconds"],
            "verification_seconds": hit["verification_seconds"]}
    return {"checkpoints": records, "targets_pot_fraction": targets,
            "stopping_reason": "fixed_horizon", "precision": "float64",
            "infosets": 4*n, "iterations": max(checkpoints),
            "storage_bytes": {"joint": j.nbytes, "showdown": m.nbytes,
                              "averages": sum(a.nbytes for a in averages),
                              "regrets": sum(r.nbytes for r in regrets)},
            "terminal_evaluations_during_solve": 0,
            "terminal_matvecs_during_solve": solve_products}


def summarize(runs):
    def spread(values):
        return {"min": min(values), "median": statistics.median(values), "max": max(values)}

    result = {}
    for target in map(str, TARGETS):
        hits = [r["targets_pot_fraction"][target] for r in runs]
        reached = [h for h in hits if h is not None]
        result[target] = {"reached": len(reached), "repetitions": len(hits)}
        if len(reached) == len(hits):
            result[target].update({
                "solve_seconds": spread([h["solve_seconds"] for h in reached]),
                "solve_plus_verification_seconds": spread([
                    h["solve_seconds"] + h["verification_seconds"] for h in reached]),
                "iterations": [h["iteration"] for h in reached]})
    return result


def _case_worker(pipe, library, data, n, method, checkpoints, repeats):
    try:
        import resource
        start = time.perf_counter()
        j, m, meta = matrices(bind_rank(library), data, n)
        setup = time.perf_counter() - start
        runs = [solve(j, m, method, checkpoints) for _ in range(repeats)]
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        pipe.send((True, dict(meta=meta, setup_seconds=setup, runs=runs,
                              peak_rss_bytes=int(peak if sys.platform == "darwin" else peak * 1024))))
    except Exception as exc:
        pipe.send((False, repr(exc)))
    finally:
        pipe.close()


def isolated_case(library, data, n, method, checkpoints, repeats):
    """Measure each size/board/method in a fresh process for attributable RSS."""
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_case_worker,
                          args=(send, str(library), data, n, method, checkpoints, repeats))
    process.start()
    send.close()
    try:
        ok, result = receive.recv()
    finally:
        receive.close()
        process.join()
    if not ok or process.exitcode:
        raise RuntimeError(f"case worker failed: {result}")
    return result


def write_fixture(path, payload):
    with path.open("xb") as f:
        with gzip.GzipFile(filename="", fileobj=f, mode="wb", mtime=0) as z:
            z.write(payload)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--rank-library", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--fixtures", type=Path, required=True)
    p.add_argument("--sizes", default="512,2000")
    p.add_argument("--checkpoints", default=",".join(map(str, CHECKPOINTS)))
    p.add_argument("--repeats", type=int, default=3)
    args = p.parse_args()
    sizes = tuple(map(int, args.sizes.split(",")))
    checkpoints = tuple(map(int, args.checkpoints.split(",")))
    if (not sizes or any(n not in SIZES for n in sizes) or args.repeats < 1 or
            not checkpoints or checkpoints != tuple(sorted(set(checkpoints))) or
            checkpoints[0] < 1):
        p.error("invalid sizes or repetitions")
    lib = bind_rank(args.rank_library.resolve())
    fixtures, cases = [], []
    materialized = max((n for n in sizes if 40*n*n <= MEMORY_BUDGET), default=0)
    for width, board in itertools.product((5, 6), BOARDS):
        data = fixture(board, width, materialized)
        fixtures.append(data)
        for n in sizes:
            # Two dense float64 matrices plus conservative construction scratch.
            estimated = 40*n*n
            case = {"hole_cards": width, "board": board, "combos": n,
                    "estimated_peak_matrix_bytes": estimated}
            if estimated > MEMORY_BUDGET:
                cases.append({**case, "status": "unsupported_memory_budget"})
                continue
            measured = {method: isolated_case(args.rank_library.resolve(), data, n, method,
                                               checkpoints, args.repeats) for method in METHODS}
            meta = measured[METHODS[0]]["meta"]
            runs = {method: row["runs"] for method, row in measured.items()}
            cases.append({**case, **meta, "status": "measured",
                          "method_resources": {method: {
                              "setup_seconds": row["setup_seconds"],
                              "peak_rss_bytes": row["peak_rss_bytes"]}
                              for method, row in measured.items()},
                          "methods": runs, "target_summaries": {
                              method: summarize(rows) for method, rows in runs.items()},
                          "unsupported_methods": {
                              "hs-dcfr-15": "schedule not implemented in this research solver",
                              "hs-dcfr-30": "schedule not implemented in this research solver",
                              "hs-pcfr+-30": "not implemented in this research solver",
                              "pdcfr+": "not implemented in this research solver"}})
    payload = json.dumps(fixtures, separators=(",", ":"), sort_keys=True).encode()
    write_fixture(args.fixtures, payload)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    report = {"schema": "plo-wide-time-to-quality/v1", "platform": platform.platform(),
              "python": platform.python_version(), "numpy": np.__version__, "blas_threads": 1,
              "fixture_sha256": hashlib.sha256(payload).hexdigest(),
              "rank_library_sha256": hashlib.sha256(args.rank_library.read_bytes()).hexdigest(),
              "peak_rss_bytes": int(peak if sys.platform == "darwin" else peak*1024),
              "memory_budget_bytes": MEMORY_BUDGET, "repeats": args.repeats,
              "checkpoints": checkpoints,
              "max_materialized_combos": materialized,
              "metric": "NashConv/2 in BB; mbb/game = BB * 1000; target fraction of initial 10 BB pot",
              "memory_scope": "method_resources peak RSS per isolated case/method; includes Python and setup",
              "scope": "finite dense matrix research solver; simultaneous updates",
              "cases": cases}
    with args.output.open("x") as out:
        json.dump(report, out, sort_keys=True, indent=2)
        out.write("\n")


if __name__ == "__main__":
    main()
