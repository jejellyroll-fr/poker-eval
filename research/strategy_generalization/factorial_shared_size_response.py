"""Bound the equal-weight size contrast under a single development response."""

import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

from factorial_economic_bounds import SIZES, pair_inputs
from factorial_economic_witnesses import BOUNDS_SHA256, make_witness, payoffs, verify_witness
from factorial_feature_bounds import FIXTURE_SHA256
from factorial_response_ev_oracle import contrast
from minimax_json import decode_json_object


def evaluate(inputs, pot, bet, calls):
    masses, differences, signs = inputs
    known = {"".join(h): h for h in masses}
    if set(calls) - set(known):
        raise ValueError("unknown opponent hand")
    probabilities = {known[h]: F(p) for h, p in calls.items()}
    if any(not 0 <= p <= 1 for p in probabilities.values()):
        raise ValueError("invalid call probability")
    value = F(0)
    for hand in masses:
        fold, call = payoffs(signs[hand], pot, bet)
        value += differences[hand] * (fold + probabilities.get(hand, 0) * (call - fold))
    rate = sum(masses[h] * probabilities.get(h, 0) for h in masses)
    return value, rate


def shared_endpoints(inputs, pot, sizes, independent):
    """Use linearity in bet size to optimize the equal-weight average exactly."""
    if not sizes or len(set(sizes)) != len(sizes) or any(not 0 < size <= 1 for size in sizes):
        raise ValueError("invalid sizes")
    mean_bet = pot * sum(sizes) / len(sizes)
    result = {}
    for label, maximize in (("minimum", False), ("maximum", True)):
        witness = make_witness(*inputs, pot, mean_bet, F(1, 2), maximize)
        mean = verify_witness(inputs, pot, mean_bet, F(1, 2), maximize, witness)
        rows = {}
        for size in sizes:
            value, rate = evaluate(inputs, pot, pot * size, witness["calls"])
            bound = F(independent[str(size)][label])
            gap = bound - value if maximize else value - bound
            if rate != F(1, 2) or gap < 0:
                raise ValueError("shared response violates independent bound or rate")
            rows[str(size)] = {"contrast_chips": str(value), "gap_to_independent": str(gap)}
        if sum(F(row["contrast_chips"]) for row in rows.values()) / len(sizes) != mean:
            raise ValueError("mean does not reconcile")
        result[label] = {"mean_contrast_chips": str(mean), "witness_at_mean_bet": witness,
                         "sizes": rows}
    return result


def build_report(fixture_path, bounds_path):
    raw, bounds_raw = fixture_path.read_bytes(), bounds_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256 or hashlib.sha256(bounds_raw).hexdigest() != BOUNDS_SHA256:
        raise ValueError("unexpected fixture or bounds digest")
    fixture, bounds = decode_json_object(raw), decode_json_object(bounds_raw)
    if fixture.get("candidate_outcomes_read") is not False:
        raise ValueError("expected outcome-blind fixture")
    pairs = defaultdict(dict)
    for row in fixture["contexts"]:
        if row["split"] == "development" and row["design_slot"] == "positive_context_slot":
            pairs[row["matched_pair_id"]][row["blocker_variant"]] = row
    if len(pairs) != 24 or set(pairs) != set(bounds["pairs"]):
        raise ValueError("development pair identities differ")
    result = {}
    for pair, variants in sorted(pairs.items()):
        high, low = variants["high_blocker"], variants["low_blocker"]
        independent = {str(size): bounds["pairs"][pair]["bounds"][str(size)]["1/2"] for size in SIZES}
        pot = F(str(high["pot"]))
        endpoints = shared_endpoints(pair_inputs(high, low), pot, SIZES, independent)
        for endpoint in endpoints.values():
            calls = endpoint["witness_at_mean_bet"]["calls"]
            for size in SIZES:
                if contrast(high, low, pot, pot * size, calls) != F(endpoint["sizes"][str(size)]["contrast_chips"]):
                    raise ValueError("independent root EV differs")
        result[pair] = endpoints
    return {"schema": "pe-factorial-shared-size-response/v1", "fixture_sha256": FIXTURE_SHA256,
            "bounds_sha256": BOUNDS_SHA256, "raw_call_rate": "1/2", "pairs": result,
            "scope": "Development only. One per-hand call probability shared across sizes for each pair. "
                     "Equal size weights are hypothetical; endpoints optimize the mean, not each size."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--bounds", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = build_report(args.fixture, args.bounds)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
