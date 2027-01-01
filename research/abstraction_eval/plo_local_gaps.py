"""Original-game local action diagnostics for bounded PLO turn/river policies."""

import argparse
import hashlib
import json
import math
from pathlib import Path

from research.abstraction_eval import plo_multicard_turn as fixture
from research.abstraction_eval import plo_turn_quality as game


def local_gaps(rows, policy, mode):
    """Evaluate every original information set with the continuation frozen.

    Counterfactual reach includes joint chance and the other player's actions.
    All legal original actions are visited, including zero-probability actions.
    """
    if mode not in game.MODES or not rows:
        raise ValueError("supported mode and nonempty deals required")
    if any(not math.isfinite(r[-1]) or r[-1] < 0 for r in rows) or abs(
            sum(r[-1] for r in rows) - 1) > 1e-9:
        raise ValueError("deal weights must be finite, nonnegative and normalized")
    records = {}

    def visit(node, row, chance, reach):
        if not isinstance(node, game.Node):
            return game.terminal_value(node, row)
        player = game.actor(node)
        info = game.key(node, row, player, "identity")
        try:
            prob = game.probability(policy, node, row, mode)
        except KeyError as error:
            raise ValueError("missing original policy coverage") from error
        if not math.isfinite(prob) or not 0 <= prob <= 1:
            raise ValueError("invalid policy probability")
        if info not in records:
            records[info] = {"probability": prob, "own_reach": reach[player],
                             "counterfactual": 0., "reach": 0., "q": [0., 0.],
                             "actions": game.actions(node),
                             "abstract_key": game.key(node, row, player, mode)}
        record = records[info]
        if (abs(record["probability"] - prob) > 1e-12 or
                abs(record["own_reach"] - reach[player]) > 1e-12):
            raise ValueError("inconsistent policy or own reach within original information set")
        counterfactual = chance * reach[1 - player]
        record["counterfactual"] += counterfactual
        record["reach"] += counterfactual * reach[player]
        values = []
        for a, action in enumerate(game.actions(node)):
            updated = list(reach)
            updated[player] *= prob if a else 1 - prob
            value = visit(game.step(node, action), row, chance, updated)
            record["q"][a] += counterfactual * (1 if player == 0 else -1) * value
            values.append(value)
        return (1 - prob) * values[0] + prob * values[1]

    value = sum(r[-1] * visit(game.Node(), r, r[-1], (1., 1.)) for r in rows)
    result = []
    for (player, public, history, hand), record in sorted(records.items()):
        cf, prob = record["counterfactual"], record["probability"]
        q = [v / cf for v in record["q"]] if cf else None
        gap = max(0., max(q) - ((1 - prob) * q[0] + prob * q[1])) if q else None
        result.append({"player": player, "public_turn": public[0],
                       "public_river": public[1] or None, "history": history,
                       "hand_index": hand, "second_action_probability": prob,
                       "actions": [{"action": a, "probability": p,
                                    "conditional_value_bb": q[i] if q else None}
                                   for i, (a, p) in enumerate(zip(record["actions"], (1-prob, prob)))],
                       "abstract_information_key": record["abstract_key"],
                       "own_reach": record["own_reach"],
                       "counterfactual_reach": cf, "on_policy_reach": record["reach"],
                       "status": "ok" if q else "zero_counterfactual_reach",
                       "conditional_action_values_bb": q,
                       "local_gap_bb": gap,
                       "reach_weighted_local_gap_bb": gap * record["reach"] if gap is not None else None})
    return {"schema": "plo-original-local-gaps/v1", "value_player0_bb": value,
            "information_sets": result,
            "action_value_convention": "conditional actor utility in BB, with frozen continuation",
            "interpretation": "original actions and frozen continuation; local gaps can overlap"}


def report(size, mode, iterations):
    if iterations < 1:
        raise ValueError("positive iterations required")
    hands = fixture.fixture(size)
    rows = fixture.make_deals(hands)
    policies = []
    training = game.train(rows, mode, (iterations,),
                          policy_observer=lambda _, policy: policies.append(policy))
    policy = policies[0]
    diagnostics = local_gaps(rows, policy, mode)
    value = game.evaluate(rows, policy, mode)
    if abs(diagnostics["value_player0_bb"] - value) > 1e-8:
        raise ArithmeticError("local replay differs from original policy value")
    br = [game.evaluate(rows, policy, mode, responder=p) for p in (0, 1)]
    gains = [max(0., br[0] - value), max(0., value - br[1])]
    spec = {"hole_cards": size, "hands": hands, "flop": game.FLOP, "turns": game.TURNS,
            "rivers": game.RIVERS, "weights": game.WEIGHTS, "mode": mode,
            "pot_bb": 10, "bet": "pot", "rake": 0, "iterations": iterations}
    encoded = json.dumps(sorted((repr(k), v) for k, v in policy.items())).encode()
    diagnostics.update({"specification": spec, "policy_sha256": hashlib.sha256(encoded).hexdigest(),
                        "global_deviation_gains_bb": gains, "global_nashconv_bb": sum(gains),
                        "training_summary": training[0],
                        "scope": "finite weighted turn/river game; local gaps do not sum to global BR"})
    for row in diagnostics["information_sets"]:
        row["private_cards"] = hands[row["player"]][row["hand_index"]]
    return diagnostics


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=int, choices=(4, 5, 6), required=True)
    parser.add_argument("--mode", choices=game.MODES, required=True)
    parser.add_argument("--iterations", type=int, default=100)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = report(args.cards, args.mode, args.iterations)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
