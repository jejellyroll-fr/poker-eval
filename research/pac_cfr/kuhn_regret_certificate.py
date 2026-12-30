"""Audit unweighted vanilla CFR regret bounds on a finite Kuhn game."""

import argparse
from fractions import Fraction as F
from itertools import product
import json
from math import isqrt

from research.cd_cfr.kuhn_campaign import DEALS, KEYS, counterfactual, global_gap, payoff
from .local_regret_bound import audit_stored_local_regret, number


def sqrt_upper(value, scale=10**9):
    """Return a rational upper bound on the square root."""
    value = number(value)
    if value < 0 or scale < 1:
        raise ValueError("nonnegative value and positive scale required")
    scaled = value.numerator * scale * scale
    root = isqrt(scaled // value.denominator)
    if root * root * value.denominator < scaled:
        root += 1
    return F(root, scale)


def game_value(policy):
    def walk(cards, history):
        terminal = payoff(cards, history)
        if terminal is not None:
            return terminal
        player = len(history) % 2
        bet = policy[player, cards[player], history]
        return (1 - bet) * walk(cards, history + "p") + bet * walk(cards, history + "b")
    return sum((walk(cards, "") for cards in DEALS), F(0)) / len(DEALS)


def external_regrets(average_policy, total_profile_value, rounds):
    """Enumerate pure deviations against the opponent's average realization plan."""
    regrets = []
    for player in (0, 1):
        keys = [key for key in KEYS if key[0] == player]
        sign = 1 if player == 0 else -1
        best = None
        for choices in product((F(0), F(1)), repeat=len(keys)):
            candidate = dict(average_policy)
            candidate.update(zip(keys, choices))
            value = sign * game_value(candidate)
            best = value if best is None else max(best, value)
        regrets.append(rounds * best - sign * total_profile_value)
    return regrets


def run(rounds=10, epsilon=F(1, 100), quantum=F(1, 1000)):
    if not isinstance(rounds, int) or isinstance(rounds, bool) or not 1 <= rounds <= 100:
        raise ValueError("rounds must be between 1 and 100")
    epsilon = number(epsilon)
    quantum = number(quantum) if quantum is not None else None
    if epsilon < 0 or (quantum is not None and quantum <= 0):
        raise ValueError("invalid error or storage quantum")
    stored = {key: [F(0), F(0)] for key in KEYS}
    averages = {key: [F(0), F(0)] for key in KEYS}
    traces = {key: [] for key in KEYS}
    total_profile_value = F(0)
    for iteration in range(rounds):
        policies = {}
        for key in KEYS:
            positive = [max(F(0), r) for r in stored[key]]
            total = sum(positive)
            policies[key] = positive[1] / total if total else F(1, 2)
        regrets, reach = counterfactual(policies)
        total_profile_value += game_value(policies)
        for index, key in enumerate(KEYS):
            bet = policies[key]
            averages[key][0] += reach[key] * (1 - bet)
            averages[key][1] += reach[key] * bet
            true = regrets[key]
            # The exact counterfactual regrets are centered action values.
            # A bounded perturbation of either action is sufficient here.
            sign = 1 if (iteration + index) % 2 else -1
            estimated = [true[0] + sign * epsilon, true[1] - sign * epsilon]
            value = (1 - bet) * estimated[0] + bet * estimated[1]
            raw = [r + v - value for r, v in zip(stored[key], estimated)]
            rounded = ([round(r / quantum) * quantum for r in raw]
                       if quantum is not None else raw)
            # L1 is a rational upper bound on L2 storage error.
            rho = sum(abs(a - b) for a, b in zip(raw, rounded))
            traces[key].append({"true": true, "estimated": estimated, "epsilon": epsilon,
                                "stored": rounded, "storage_l2_bound": rho})
            stored[key] = rounded
    audits = [audit_stored_local_regret(traces[key]) for key in KEYS]
    if not all(audit["combined_bound_holds"] for audit in audits):
        raise ArithmeticError("local regret bound violated")
    by_player = [F(0), F(0)]
    for key, audit in zip(KEYS, audits):
        by_player[key[0]] += sqrt_upper(audit["potential_budget"]) + audit["perturbation_budget"]
    average_policy = {key: row[1] / sum(row) if sum(row) else F(1, 2)
                      for key, row in averages.items()}
    gap = global_gap(average_policy)
    bound = sum(by_player) / rounds
    external = external_regrets(average_policy, total_profile_value, rounds)
    if any(max(F(0), actual) > limit for actual, limit in zip(external, by_player)):
        raise ArithmeticError("player external regret bound violated")
    if gap != sum(external) / rounds or gap > bound:
        raise ArithmeticError("global NashConv bound violated")
    return {"schema": "pac-cfr-kuhn-regret-bound/v1", "rounds": rounds,
            "epsilon": str(epsilon), "storage_quantum": str(quantum),
            "player_cumulative_regret_bounds": list(map(str, by_player)),
            "player_external_regrets": list(map(str, external)),
            "nashconv": str(gap), "nashconv_upper_bound": str(bound),
            "scope": "exact Kuhn, unweighted vanilla regret matching and own-reach averaging"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--rounds", type=int, default=10)
    parser.add_argument("--epsilon", default="1/100")
    parser.add_argument("--quantum", default="1/1000")
    args = parser.parse_args()
    print(json.dumps(run(args.rounds, args.epsilon, args.quantum), indent=2))


if __name__ == "__main__":
    main()
