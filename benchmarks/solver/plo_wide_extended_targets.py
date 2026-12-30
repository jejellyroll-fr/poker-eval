"""Extend the measured 2,000-combo DCFR target horizon on selected river cases."""
import argparse
import hashlib
import json
from pathlib import Path
import platform

from benchmarks.solver import plo_wide_hs_dcfr as hs


def run(library, widths, boards, checkpoints, repeats):
    if (not widths or not boards or any(w not in (5, 6) for w in widths)
            or any(b not in hs.wide.BOARDS for b in boards)
            or len(set(widths)) != len(widths) or len(set(boards)) != len(boards)
            or not checkpoints or checkpoints[0] < 1
            or checkpoints[-1] > 10000
            or tuple(sorted(set(checkpoints))) != tuple(checkpoints)
            or repeats < 1 or repeats > 10):
        raise ValueError("invalid case selection or budget")
    n = 2000
    gate = hs.feasibility(n)
    if gate["status"] != "measured":
        raise ValueError("case exceeds memory budget")
    cases = []
    for width in widths:
        for board in boards:
            data = hs.wide.fixture(board, width, n)
            digest = hashlib.sha256(json.dumps(data, sort_keys=True,
                                              separators=(",", ":")).encode()).hexdigest()
            methods = {method: hs.isolated(library, data, n, method, checkpoints, repeats)
                       for method in hs.METHODS}
            cases.append({"hole_cards": width, "board": board, "combos": n,
                          "fixture_sha256": digest, **gate, "methods": methods,
                          "summaries": {m: hs.wide.summarize(r["runs"])
                                        for m, r in methods.items()}})
    return {"schema": "pe-plo-wide-extended-targets/v1",
            "rank_library_sha256": hashlib.sha256(Path(library).read_bytes()).hexdigest(),
            "platform": platform.platform(), "hardware": hs.hardware(),
            "python": platform.python_version(), "numpy": hs.np.__version__,
            "game": {"pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
                     "tree": "check/bet-pot, check/bet-pot, fold/call; no raises",
                     "prior": "product of seat weights conditioned on disjoint hands"},
            "metric": "NashConv/2 in BB, targets as fractions of initial pot",
            "checkpoints": checkpoints, "repeats": repeats, "horizon": hs.HORIZON,
            "methods": hs.METHODS, "memory_budget_bytes": hs.wide.MEMORY_BUDGET,
            "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rank-library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--widths", type=int, nargs="+", choices=(5, 6), default=(5, 6))
    parser.add_argument("--boards", nargs="+", choices=hs.wide.BOARDS, default=hs.wide.BOARDS)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(256, 512, 1024, 2048))
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    report = run(args.rank_library.resolve(), args.widths, args.boards, args.checkpoints, args.repeats)
    with args.output.open("x") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
