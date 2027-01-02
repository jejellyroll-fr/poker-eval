"""Certify attainable development economic bounds with primal and dual witnesses."""
import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction as F
from pathlib import Path

from factorial_economic_bounds import SIZES, pair_inputs
from factorial_feature_bounds import FIXTURE_SHA256
from minimax_json import decode_json_object

BOUNDS_SHA256 = "8700da9073043397f985f5c133ea5971b766adf24ee9ae6fcd495b73e7a92fab"


def payoffs(sign, pot, bet):
    share = F(1 + sign, 2)
    check = pot * share
    return pot - check, (check + bet * sign) - check


def make_witness(masses, differences, signs, pot, bet, rate, maximize):
    pay = {h: payoffs(signs[h], pot, bet) for h in masses}
    slopes = {h: differences[h] * (pay[h][1] - pay[h][0]) for h in masses}
    ordered = sorted(masses, key=lambda h: (slopes[h] / masses[h], h), reverse=maximize)
    remaining, calls, multiplier = F(rate), {}, None
    for hand in ordered:
        if not remaining:
            break
        amount = min(remaining, masses[hand])
        calls[hand] = amount / masses[hand]
        multiplier = slopes[hand] / masses[hand]
        remaining -= amount
    if remaining or multiplier is None:
        raise ValueError("witness requires a positive feasible call rate")
    value = sum(differences[h] * (pay[h][0] + calls.get(h, 0) * (pay[h][1] - pay[h][0]))
                for h in masses)
    return {"calls": {"".join(h): str(p) for h, p in sorted(calls.items())},
            "dual_rate_price": str(multiplier), "contrast_chips": str(value)}


def verify_witness(inputs, pot, bet, rate, maximize, witness):
    masses, differences, signs = inputs
    hands = {"".join(h): h for h in masses}
    calls = {}
    for key, value in witness["calls"].items():
        if key not in hands:
            raise ValueError("unknown opponent hand")
        calls[hands[key]] = F(value)
    if any(not 0 <= p <= 1 for p in calls.values()):
        raise ValueError("invalid call probability")
    if sum(masses[h] * calls.get(h, 0) for h in masses) != rate:
        raise ValueError("call rate differs")
    primal = dual = F(0)
    price = F(witness["dual_rate_price"])
    dual += price * rate
    for hand, mass in masses.items():
        sign = signs[hand]
        check = pot * F(1 + sign, 2)
        fold_net = pot - check
        call_net = (pot * F(1 + sign, 2) + bet * sign) - check
        d = differences[hand]
        probability = calls.get(hand, 0)
        primal += d * ((1 - probability) * fold_net + probability * call_net)
        dual += d * fold_net
        residual = d * (call_net - fold_net) - price * mass
        dual += max(F(0), residual) if maximize else min(F(0), residual)
    if primal != dual or primal != F(witness["contrast_chips"]):
        raise ValueError("primal and dual bounds differ")
    return primal


def build_report(fixture_path, bounds_path):
    raw, bound_raw = fixture_path.read_bytes(), bounds_path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256 or hashlib.sha256(bound_raw).hexdigest() != BOUNDS_SHA256:
        raise ValueError("unexpected fixture or bounds digest")
    fixture, bounds = decode_json_object(raw), decode_json_object(bound_raw)
    pairs = defaultdict(dict)
    for row in fixture["contexts"]:
        if row["split"] == "development" and row["design_slot"] == "positive_context_slot":
            pairs[row["matched_pair_id"]][row["blocker_variant"]] = row
    if set(pairs) != set(bounds["pairs"]):
        raise ValueError("development pair identities differ")
    result = {}
    for pair, variants in sorted(pairs.items()):
        high, low = variants["high_blocker"], variants["low_blocker"]
        inputs = pair_inputs(high, low)
        pot, rate = F(str(high["pot"])), F(1, 2)
        sizes = {}
        for size in SIZES:
            endpoints = {}
            for label, maximize in (("minimum", False), ("maximum", True)):
                witness = make_witness(*inputs, pot, pot * size, rate, maximize)
                value = verify_witness(inputs, pot, pot * size, rate, maximize, witness)
                if value != F(bounds["pairs"][pair]["bounds"][str(size)][str(rate)][label]):
                    raise ValueError("witness differs from archived bound")
                endpoints[label] = witness
            sizes[str(size)] = endpoints
        result[pair] = sizes
    return {"schema": "pe-factorial-economic-witnesses/v1", "fixture_sha256": FIXTURE_SHA256,
            "bounds_sha256": BOUNDS_SHA256, "raw_call_rate": "1/2", "pairs": result,
            "scope": "Development-only hypothetical fold/call policies. Each endpoint has a "
                     "per-hand primal response and exact dual price. Policies are independent "
                     "across sizes and pairs."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--bounds", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.fixture, args.bounds)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, sort_keys=True, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
