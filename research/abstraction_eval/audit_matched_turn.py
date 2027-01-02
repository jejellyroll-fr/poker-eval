"""Audit the internal consistency of a matched turn-quality report."""
import argparse
import json
import math
from pathlib import Path

from . import matched_turn_quality as matched


def finite_number(value, *, nonnegative=True):
    return (type(value) in (int, float) and math.isfinite(value)
            and (not nonnegative or value >= 0))


def legal_deal_count(spec):
    """Count compatible private hands and ordered public runouts without ranking."""
    hands, flop = spec["hands"], set(spec["flop"])
    if len(hands) != 2 or len(flop) != 3:
        raise ValueError("invalid game cards")
    for seat in hands:
        if not seat or any(len(hand) != spec["hole_cards"] or len(set(hand)) != len(hand)
                           or set(hand) & flop for hand in seat):
            raise ValueError("invalid private hand")
    count = 0
    for first in hands[0]:
        for second in hands[1]:
            if set(first) & set(second):
                continue
            dead = set(first) | set(second) | flop
            for turn in spec["turns"]:
                if turn not in dead:
                    count += sum(river not in dead and river != turn for river in spec["rivers"])
    return count


def audit(report):
    if report.get("schema") != "pe-matched-turn-quality/v1":
        raise ValueError("unsupported report schema")
    checkpoints, repeats, runs = report["checkpoints"], report["repeats"], report["runs"]
    if (not checkpoints or any(type(n) is not int or n < 1 for n in checkpoints)
            or checkpoints != sorted(set(checkpoints)) or type(repeats) is not int
            or not 1 <= repeats <= 10 or not runs):
        raise ValueError("invalid campaign configuration")
    keys = [(r["size"], r["mode"]) for r in runs]
    sizes = {size for size, _ in keys}
    if (not sizes <= {4, 5, 6} or len(set(keys)) != len(keys)
            or set(keys) != {(size, mode) for size in sizes for mode in matched.game.MODES}):
        raise ValueError("missing, duplicate or unknown runs")
    for run in runs:
        fingerprint = matched.digest(run["specification"])
        if fingerprint != run["fixture_sha256"] or run["specification"]["hole_cards"] != run["size"]:
            raise ValueError("fixture specification does not match fingerprint or size")
        if len(run["repetitions"]) != repeats:
            raise ValueError("incomplete repetitions")
        expected_deals = legal_deal_count(run["specification"])
        for rep in run["repetitions"]:
            if (rep["fixture_sha256"] != fingerprint or type(rep["legal_deals"]) is not int
                    or rep["legal_deals"] <= 0 or rep["legal_deals"] != expected_deals
                    or type(rep["peak_rss_bytes"]) is not int
                    or rep["peak_rss_bytes"] <= 0 or not finite_number(rep["preprocessing_seconds"])):
                raise ValueError("invalid repetition metadata")
            rows = rep["checkpoints"]
            if [r["iteration"] for r in rows] != checkpoints:
                raise ValueError("incomplete checkpoints")
            previous_solve = previous_verify = 0
            for row in rows:
                gains = row["original_deviation_gains_bb"]
                if (len(gains) != 2 or not all(finite_number(g) for g in gains)
                        or not finite_number(row["original_nashconv_bb"])
                        or not math.isclose(sum(gains), row["original_nashconv_bb"], rel_tol=1e-12, abs_tol=1e-12)
                        or not finite_number(row["abstract_nashconv_bb"])
                        or not finite_number(row["value_bb"], nonnegative=False)
                        or row["missing_policy_rows"] != 0):
                    raise ValueError("invalid original-game quality or coverage")
                solve, verify = row["solve_seconds"], row["verification_seconds"]
                if (not finite_number(solve) or not finite_number(verify)
                        or solve < previous_solve or verify < previous_verify):
                    raise ValueError("invalid cumulative timing")
                previous_solve, previous_verify = solve, verify
            if rep["targets"] != {str(t): matched.crossing(rows, t) for t in matched.TARGETS}:
                raise ValueError("target crossings differ from checkpoints")
    if report["matched_comparisons"] != matched.comparisons(runs):
        raise ValueError("matched comparisons differ from repetitions")
    return {"runs": len(runs), "repetitions": len(runs) * repeats,
            "checkpoints_per_repetition": len(checkpoints), "status": "consistent"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    args = parser.parse_args()
    print(json.dumps(audit(json.loads(args.report.read_text())), indent=2))


if __name__ == "__main__":
    main()
