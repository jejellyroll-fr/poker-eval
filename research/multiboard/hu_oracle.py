"""Exact best responses in a bounded two-board HU check/jam flop game."""

import argparse
import itertools
import json
from fractions import Fraction
from pathlib import Path

from settlement import ModelError, integer, joint_boards, settle_pots
from showdown import hand_score


def probability(value):
    if not isinstance(value, str):
        raise ModelError("probabilities and weights must be rational strings")
    try:
        return Fraction(value)
    except (ValueError, ZeroDivisionError) as error:
        raise ModelError("invalid rational") from error


def evaluate(deals, policies, ante):
    """Evaluate behavioral policies; each deal contains conditional chip values."""
    total = sum(d[2] for d in deals)
    value = Fraction(0)
    for i, j, weight, checked, called in deals:
        opening, response = policies[0][i]
        after_check, facing = policies[1][j]
        jam = facing * called + (1 - facing) * ante
        delayed = response * called - (1 - response) * ante
        value += weight * (opening * jam + (1 - opening) *
                           (after_check * delayed + (1 - after_check) * checked))
    return value / total


def best_responses(deals, policies, ante):
    """Enumerate pure information-set policies for each unilateral deviation."""
    value = evaluate(deals, policies, ante)
    best = [value, value]
    for seat in (0, 1):
        for bits in itertools.product((Fraction(0), Fraction(1)), repeat=2 * len(policies[seat])):
            candidate = [list(p) for p in policies]
            candidate[seat] = list(zip(bits[::2], bits[1::2]))
            trial = evaluate(deals, candidate, ante)
            best[seat] = max(best[seat], trial) if seat == 0 else min(best[seat], trial)
    return value, (best[0] - value, value - best[1])


def solve(data, max_deals=10000):
    if data.get("schema") != "pe-multiboard-hu-oracle/v1":
        raise ModelError("unsupported schema")
    if set(data) != {"schema", "deck", "private_types", "type_weights", "dead",
                     "flops", "variant", "stack", "ante", "policies"}:
        raise ModelError("unexpected fixture fields")
    if data["variant"] not in ("nlhe", "plo4"):
        raise ModelError("unsupported variant")
    stack = integer(data["stack"], "stack", 2, 10**9)
    ante = integer(data["ante"], "ante", 1, stack - 1)
    hands, weights, policies = data["private_types"], data["type_weights"], data["policies"]
    if not all(isinstance(x, list) and len(x) == 2 for x in (hands, weights, policies)):
        raise ModelError("two seats required")
    parsed = []
    for seat in range(2):
        if not 1 <= len(hands[seat]) <= 3 or len(weights[seat]) != len(hands[seat]) or len(policies[seat]) != len(hands[seat]):
            raise ModelError("one to three types with matching weights and policies required")
        if any(not isinstance(h, list) or len(h) != (2 if data["variant"] == "nlhe" else 4)
               for h in hands[seat]):
            raise ModelError("invalid private-card count")
        if len({tuple(sorted(h)) for h in hands[seat]}) != len(hands[seat]):
            raise ModelError("duplicate private type")
        if any(probability(w) <= 0 for w in weights[seat]):
            raise ModelError("type weights must be positive")
        row = []
        for policy in policies[seat]:
            keys = ("open", "facing") if seat == 0 else ("after_check", "facing")
            if not isinstance(policy, dict) or set(policy) != set(keys):
                raise ModelError("complete policy required")
            pair = tuple(probability(policy[k]) for k in keys)
            if any(not 0 <= p <= 1 for p in pair):
                raise ModelError("invalid action probability")
            row.append(pair)
        parsed.append(row)
    if not isinstance(data["flops"], list) or len(data["flops"]) != 2 or any(
            not isinstance(b, list) or len(b) != 3 for b in data["flops"]):
        raise ModelError("two flops required")
    integer(max_deals, "max_deals", 1, 100000)
    for seat in hands:
        for hand in seat:
            list(joint_boards(data["deck"], [hand], data["dead"], data["flops"], [0, 0],
                              max_deals=1))
    deals, count, pairs = [], 0, []
    for i, a in enumerate(hands[0]):
        for j, b in enumerate(hands[1]):
            # A collision makes the private pair impossible under this model.
            if set(a) & set(b):
                continue
            # Validate the shared deck and all exposed cards before costing work.
            draws = joint_boards(data["deck"], [a, b], data["dead"], data["flops"], [2, 2],
                                 max_deals=max_deals)
            n = sum(1 for _ in draws)
            count += n
            if count > max_deals:
                raise ModelError("total deal budget exceeded")
            pairs.append((i, j, a, b, n))
    for i, j, a, b, n in pairs:
        checked = called = 0
        for boards in joint_boards(data["deck"], [a, b], data["dead"], data["flops"], [2, 2],
                                   max_deals=max_deals):
            winners = []
            for board in boards:
                scores = [hand_score(a, list(board), data["variant"]),
                          hand_score(b, list(board), data["variant"])]
                winners.append([p for p in (0, 1) if scores[p] == max(scores)])
            for contribution in (ante, stack):
                awards = settle_pots(2, 0, 2, [{"amount": 2 * contribution,
                                     "eligible": [0, 1], "winners": winners}])
                if contribution == ante:
                    checked += awards[0] - ante
                else:
                    called += awards[0] - stack
        weight = probability(weights[0][i]) * probability(weights[1][j])
        deals.append((i, j, weight, Fraction(checked, n), Fraction(called, n)))
    if not deals:
        raise ModelError("no compatible private deals")
    value, gains = best_responses(deals, parsed, ante)
    return {"schema": "pe-multiboard-hu-oracle-result/v1", "joint_deals": count,
            "compatible_type_pairs": len(deals), "player0_ev": str(value),
            "unilateral_gains": list(map(str, gains)), "nash_conv": str(sum(gains)),
            "units": "chips", "scope": "two-board high-only, equal stacks, flop check/jam only"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--max-deals", type=int, default=10000)
    args = parser.parse_args()
    try:
        print(json.dumps(solve(json.loads(args.fixture.read_text()), args.max_deals), sort_keys=True))
    except (ValueError, KeyError, TypeError, OSError, AttributeError) as error:
        parser.exit(2, f"HU oracle: {error}\n")


if __name__ == "__main__":
    main()
