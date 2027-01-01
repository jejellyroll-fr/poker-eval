"""Compare native full-chance PLO4 A/B/C reports with bounded raises."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys

from plo4_weighted_full_compare import HEADER, range_drift, read_report, read_response

STREET = re.compile(r"street player=(\d+) street=(\d+) reach=(\S+) EV=(\S+) action0=(\S+) Q0=(\S+) Q1=(\S+)")
RAISE = re.compile(r"street raise player=(\d+) street=(\d+) frequency=(\S+) Q=(\S+)")


def read_streets(path, mode, iteration):
    lines = path.read_text().splitlines()
    markers = [line for line in lines if line.startswith("fixture ")]
    if markers != ["fixture native-plo4-full-raises/v1"]:
        raise ValueError(f"{path}: expected raised fixture marker")
    starts = []
    for i, line in enumerate(lines):
        header = HEADER.fullmatch(line)
        response = re.fullmatch(r"response native C iter (\d+) EV \S+", line)
        if ((mode != "C" and header and header[1] == mode and int(header[2]) == iteration)
                or (mode == "C" and response and int(response[1]) == iteration)):
            starts.append(i)
    if not starts:
        raise ValueError(f"{path}: missing {mode} street report")
    rows = {}
    raises = {}
    for line in lines[starts[-1] + 1:]:
        if line.startswith("target reach "):
            break
        street, raise_row = STREET.fullmatch(line), RAISE.fullmatch(line)
        if not street and not raise_row:
            raise ValueError(f"{path}: malformed street report")
        match = street or raise_row
        key = (int(match[1]), int(match[2]))
        dest = rows if street else raises
        values = list(map(float, match.groups()[2:]))
        if key in dest or not all(map(math.isfinite, values)):
            raise ValueError(f"{path}: invalid street measurement")
        dest[key] = values
    expected = {(p, s) for p in range(2) for s in range(3)}
    if set(rows) != expected or set(raises) != expected:
        raise ValueError(f"{path}: incomplete street measurements")
    result = []
    for p, s in sorted(expected):
        reach, ev, action0, q0, q1 = rows[p, s]
        frequency, q_raise = raises[p, s]
        if reach <= 0 or not 0 <= action0 <= 1 or not 0 <= frequency <= 1:
            raise ValueError(f"{path}: invalid street reach or frequency")
        result.append(dict(player=p, street=s, reach=reach, ev=ev, action0=action0,
                           q0=q0, q1=q1, raise_frequency=frequency, raise_q=q_raise))
    return result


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
        for report, path, mode in ((a, args.a, "A"), (b, args.b, "B"), (c, args.b, "C")):
            report["streets"] = read_streets(path, mode, report["iteration"])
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
