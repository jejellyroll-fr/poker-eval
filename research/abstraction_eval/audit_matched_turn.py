"""Audit the internal consistency of a matched turn-quality report."""
import argparse
import gzip
import json
import math
import re
from pathlib import Path

from . import matched_turn_quality as matched


def finite_number(value, *, nonnegative=True):
    return (type(value) in (int, float) and math.isfinite(value)
            and (not nonnegative or value >= 0))


def legal_deal_count(spec):
    """Count compatible private hands and ordered public runouts without ranking."""
    hands, flop = spec["hands"], set(spec["flop"])
    deck = set(matched.multi.DECK)
    size = spec["hole_cards"]
    if (type(size) is not int or size not in (4, 5, 6) or len(hands) != 2
            or len(spec["flop"]) != 3 or len(flop) != 3 or not flop <= deck):
        raise ValueError("invalid game cards")
    for street in ("turns", "rivers"):
        cards = spec[street]
        if not cards or len(set(cards)) != len(cards) or not set(cards) <= deck - flop:
            raise ValueError("invalid public runout cards")
    weights = spec["weights"]
    if not isinstance(weights, (list, tuple)) or len(weights) != 2:
        raise ValueError("invalid seat weights")
    for seat in hands:
        if (not seat or any(len(hand) != size or len(set(hand)) != size
                            or not set(hand) <= deck - flop for hand in seat)
                or len({frozenset(hand) for hand in seat}) != len(seat)):
            raise ValueError("invalid private hand")
    for seat, values in zip(hands, weights):
        if (not isinstance(values, (list, tuple)) or len(values) != len(seat)
                or not all(finite_number(value) for value in values) or not any(values)):
            raise ValueError("invalid seat weights")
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


def policy_row_count(spec, mode):
    """Count information sets in the declared two-street public tree."""
    if mode not in ("identity", "card", "action", "combined"):
        raise ValueError("invalid abstraction mode")
    keys = set()
    decisions = (("", 0), ("x", 1), ("b", 1), ("xb", 0))
    for i, first in enumerate(spec["hands"][0]):
        for j, second in enumerate(spec["hands"][1]):
            if set(first) & set(second):
                continue
            dead = set(first) | set(second) | set(spec["flop"])
            for turn in spec["turns"]:
                if turn in dead:
                    continue
                public = [(turn, "", "")]
                public.extend((turn, river, end + "/") for river in spec["rivers"]
                              if river not in dead and river != turn
                              for end in ("xx", "bc", "xbc"))
                for t, river, prefix in public:
                    for segment, player in decisions:
                        hand = 0 if mode in ("card", "combined") else (i, j)[player]
                        keys.add((player, t, river, prefix + segment, hand))
    return len(keys)


def audit(report):
    schema = report.get("schema")
    if schema not in ("pe-matched-turn-quality/v1", "pe-matched-turn-quality/v2"):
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
        if (fingerprint != run["fixture_sha256"] or run["specification"]["hole_cards"] != run["size"]
                or fingerprint != matched.digest(matched.specification(run["size"]))):
            raise ValueError("fixture specification does not match fingerprint or size")
        if len(run["repetitions"]) != repeats:
            raise ValueError("incomplete repetitions")
        expected_deals = legal_deal_count(run["specification"])
        expected_policy_rows = policy_row_count(run["specification"], run["mode"])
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
                if schema.endswith("/v2") and not re.fullmatch(r"[0-9a-f]{64}",
                        row.get("policy_sha256", "") if isinstance(row.get("policy_sha256"), str) else ""):
                    raise ValueError("missing or invalid timed policy digest")
                gains = row["original_deviation_gains_bb"]
                if (len(gains) != 2 or not all(finite_number(g) for g in gains)
                        or not finite_number(row["original_nashconv_bb"])
                        or not math.isclose(sum(gains), row["original_nashconv_bb"], rel_tol=1e-12, abs_tol=1e-12)
                        or not finite_number(row["abstract_nashconv_bb"])
                        or not finite_number(row["value_bb"], nonnegative=False)
                        or type(row["policy_rows"]) is not int or row["policy_rows"] != expected_policy_rows
                        or type(row["zero_reach_rows_uniform"]) is not int
                        or not 0 <= row["zero_reach_rows_uniform"] <= expected_policy_rows
                        or type(row["missing_policy_rows"]) is not int or row["missing_policy_rows"] != 0):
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


