"""Memory-bounded exact terminal operators for the wide PLO river benchmark."""
import argparse
import hashlib
import json
import multiprocessing
import platform
import resource
import sys
import time
from pathlib import Path

from benchmarks.solver import plo_wide_hs_dcfr as hs
from benchmarks.solver import plo_wide_predictive as predictive
from benchmarks.solver import plo_wide_time_to_quality as wide
import numpy as np

METHODS = ("cfr+", *hs.METHODS, *predictive.METHODS)


class Terminal:
    """A weighted joint or showdown matrix, evaluated in row blocks."""

    def __init__(self, owner, showdown=False, transpose=False):
        self.owner, self.showdown, self.transpose = owner, showdown, transpose
        # Report persistent storage once across the two operators.
        self.nbytes = owner.strength_bytes if showdown else owner.range_bytes

    @property
    def T(self):
        return Terminal(self.owner, self.showdown, not self.transpose)

    def __len__(self):
        return len(self.owner.hands[0])

    def __matmul__(self, vector):
        vector = np.asarray(vector, dtype=np.float64)
        n = len(self)
        if vector.shape != (n,):
            raise ValueError("terminal operator requires one vector per seat")
        result = np.zeros(n, dtype=np.float64)
        for start, stop, joint, signs in self.owner.blocks(self.showdown):
            block = joint if signs is None else joint * (5 * signs)
            if self.transpose:
                result += block.T @ vector[start:stop]
            else:
                result[start:stop] = block @ vector
        return result


class BlockTerminals:
    def __init__(self, library, data, count, block_rows=128):
        if count < 1 or block_rows < 1 or any(len(s["masks"]) < count or
                len(s["weights"]) < count for s in data["seats"]):
            raise ValueError("invalid terminal dimensions")
        self.block_rows = min(block_rows, count)
        self.hands = [np.asarray(s["masks"][:count], dtype=np.uint64) for s in data["seats"]]
        self.weights = [np.asarray(s["weights"][:count], dtype=np.float64) for s in data["seats"]]
        if len(self.hands) != 2 or any(not np.all(np.isfinite(w) & (w >= 0)) for w in self.weights):
            raise ValueError("invalid terminal ranges")
        board = wide.mask(wide.board_cards(data["board"]))
        self.strength = [wide.ranks(library, h.tolist(), board) for h in self.hands]
        self.mass, self.legal_pairs = 1., 0
        mass = 0.
        for start, stop, joint, _ in self.blocks(False):
            mass += float(joint.sum())
            self.legal_pairs += int(np.count_nonzero(
                (self.hands[0][start:stop, None] & self.hands[1][None, :]) == 0))
        if not np.isfinite(mass) or mass <= 0:
            raise ValueError("no finite compatible joint mass")
        self.mass = mass
        self.range_bytes = sum(a.nbytes for a in self.hands + self.weights)
        self.strength_bytes = sum(a.nbytes for a in self.strength)

    def blocks(self, showdown):
        n = len(self.hands[0])
        for start in range(0, n, self.block_rows):
            stop = min(start + self.block_rows, n)
            legal = (self.hands[0][start:stop, None] & self.hands[1][None, :]) == 0
            joint = legal * self.weights[0][start:stop, None] * self.weights[1][None, :]
            joint /= self.mass
            signs = (np.sign(self.strength[0][start:stop, None] - self.strength[1][None, :])
                     if showdown else None)
            yield start, stop, joint, signs

    def operators(self):
        return Terminal(self), Terminal(self, showdown=True)


def memory_estimate(count, block_rows):
    """Conservative array estimate, excluding interpreter and native rank library."""
    if count < 1 or block_rows < 1:
        raise ValueError("positive dimensions required")
    return 64 * min(count, block_rows) * count + 256 * count


def _worker(pipe, library, data, count, method, checkpoints, repeats, block_rows):
    try:
        started = time.perf_counter()
        owner = BlockTerminals(wide.bind_rank(library), data, count, block_rows)
        j, m = owner.operators()
        setup = time.perf_counter() - started
        if method not in METHODS:
            raise ValueError("unsupported tiled method")
        runs = [(wide.solve(j, m, method, checkpoints) if method == "cfr+"
                 else predictive.solve(j, m, method, checkpoints) if method in predictive.METHODS
                 else hs.solve(j, m, method, checkpoints)) for _ in range(repeats)]
        for run in runs:
            if method == "cfr+" or method in predictive.METHODS:
                for point in run["checkpoints"]:
                    point["terminal_matvecs"] = point.pop("dense_matvecs")
            if method in hs.METHODS:
                run["terminal_matvecs_during_solve"] = run.pop("dense_matvecs_during_solve")
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        pipe.send((True, {"setup_seconds": setup, "legal_pairs": owner.legal_pairs,
                          "unnormalized_mass": owner.mass, "runs": runs,
                          "peak_rss_bytes": int(peak if sys.platform == "darwin" else peak * 1024)}))
    except Exception as exc:
        pipe.send((False, repr(exc)))
    finally:
        pipe.close()


