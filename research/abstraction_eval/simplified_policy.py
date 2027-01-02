"""Validate complete rule-based policies in the bounded original PLO river game."""
import argparse
import hashlib
import json

from research.abstraction_eval import plo_river_lift as river
from research.abstraction_eval.matched_original_quality import original_gains


def strength_levels(ranks):
    """Ordinal rank within each seat's fixture, with equal hands sharing a level."""
    result = []
    for seat in ranks:
        order = sorted(set(seat))
        result.append([order.index(rank) / max(1, len(order) - 1) for rank in seat])
    return result


def compile_rules(rules, levels, baseline, overlap="reject", fallback="reject"):
    if overlap not in ("reject", "first") or fallback not in ("reject", "baseline"):
        raise ValueError("unsupported overlap or fallback policy")
    for rule in rules:
        if (set(rule) != {"node", "min", "max", "probability"}
                or rule["node"] not in sum(river.NODES, ())
                or not all(isinstance(rule[k], (int, float)) and 0 <= rule[k] <= 1
                           for k in ("min", "max", "probability"))
                or rule["min"] > rule["max"]):
            raise ValueError("invalid rule")
    profile, counts = [], {"matched": 0, "overlap": 0, "fallback": 0}
    for p in (0, 1):
        rows = {}
        for node in river.NODES[p]:
            for hand, level in enumerate(levels[p]):
                matches = [r for r in rules if r["node"] == node and r["min"] <= level <= r["max"]]
                if len(matches) > 1:
                    counts["overlap"] += 1
                    if overlap == "reject":
                        raise ValueError(f"overlapping rules at {node}/{hand}")
                if matches:
                    counts["matched"] += 1
                    rows[node, hand] = matches[0]["probability"]
                else:
                    counts["fallback"] += 1
                    if fallback == "reject":
                        raise ValueError(f"uncovered row at {node}/{hand}")
                    rows[node, hand] = baseline[p][node, hand]
        profile.append(rows)
    return profile, counts


CHILDREN = {"open0": (0, "after1", "facing1"), "after1": (1, "checkdown", "facing0"),
            "facing0": (0, "fold0", "showdown"), "facing1": (1, "fold1", "showdown")}


def local_losses(deals, profile):
    """Reach-weighted one-action deviations with the rest of the profile frozen."""
    sums = {}
    for i, j, share, weight in deals:
        hands = (i, j)
        leaves = {"checkdown": 10 * share - 5, "fold0": -5, "fold1": 5,
                  "showdown": 30 * share - 15}

        def value(node):
            if node in leaves:
                return leaves[node]
            p, left, right = CHILDREN[node]
            q = profile[p][node, hands[p]]
            return (1 - q) * value(left) + q * value(right)

        def visit(node, reach):
            if node in leaves or reach == 0:
                return
            p, left, right = CHILDREN[node]
            hand = hands[p]
            q = profile[p][node, hand]
            row = sums.setdefault((p, node, hand), [0., 0., 0.])
            row[0] += reach
            row[1] += reach * value(left) * (1 if p == 0 else -1)
            row[2] += reach * value(right) * (1 if p == 0 else -1)
            visit(left, reach * (1 - q))
            visit(right, reach * q)

        visit("open0", weight)
    records = []
    for p in (0, 1):
        for node in river.NODES[p]:
            for hand in sorted(h for n, h in profile[p] if n == node):
                reach, a, b = sums.get((p, node, hand), (0., 0., 0.))
                q = profile[p][node, hand]
                loss = max(0., max(a, b) - ((1 - q) * a + q * b))
                records.append({"player": p, "node": node, "hand_index": hand,
                                "reach": reach, "action_ev_bb": [a / reach, b / reach] if reach else None,
                                "local_loss_bb": loss / reach if reach else None,
                                "reach_weighted_loss_bb": loss})
    return records


