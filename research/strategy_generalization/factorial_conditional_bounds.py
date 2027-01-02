"""Bound conditional response differences on outcome-blind matched PLO4 pairs."""

import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from factorial_feature_bounds import CLASSES, FIXTURE_SHA256
from factorial_identifiability import build_report as audit_fixture, inspect_context, rank
from minimax_json import decode_json_object


def interval(coefficients):
    values = list(coefficients)
    return {"minimum": str(sum((min(Fraction(0), v) for v in values), Fraction(0))),
            "maximum": str(sum((max(Fraction(0), v) for v in values), Fraction(0)))}


def conditional_bounds(high, low):
    a, b = inspect_context(high), inspect_context(low)
    if a["rank"] != b["rank"] or a["opponent"] != b["opponent"] or a["board"] != b["board"]:
        raise ValueError("requires matched rank, board and opponent range")
    classes = {kind: [] for kind in CLASSES}
    coefficients = []
    for hand in sorted(set(a["distribution"]) | set(b["distribution"])):
        coefficient = a["distribution"].get(hand, 0) - b["distribution"].get(hand, 0)
        opponent_rank = rank(hand, a["board"])
        kind = "weaker" if opponent_rank < a["rank"] else "stronger" if opponent_rank > a["rank"] else "tie"
        classes[kind].append(coefficient)
        coefficients.append(coefficient)
    return {"total_call_probability_difference": interval(coefficients),
            "call_and_showdown_class_difference": {kind: interval(values) for kind, values in classes.items()}}


def build_report(path):
    structural = audit_fixture(path, FIXTURE_SHA256)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("fixture changed during audit")
    pairs = defaultdict(dict)
    for context in decode_json_object(raw)["contexts"]:
        if context["design_slot"] == "positive_context_slot":
            pairs[context["matched_pair_id"]][context["blocker_variant"]] = context
    results, summary = {}, {}
    for pair_id, variants in sorted(pairs.items()):
        high, low = variants["high_blocker"], variants["low_blocker"]
        bounds = conditional_bounds(high, low)
        total = bounds["total_call_probability_difference"]
        counts = summary.setdefault(high["split"], {"pairs": 0, "conditional_call_can_differ": 0})
        counts["pairs"] += 1
        counts["conditional_call_can_differ"] += int(Fraction(total["minimum"]) != 0 or Fraction(total["maximum"]) != 0)
        results[pair_id] = {"high": high["context_id"], "low": low["context_id"], "split": high["split"], **bounds}
    return {"schema": "pe-factorial-conditional-bounds/v1", "fixture_sha256": FIXTURE_SHA256,
            "rank_oracle_sha256": structural["rank_oracle_sha256"], "summary": summary, "pairs": results,
            "negative_control_ids": structural["negative_control_ids"],
            "scope": "High minus low, conditional on compatible opponent mass in each variant. "
                     "A shared arbitrary per-hand call probability in [0,1] is assumed. "
                     "Class intervals are jointly attainable under independent per-hand choices. "
                     "No native response or economic outcome is read."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_report(args.fixture)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