def run_case(library, data, count, method, checkpoints, repeats, block_rows):
    ctx = multiprocessing.get_context("spawn")
    receive, send = ctx.Pipe(duplex=False)
    process = ctx.Process(target=_worker, args=(send, str(library), data, count, method,
                                               checkpoints, repeats, block_rows))
    process.start()
    send.close()
    try:
        ok, result = receive.recv()
    finally:
        receive.close()
        process.join()
    if not ok or process.exitcode:
        raise RuntimeError(f"tiled worker failed: {result}")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rank-library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, required=True)
    parser.add_argument("--sizes", type=int, nargs="+", default=(512, 2000))
    parser.add_argument("--widths", type=int, nargs="+", choices=(5, 6), default=(5, 6))
    parser.add_argument("--boards", nargs="+", choices=wide.BOARDS, default=wide.BOARDS)
    parser.add_argument("--methods", nargs="+", choices=METHODS, default=("dcfr",))
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(8, 32, 128))
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--block-rows", type=int, default=128)
    parser.add_argument("--max-pair-visits", type=int, default=2_000_000_000)
    args = parser.parse_args()
    if (any(n not in wide.SIZES for n in args.sizes) or len(set(args.sizes)) != len(args.sizes)
            or not args.checkpoints or args.checkpoints[0] < 1
            or sorted(set(args.checkpoints)) != args.checkpoints or args.repeats < 1
            or args.block_rows < 1 or args.max_pair_visits < 1):
        parser.error("invalid size, checkpoint or resource budget")
    if args.output.exists() or args.fixtures.exists():
        parser.error("output and fixture paths must be new")
    cases, fixtures = [], []
    for width in args.widths:
        for board in args.boards:
            data = wide.fixture(board, width, max(args.sizes))
            fixtures.append(data)
            for count in args.sizes:
                memory = memory_estimate(count, args.block_rows)
                # Twelve matvecs per iteration in the shared solver, plus BR checks.
                visits = count * count * (12 * args.checkpoints[-1] + 11 * len(args.checkpoints))
                gate = ("unsupported_memory_budget" if memory > wide.MEMORY_BUDGET else
                        "unsupported_pair_visit_budget" if visits > args.max_pair_visits else "measured")
                case = {"hole_cards": width, "board": board, "combos": count, "status": gate,
                        "fixture_seeds": [wide.fixture_seed(board, width, seat) for seat in range(2)],
                        "estimated_array_bytes": memory, "estimated_pair_visits_per_run": visits}
                if gate == "measured":
                    methods = {method: run_case(args.rank_library.resolve(), data, count, method,
                                                args.checkpoints, args.repeats, args.block_rows)
                               for method in args.methods}
                    case.update(methods=methods, summaries={m: wide.summarize(r["runs"])
                                                          for m, r in methods.items()})
                cases.append(case)
    payload = json.dumps(fixtures, sort_keys=True, separators=(",", ":")).encode()
    wide.write_fixture(args.fixtures, payload)
    report = {"schema": "pe-plo-wide-tiled/v1", "hardware": hs.hardware(),
              "platform": platform.platform(), "python": platform.python_version(),
              "numpy": np.__version__, "rank_library_sha256": hashlib.sha256(
                  args.rank_library.read_bytes()).hexdigest(),
              "fixture_sha256": hashlib.sha256(payload).hexdigest(),
              "solver_randomness": "none; deterministic full-tree updates",
              "fixture_randomness": "Python random.Random per seat, seeded by fixture_seeds",
              "memory_budget_bytes": wide.MEMORY_BUDGET, "max_pair_visits_per_run": args.max_pair_visits,
              "block_rows": args.block_rows, "checkpoints": args.checkpoints, "repeats": args.repeats,
              "schedule_horizons": {m: (predictive.HORIZON if m in predictive.METHODS else hs.HORIZON)
                                    for m in args.methods if m.startswith(("hs-dcfr-", "hs-pcfr+-"))},
              "predictive_parameters": {"pdcfr_alpha": 2.3, "pdcfr_gamma": 5.0,
                  "prediction": "previous utility advantage, with sign inverted for loss matching"}
                  if any(m in predictive.METHODS for m in args.methods) else None,
              "metric": "NashConv/2 in BB; target fraction of initial 10 BB pot",
              "scope": "exact finite weighted game; tiled recomputation per matvec; RSS per worker",
              "game": {"pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
                       "tree": "check/bet-pot, check/bet-pot, fold/call; no raises",
                       "prior": "product of seat weights conditioned on disjoint hands"},
              "cases": cases}
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
