"""Frozen-profile local action gaps in the original finite game.

Counterfactual reach excludes the acting player. These local deviations retain
the frozen continuation and do not constitute a global best response.
"""
import math


def local_action_gaps(game, profile, max_nodes, mapping=None):
    if max_nodes <= 0 or game.num_players() != 2:
        raise ValueError("positive node limit and two players required")
    rows = {}
    nodes = 0

    def probabilities(items, label):
        values = [float(p) for _, p in items]
        if (not values or any(not math.isfinite(p) or p < 0 for p in values)
                or abs(sum(values) - 1.0) > 1e-9):
            raise ValueError(label + " probabilities must sum to one")

    def visit(state, chance, reach, path):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("local gap traversal node limit exceeded")
        if state.is_terminal():
            values = [float(v) for v in state.returns()]
            if len(values) != 2 or any(not math.isfinite(v) for v in values):
                raise ValueError("invalid terminal utility")
            if abs(sum(values)) > 1e-9:
                raise ValueError("local gaps require zero-sum utility")
            return values
        if state.is_chance_node():
            outcomes = list(state.chance_outcomes())
            probabilities(outcomes, "chance")
            values = [0.0, 0.0]
            for action, probability in outcomes:
                child = visit(state.child(action), chance * probability, reach, path)
                for player in range(2):
                    values[player] += probability * child[player]
            return values

        player = state.current_player()
        if player not in (0, 1):
            raise ValueError("unsupported player")
        key = (player, state.information_state_string(player))
        if key in path:
            raise ValueError("repeated information set on one history")
        legal = tuple(sorted(state.legal_actions(player)))
        probs = profile.action_probabilities(state, player)
        if set(probs) != set(legal):
            raise ValueError("policy must cover exactly the legal actions")
        probabilities(list(probs.items()), "policy")
        if key not in rows:
            rows[key] = {"legal": legal, "policy": dict(probs), "own_reach": reach[player],
                         "counterfactual_reach": 0.0, "reach": 0.0,
                         "q": dict.fromkeys(legal, 0.0), "histories": 0}
        row = rows[key]
        if row["legal"] != legal or any(abs(row["policy"][a] - probs[a]) > 1e-9 for a in legal):
            raise ValueError("inconsistent information-set policy or actions")
        if abs(row["own_reach"] - reach[player]) > 1e-9:
            raise ValueError("local gaps require consistent own reach within an information set")
        counterfactual = chance * reach[1 - player]
        row["counterfactual_reach"] += counterfactual
        row["reach"] += counterfactual * reach[player]
        row["histories"] += 1
        values = [0.0, 0.0]
        for action in legal:
            next_reach = list(reach)
            next_reach[player] *= probs[action]
            child = visit(state.child(action), chance, next_reach, path | {key})
            row["q"][action] += counterfactual * child[player]
            for other in range(2):
                values[other] += probs[action] * child[other]
        return values

    expected = visit(game.new_initial_state(), 1.0, [1.0, 1.0], set())
    output = []
    summary = [{"information_sets": 0, "zero_counterfactual_reach": 0,
                "zero_on_policy_reach": 0} for _ in range(2)]
    for (player, info), row in sorted(rows.items()):
        stats = summary[player]
        stats["information_sets"] += 1
        cf = row["counterfactual_reach"]
        if cf == 0:
            stats["zero_counterfactual_reach"] += 1
        if row["reach"] == 0:
            stats["zero_on_policy_reach"] += 1
        q = {a: row["q"][a] / cf for a in row["legal"]} if cf > 0 else None
        gap = (max(q.values()) - sum(row["policy"][a] * q[a] for a in q)
               if q is not None else None)
        source = None
        continuation_reason = None
        if mapping is not None:
            if (player, info) not in mapping:
                raise ValueError("missing local diagnostic mapping")
            source = mapping[(player, info)]["abstract_information_state"]
            continuation_reason = mapping[(player, info)].get("continuation_reason")
        output.append({
            "player": player, "information_state": info,
            "abstract_information_state": source, "continuation_reason": continuation_reason,
            "histories": row["histories"],
            "on_policy_reach": row["reach"], "counterfactual_reach": cf,
            "status": "ok" if q is not None else "zero_counterfactual_reach",
            "actions": [{"action": a, "probability": row["policy"][a],
                         "conditional_value": q[a] if q is not None else None}
                        for a in row["legal"]],
            "local_gap": max(0.0, gap) if gap is not None else None,
            "reach_weighted_local_gap": max(0.0, gap) * row["reach"] if gap is not None else None,
        })
    return {"schema": "original-local-action-gaps/v1", "expected_returns": expected,
            "nodes": nodes, "players": summary, "information_sets": output,
            "interpretation": "one-action deviations with frozen continuation; overlapping gaps are not a global certificate"}