def counterfactual_losses(deals, profile):
    """One-action values weighted by chance and opponent reach, including off-path rows."""
    sums = {}
    for i, j, share, weight in deals:
        hands = (i, j)
        leaves = {"checkdown": 10 * share - 5, "fold0": -5, "fold1": 5,
                  "showdown": 30 * share - 15}

        def value(node):
            if node in leaves:
                return leaves[node]
            p, left, right = CHILDREN[node]
            q = profile[p][node, hands[p]]
            return (1 - q) * value(left) + q * value(right)

        def visit(node, hero, reach):
            if node in leaves or reach == 0:
                return
            p, left, right = CHILDREN[node]
            hand = hands[p]
            q = profile[p][node, hand]
            if p == hero:
                row = sums.setdefault((p, node, hand), [0., 0., 0.])
                sign = 1 if p == 0 else -1
                row[0] += reach
                row[1] += reach * sign * value(left)
                row[2] += reach * sign * value(right)
                visit(left, hero, reach)
                visit(right, hero, reach)
            else:
                visit(left, hero, reach * (1 - q))
                visit(right, hero, reach * q)

        for hero in (0, 1):
            visit("open0", hero, weight)
    records = []
    for p in (0, 1):
        for node in river.NODES[p]:
            for hand in sorted(h for n, h in profile[p] if n == node):
                reach, a, b = sums.get((p, node, hand), (0., 0., 0.))
                q = profile[p][node, hand]
                loss = max(0., max(a, b) - ((1 - q) * a + q * b))
                records.append({"player": p, "node": node, "hand_index": hand,
                                "counterfactual_reach": reach,
                                "action_ev_bb": [a / reach, b / reach] if reach else None,
                                "weighted_loss_bb": loss})
    return records


def response_witnesses(deals, original, profile, pure):
    """Return reproducible pure responses and verify their gains by direct replay."""
    root = river.replay(deals, original, profile)
    witnesses = []
    for p in (0, 1):
        candidates = []
        for plan in pure[p]:
            candidate = list(profile)
            candidate[p] = plan
            candidates.append((river.replay(deals, original, candidate), plan))
        value, plan = (max if p == 0 else min)(candidates, key=lambda x: x[0])
        gain = (value - root) * (1 if p == 0 else -1)
        if gain < -1e-8:
            raise ArithmeticError("best response has negative gain")
        witnesses.append({"player": p, "deviation_value_bb": value, "gain_bb": max(0., gain),
                          "rows": [{"node": n, "hand_index": h, "probability": q}
                                   for (n, h), q in sorted(plan.items())]})
    return witnesses


def evaluate(size, rules, overlap="reject", fallback="reject"):
    hands, weights = river.fixture(size)
    deals, ranks = river.deals(hands, weights)
    solved = river.solve(size, "identity")
    baseline = [{(r["node"], r["hand_index"]): r["second_action_probability"] for r in rows}
                for rows in solved["lifted_rows"]]
    profile, coverage = compile_rules(rules, strength_levels(ranks), baseline, overlap, fallback)
    original = [list(range(len(seat))) for seat in hands]
    pure = river.plans(original)
    reports = []
    for name, policy in (("baseline", baseline), ("simplified", profile)):
        value, gains = original_gains(deals, original, policy, pure)
        witnesses = response_witnesses(deals, original, policy, pure)
        if any(abs(w["gain_bb"] - g) > 1e-8 for w, g in zip(witnesses, gains)):
            raise ArithmeticError("response witness differs from original BR")
        reports.append({"policy": name, "value_bb": value, "deviation_gains_bb": gains,
                        "nashconv_bb": sum(gains), "local_actions": local_losses(deals, policy),
                        "counterfactual_actions": counterfactual_losses(deals, policy),
                        "best_response_witnesses": witnesses,
                        "rows": [[{"node": n, "hand_index": h, "probability": q}
                                  for (n, h), q in sorted(policy[p].items())] for p in (0, 1)]})
    specification = {"cards": size, "board": river.BOARD, "hands": hands, "weights": weights,
                     "ranks": ranks, "pot_bb": 10, "bet_bb": 10, "sunk_bb": 5, "rake": 0}
    digest = hashlib.sha256(json.dumps(specification, sort_keys=True).encode()).hexdigest()
    return {"schema": "pe-simplified-river/v1", "cards": size, "board": river.BOARD,
            "specification": specification, "original_game_sha256": digest,
            "rules": rules, "overlap": overlap, "fallback": fallback, "coverage": coverage,
            "policies": reports, "scope": "finite weighted river; frozen continuation for local losses; "
            "exhaustive original best responses for global gains; local losses may overlap"}


def example_rules():
    return [{"node": node, "min": lo, "max": hi, "probability": prob}
            for node in sum(river.NODES, ())
            for lo, hi, prob in ((0., .5, 0.), (.75, 1., 1.))]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=int, choices=(4, 5, 6), required=True)
    parser.add_argument("--rules", help="JSON rule file; default uses the example rules")
    parser.add_argument("--overlap", choices=("reject", "first"), default="reject")
    parser.add_argument("--fallback", choices=("reject", "baseline"), default="reject")
    args = parser.parse_args()
    if args.rules:
        with open(args.rules, encoding="utf-8") as stream:
            rules = json.load(stream)
    else:
        rules = example_rules()
    print(json.dumps(evaluate(args.cards, rules, args.overlap, args.fallback), indent=2, allow_nan=False))
