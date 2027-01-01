"""Compare the final A/B reports from test_plo4_weighted_native_full --solve."""
import argparse
import json
import hashlib
import sys
import math
import re
from pathlib import Path

HEADER = re.compile(
    r"full native ([AB]) iter (\d+) EV (\S+) admissible gaps "
    r"(\S+) (\S+) free OOP (\S+)"
)


def fixture_digest():
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from research.node_lock_wave1.plo4 import FLOP, RANGES
    from research.node_lock_wave1.plo4_full_response import HISTORY

    spec = dict(flop=FLOP, ranges=RANGES, turns="full_deck", rivers="full_deck",
                lock_turn="2d", fold_by_oop_hand=(.8, .2, .6, .4), lock_history=HISTORY,
                actions="check, pot bet capped by effective stack, fold, call; no raises",
                pot_bb=10, sunk_bb=[5, 5], stack_bb=100, rake=0)
    return hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()



def read_target(lines, index, path):
    target = None
    for following in lines[index + 1:]:
        if following.startswith(("full native ", "response native ")):
            break
        if following.startswith("target reach "):
            target = following.split()
            break
    if not target or len(target) != 13 or target[3] != "player0" or target[8] != "player1":
        raise ValueError(f"{path}: missing or malformed target range")
    reach = float(target[2])
    ranges = [list(map(float, target[4:8])), list(map(float, target[9:13]))]
    if not all(math.isfinite(x) for x in [reach, *ranges[0], *ranges[1]]):
        raise ValueError(f"{path}: nonfinite target")
    if reach < 0 or any(x < 0 for row in ranges for x in row):
        raise ValueError(f"{path}: negative reach or range")
    if reach > 0 and any(abs(sum(row) - 1) > 1e-7 for row in ranges):
        raise ValueError(f"{path}: unnormalized target range")
    return reach, ranges


def read_report(path, expected):
    lines = path.read_text().splitlines()
    reports = []
    for index, line in enumerate(lines):
        match = HEADER.fullmatch(line)
        if not match:
            continue
        mode, iteration, *numbers = match.groups()
        if mode != expected:
            raise ValueError(f"{path}: unexpected mode {mode}")
        ev, gap0, gap1, free = map(float, numbers)
        if not all(math.isfinite(x) for x in (ev, gap0, gap1, free)):
            raise ValueError(f"{path}: nonfinite report")
        reach, ranges = read_target(lines, index, path)
        reports.append(dict(iteration=int(iteration), ev=ev, gaps=[gap0, gap1],
                            free_oop_gap=free, target_reach=reach, ranges=ranges))
    if not reports:
        raise ValueError(f"{path}: no complete report")
    return reports[-1]


def read_response(path, iteration):
    lines = path.read_text().splitlines()
    for index in range(len(lines) - 1, -1, -1):
        match = re.fullmatch(r"response native C iter (\d+) EV (\S+)", lines[index])
        if match and int(match[1]) == iteration:
            ev = float(match[2])
            if not math.isfinite(ev):
                raise ValueError(f"{path}: nonfinite response")
            reach, ranges = read_target(lines, index, path)
            return dict(iteration=iteration, ev=ev, target_reach=reach, ranges=ranges)
    raise ValueError(f"{path}: missing response for iteration {iteration}")


def range_drift(left, right):
    if not left["target_reach"] or not right["target_reach"]:
        return None
    return [0.5 * sum(abs(x - y) for x, y in zip(a, b))
            for a, b in zip(left["ranges"], right["ranges"])]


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
        within_tolerance = all(-1e-8 <= gap <= 0.05 for report in (a, b) for gap in report["gaps"])
        print(json.dumps(dict(fixture_sha256=fixture_digest(), units="BB", residuals_within_tolerance=within_tolerance,
                              A=a, B=b, C=c, root_ev_delta=b["ev"] - a["ev"],
                              target_range_tv_a_b=range_drift(a, b),
                              target_range_tv_b_c=range_drift(b, c)),
                         indent=2, allow_nan=False))
        return 0 if within_tolerance else 2
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    raise SystemExit(main())