def reconcile_frozen(report, frozen):
    """Match every timed checkpoint to an independently audited frozen policy.

    Callers must also run the frozen policy audit to establish the oracle results.
    V2 reports also bind the timed policies to the frozen policy digests.
    V1 reports establish measurement agreement only.
    """
    if report["checkpoints"] != frozen["checkpoints"]:
        raise ValueError("frozen checkpoint schedule differs")
    indexed = {(r["size"], r["mode"]): r for r in frozen["runs"]}
    keys = [(r["size"], r["mode"]) for r in report["runs"]]
    if len(indexed) != len(frozen["runs"]) or len(set(keys)) != len(keys) or set(keys) != set(indexed):
        raise ValueError("frozen run coverage differs")
    compared = 0
    for run in report["runs"]:
        reference = indexed[run["size"], run["mode"]]
        if (run["fixture_sha256"] != reference["fixture_sha256"] or
                matched.digest(run["specification"]) != matched.digest(reference["specification"])):
            raise ValueError("frozen fixture differs")
        rows = {r["checkpoint"]["iteration"]: r for r in reference["checkpoints"]}
        if len(rows) != len(reference["checkpoints"]) or set(rows) != set(report["checkpoints"]):
            raise ValueError("frozen checkpoint coverage differs")
        for repetition in run["repetitions"]:
            if repetition["legal_deals"] != reference["legal_deals"]:
                raise ValueError("frozen legal deal count differs")
            for checkpoint in repetition["checkpoints"]:
                ref = rows[checkpoint["iteration"]]
                if report["schema"] == "pe-matched-turn-quality/v2":
                    if (matched.digest(ref["policy"]) != ref["policy_sha256"] or
                            checkpoint.get("policy_sha256") != ref["policy_sha256"]):
                        raise ValueError("timed policy digest differs from frozen policy")
                independent = ref["independent"]
                pairs = [(checkpoint["value_bb"], independent["value_bb"]),
                         (checkpoint["original_nashconv_bb"], independent["nashconv_bb"]),
                         (checkpoint["abstract_nashconv_bb"], ref["checkpoint"]["abstract_nashconv_bb"])]
                gains = checkpoint["original_deviation_gains_bb"]
                if len(gains) != 2 or len(independent["deviation_gains_bb"]) != 2:
                    raise ValueError("frozen deviation coverage differs")
                pairs.extend(zip(gains, independent["deviation_gains_bb"]))
                if (checkpoint["policy_rows"] != len(ref["policy"]) or
                        any(not math.isclose(a, b, rel_tol=0, abs_tol=1e-8) for a, b in pairs)):
                    raise ValueError("timed checkpoint differs from frozen independent result")
                compared += 1
    return {"compared_checkpoints": compared, "status": "measurements_agree",
            "timed_policy_identity": ("matches_frozen" if report["schema"] == "pe-matched-turn-quality/v2"
                                      else "not_recorded")}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--frozen", type=Path, help="also independently audit and reconcile frozen policies")
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    result = audit(report)
    if args.frozen:
        from . import frozen_turn_audit
        opener = gzip.open if args.frozen.suffix == ".gz" else open
        with opener(args.frozen, "rt", encoding="utf-8") as source:
            frozen = json.load(source)
        result["frozen_audit"] = frozen_turn_audit.audit(frozen)
        result["reconciliation"] = reconcile_frozen(report, frozen)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
