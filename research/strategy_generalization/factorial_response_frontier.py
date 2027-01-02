"""Bound conditional response differences at each shared pre-removal call rate."""
import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from factorial_feature_bounds import FIXTURE_SHA256
from factorial_identifiability import build_report as audit_fixture, inspect_context
from minimax_json import decode_json_object


def frontier(high, low):
    a, b = inspect_context(high), inspect_context(low)
    if a["rank"] != b["rank"] or a["board"] != b["board"] or a["opponent"] != b["opponent"]:
        raise ValueError("frontier requires matched rank, board and opponent range")
    total = sum(a["opponent"].values())
    rows = []
    for hand, weight in a["opponent"].items():
        if weight <= 0:
            continue
        mass = weight / total
        delta = a["distribution"].get(hand, 0) - b["distribution"].get(hand, 0)
        rows.append((delta / mass, hand, mass, delta))

    def envelope(reverse):
        rate = value = Fraction(0)
        points = [{"call_rate": "0", "difference": "0"}]
        for _, _, mass, delta in sorted(rows, reverse=reverse):
            rate += mass
            value += delta
            points.append({"call_rate": str(rate), "difference": str(value)})
        if rate != 1 or value != 0:
            raise ValueError("conditional distributions do not reconcile")
        return points

    return {"minimum": envelope(False), "maximum": envelope(True)}


def build_report(path):
    structural = audit_fixture(path, FIXTURE_SHA256)
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("fixture changed during audit")
    pairs = defaultdict(dict)
    for context in decode_json_object(raw)["contexts"]:
        if context["design_slot"] == "positive_context_slot":
            pairs[context["matched_pair_id"]][context["blocker_variant"]] = context
    result = {}
    for pair, variants in sorted(pairs.items()):
        high, low = variants["high_blocker"], variants["low_blocker"]
        result[pair] = {"high": high["context_id"], "low": low["context_id"],
                        "split": high["split"], **frontier(high, low)}
    return {"schema": "pe-factorial-response-frontier/v1", "fixture_sha256": FIXTURE_SHA256,
            "rank_oracle_sha256": structural["rank_oracle_sha256"], "pairs": result,
            "negative_control_ids": structural["negative_control_ids"],
            "scope": "Exact piecewise-linear bounds on high-minus-low conditional call probability "
                     "at each shared unconditioned call rate. Each opponent hand has one shared "
                     "call probability in [0,1]. Linear interpolation is attainable. "
                     "No native response or economic outcome is evaluated."}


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
