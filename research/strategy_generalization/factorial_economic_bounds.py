"""Bound hypothetical bet-versus-check contrasts on development pairs only."""

import argparse
import hashlib
import json
from collections import defaultdict
from fractions import Fraction
from pathlib import Path

from factorial_feature_bounds import FIXTURE_SHA256
from factorial_identifiability import compare_pair, inspect_context, rank
from minimax_json import decode_json_object

SIZES = (Fraction(1, 4), Fraction(33, 100), Fraction(1, 2), Fraction(3, 4), Fraction(1))


def economic_bounds(masses, differences, signs, pot, bet, rate):
    """Bound high-minus-low bet advantage with shared per-hand call probabilities.

    Masses are the unconditioned opponent probabilities. Differences are the
    high-minus-low probabilities after removing incompatible hands.
    """
    pot, bet, rate = map(Fraction, (pot, bet, rate))
    if (not masses or set(masses) != set(differences) or set(masses) != set(signs)
            or any(m <= 0 for m in masses.values()) or sum(masses.values()) != 1
            or sum(differences.values()) != 0 or any(s not in (-1, 0, 1) for s in signs.values())
            or not (pot > 0 and 0 < bet <= pot and 0 <= rate <= 1)):
        raise ValueError("invalid probability, payoff or call-rate inputs")

    # A fold returns the pot. Checking returns the showdown share.
    # A call adds or subtracts the bet for a win or loss, respectively.
    fold_advantage = {h: pot * (1 - Fraction(1 + signs[h], 2)) for h in masses}
    slope = {h: differences[h] * (bet * signs[h] - fold_advantage[h]) for h in masses}
    intercept = sum(differences[h] * fold_advantage[h] for h in masses)

    def endpoint(reverse):
        remaining, value = rate, intercept
        for hand in sorted(masses, key=lambda h: slope[h] / masses[h], reverse=reverse):
            allocated = min(remaining, masses[hand])
            value += slope[hand] * allocated / masses[hand]
            remaining -= allocated
        if remaining:
            raise ValueError("call rate exceeds available mass")
        return value

    return endpoint(False), endpoint(True)


def pair_inputs(high, low):
    compare_pair(high, low)
    a, b = inspect_context(high), inspect_context(low)
    total = sum(a["opponent"].values())
    masses = {h: w / total for h, w in a["opponent"].items() if w > 0}
    differences = {h: a["distribution"].get(h, 0) - b["distribution"].get(h, 0)
                   for h in masses}
    signs = {}
    for hand in masses:
        opponent_rank = rank(hand, a["board"])
        signs[hand] = (a["rank"] > opponent_rank) - (a["rank"] < opponent_rank)
    return masses, differences, signs


def build_report(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != FIXTURE_SHA256:
        raise ValueError("unexpected physical fixture digest")
    fixture = decode_json_object(raw)
    if (fixture.get("materialization_generation") != "physical-v2.1-generation-6"
            or fixture.get("candidate_outcomes_read") is not False):
        raise ValueError("expected outcome-blind physical generation 6")
    pairs = defaultdict(dict)
    for context in fixture["contexts"]:
        if context["split"] != "development" or context["design_slot"] != "positive_context_slot":
            continue
        variant = context["blocker_variant"]
        if variant not in ("high_blocker", "low_blocker") or variant in pairs[context["matched_pair_id"]]:
            raise ValueError("invalid or duplicate development pair")
        pairs[context["matched_pair_id"]][variant] = context
    if len(pairs) != 24:
        raise ValueError("expected 24 development pairs")
    rows = {}
    for pair_id, variants in sorted(pairs.items()):
        if set(variants) != {"high_blocker", "low_blocker"}:
            raise ValueError("incomplete development pair")
        high, low = variants["high_blocker"], variants["low_blocker"]
        inputs = pair_inputs(high, low)
        pot = Fraction(str(high["pot"]))
        sizes = {}
        for size in SIZES:
            rates = {}
            for rate in (Fraction(0), Fraction(1, 2), Fraction(1)):
                lo, hi = economic_bounds(*inputs, pot, pot * size, rate)
                rates[str(rate)] = {"minimum": str(lo), "maximum": str(hi)}
            sizes[str(size)] = rates
        rows[pair_id] = {"high": high["context_id"], "low": low["context_id"],
                         "pot": str(pot), "bounds": sizes}
    return {"schema": "pe-factorial-development-economic-bounds/v1",
            "fixture_sha256": FIXTURE_SHA256, "split": "development", "pairs": rows,
            "scope": "Hypothetical high-minus-low bet-versus-check advantage in chips. "
                     "Shared per-hand call probabilities, fold or call only, no further betting. "
                     "Rates refer to the unconditioned opponent range. Bounds are attainable "
                     "independently for each size and rate; no native policy or EV was evaluated."}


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
