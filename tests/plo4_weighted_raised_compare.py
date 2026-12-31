"""Compare native full-chance PLO4 A/B/C reports with bounded raises."""
import argparse
import hashlib
import json
from pathlib import Path
import sys

from plo4_weighted_full_compare import range_drift, read_report, read_response


def fixture_spec():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from research.node_lock_wave1.plo4 import FLOP, RANGES
    from research.node_lock_wave1.plo4_full_response import HISTORY

    return dict(flop=FLOP, ranges=RANGES, turns="full_deck", rivers="full_deck",
                lock_turn="2d", lock_history=HISTORY,
                base_fold_by_oop_hand=(.8, .2, .6, .4), lock_raise=.1,
                lock_call="1-base_fold", pot_bb=10, sunk_bb=[5, 5], stack_bb=100,
                rake=0, actions="check, effective-stack-capped pot bet, fold, call, "
                "one full pot raise per street when effective stacks permit; fold/call response")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("a", type=Path)
    parser.add_argument("b", type=Path)
    args = parser.parse_args()
    try:
        a, b = read_report(args.a, "A"), read_report(args.b, "B")
        c = read_response(args.b, b["iteration"])
        if abs(c["ev"] - b["ev"] - b["free_oop_gap"]) > 1e-7:
            raise ValueError("C does not match the unrestricted response value")
        spec = fixture_spec()
        digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        converged = all(-1e-8 <= gap <= .05 for report in (a, b) for gap in report["gaps"])
        print(json.dumps(dict(fixture_sha256=digest, fixture=spec, units="BB",
                              residuals_within_tolerance=converged, A=a, B=b, C=c,
                              root_ev_delta=b["ev"] - a["ev"],
                              target_range_tv_a_b=range_drift(a, b),
                              target_range_tv_b_c=range_drift(b, c)), indent=2, allow_nan=False))
        return 0 if converged else 2
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
