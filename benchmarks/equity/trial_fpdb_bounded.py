"""Compare the pinned FPDB weighted consumer with the opt-in native sampler."""
import argparse
from decimal import Decimal
import hashlib
import importlib.util
import json
import logging
from pathlib import Path
import platform
import resource
import subprocess
import sys
import time
import types

import pypokereval
from pokereval import PokerEval
from compare_bounded_omaha import inputs

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tests"))
from multiway_share_oracle import enumerate_shares

FPDB_SHA = "d88d7e86c50e50fa67846d920cbb7fdd4f6c079f00e6797b50483945eb130110"
FPDB_REV = "f994fa512a4af6fda0c33a08413096a0b6d0c197"
GAMES = {"omaha": "omaha", "omaha5": "omaha5", "omaha6": "omaha6", "omaha85": "omaha5_8"}
SEEDS = (89, 177, 7351)


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load_fpdb(path):
    if sha(path) != FPDB_SHA:
        raise ValueError("unexpected FPDB equity module")
    package = types.ModuleType("fpdb_3_legacy")
    package.__path__ = []
    log = types.ModuleType("fpdb_3_legacy.loggingFpdb")
    log.get_logger = logging.getLogger
    sys.modules[package.__name__] = package
    sys.modules[log.__name__] = log
    spec = importlib.util.spec_from_file_location("fpdb_equity_trial", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


class CountingPokerEval(PokerEval):
    def __init__(self):
        super().__init__()
        self.calls = 0

    def poker_eval(self, **kwargs):
        self.calls += 1
        return super().poker_eval(**kwargs)


def worker(args):
    fpdb = load_fpdb(args.fpdb_equity) if args.worker == "fpdb" else None
    holes = {"omaha": 4, "omaha5": 5, "omaha6": 6, "omaha85": 5}[args.game]
    board, ranges = inputs(args.size, holes, args.street, args.overlap, 89)
    ranges = ranges[:args.players]
    trials = []
    for seed in SEEDS:
        if fpdb:
            backend = CountingPokerEval()
            engine = fpdb.EquityEngine(backend=backend, cache_size=0)
        else:
            backend = PokerEval()
        start = time.perf_counter()
        if fpdb:
            weighted = [[fpdb.WeightedPocket(h, Decimal(w)) for h, w in seat] for seat in ranges[1:]]
            try:
                result = engine.evaluate_weighted_range(
                    GAMES[args.game], ranges[0][0][0], weighted, board,
                    iterations=args.budget, seed=seed)
                row = {"status": "complete", "equity": [float(p.equity) for p in result.players],
                       "samples": result.samples, "native_calls": backend.calls}
            except ValueError as exc:
                if str(exc) not in ("The opponent ranges have no collision-free combination",
                                    "Could not sample enough collision-free weighted pockets"):
                    raise
                row = {"status": "refused", "error": str(exc), "equity": None,
                       "samples": 0, "native_calls": backend.calls}
        else:
            result = backend.sample_weighted_omaha(
                args.game, ranges, board, samples=args.budget,
                max_attempts=args.budget * 100, seed=seed)
            row = {k: result[k] for k in ("status", "equity", "stderr", "samples", "attempts", "rejected")}
            row["native_calls"] = 1
        row.update(seed=seed, seconds=time.perf_counter() - start)
        trials.append(row)
    rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    return {"trials": trials, "peak_rss_bytes": rss * (1 if sys.platform == "darwin" else 1024)}


def oracle_controls(fpdb_path, budget):
    fpdb = load_fpdb(fpdb_path)
    pe = PokerEval()
    hands = (("As", "5s", "9c", "9d", "7c", "6c"),
             ("Kc", "Kh", "Qc", "Qh", "Jc", "Jh"),
             ("Ad", "5d", "8c", "8d", "7h", "6h"),
             ("Ah", "6h", "Td", "Jh", "8d", "7s"),
             ("2d", "2h", "3c", "3h", "4d", "4s"))
    board = ("2c", "3d", "4h", "Ks")
    controls = {}
    for game, size in (("omaha", 4), ("omaha5", 5), ("omaha6", 6), ("omaha85", 5)):
        ranges = [[(hands[0][:size], 1)],
                  [(hands[1][:size], 1), (hands[2][:size], 2)],
                  [(hands[3][:size], 2), (hands[4][:size], 1)]]
        expected, evidence = enumerate_shares(ranges, board, game)
        weighted = [[fpdb.WeightedPocket(h, Decimal(w)) for h, w in seat] for seat in ranges[1:]]
        samples = []
        for seed in SEEDS:
            baseline = fpdb.EquityEngine(backend=PokerEval(), cache_size=0).evaluate_weighted_range(
                GAMES[game], hands[0][:size], weighted, board, iterations=budget, seed=seed)
            native = pe.sample_weighted_omaha(game, ranges, board, samples=budget, seed=seed)
            a, b = [float(p.equity) for p in baseline.players], native["equity"]
            if native["status"] != "complete" or any(
                abs(v - float(t)) > .025 for values in (a, b) for v, t in zip(values, expected)
            ):
                raise ArithmeticError("oracle control exceeded the 0.025 bound")
            samples.append({"seed": seed, "fpdb": a, "bounded": b})
        controls[game] = {"ranges": ranges, "board": board, "oracle": list(map(str, expected)),
                          "assignments": evidence, "samples": samples}
    return controls


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fpdb-equity", type=Path, required=True)
    parser.add_argument("--source-sha")
    parser.add_argument("--wheel", type=Path)
    parser.add_argument("--budget", type=int, default=20000)
    parser.add_argument("--worker", choices=("fpdb", "bounded"))
    parser.add_argument("--game", choices=GAMES)
    parser.add_argument("--size", type=int)
    parser.add_argument("--street", type=int)
    parser.add_argument("--overlap")
    parser.add_argument("--players", type=int)
    args = parser.parse_args()
    if args.budget < 1:
        parser.error("budget must be positive")
    if args.worker:
        print(json.dumps(worker(args), allow_nan=False))
        return
    if not args.source_sha or not args.wheel:
        parser.error("source SHA and wheel are required for a report")
    if sha(args.fpdb_equity) != FPDB_SHA:
        parser.error("unexpected FPDB equity module")
    report = {"schema": "issue-799-fpdb-bounded/v1", "source_sha": args.source_sha,
              "wheel_sha256": sha(args.wheel), "extension_sha256": sha(pypokereval.__file__),
              "fpdb_revision": FPDB_REV, "fpdb_equity_sha256": FPDB_SHA,
              "python": platform.python_version(), "platform": platform.platform(),
              "machine": platform.machine(), "budget": args.budget,
              "oracle_tolerance": .025, "oracle_controls": oracle_controls(args.fpdb_equity, args.budget),
              "cases": []}
    for game in GAMES:
        for size in (10, 100, 1000):
            for players, street, overlap in ((2, 3, "normal"), (3, 3, "normal"), (3, 5, "heavy")):
                case = dict(game=game, size=size, players=players, street=street, overlap=overlap)
                for route in ("fpdb", "bounded"):
                    cmd = [sys.executable, __file__, "--fpdb-equity", str(args.fpdb_equity),
                           "--worker", route, "--game", game, "--size", str(size),
                           "--players", str(players), "--street", str(street),
                           "--overlap", overlap, "--budget", str(args.budget)]
                    case[route] = json.loads(subprocess.check_output(cmd, text=True))
                differences = []
                for a, b in zip(case["fpdb"]["trials"], case["bounded"]["trials"]):
                    differences.append(max(abs(x - y) for x, y in zip(a["equity"], b["equity"]))
                                       if a["status"] == b["status"] == "complete" else None)
                case["max_seat_difference_by_seed"] = differences
                report["cases"].append(case)
    print(json.dumps(report, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
