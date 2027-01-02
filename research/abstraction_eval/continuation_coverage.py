"""Audit original-game histories following actions absent from an abstract lift."""
import math


def continuation_coverage(game, profile, mapping, max_nodes):
    """Measure profile and unilateral counterfactual reach after added actions.

    An added action is explicitly mapped to None. Counterfactual reach for a
    player omits that player's earlier action probabilities, allowing a best
    response to enter a branch with zero profile reach.
    """
    if game.num_players() != 2 or max_nodes <= 0:
        raise ValueError("positive node limit and two players required")
    rows, added = {}, set()
    nodes = 0

    def visit(state, reach, after_added):
        nonlocal nodes
        nodes += 1
        if nodes > max_nodes:
            raise ValueError("continuation traversal node limit exceeded")
        if state.is_terminal():
            return
        if state.is_chance_node():
            outcomes = list(state.chance_outcomes())
            if (not outcomes or any(not math.isfinite(p) or p < 0 for _, p in outcomes)
                    or abs(sum(p for _, p in outcomes) - 1) > 1e-9):
                raise ValueError("invalid chance probabilities")
            for action, probability in outcomes:
                visit(state.child(action), [r * probability for r in reach], after_added)
            return
        player = state.current_player()
        if player not in (0, 1):
            raise ValueError("unsupported player")
        key = (player, state.information_state_string(player))
        if key not in mapping:
            raise ValueError(f"missing continuation mapping at {key!r}")
        entry = mapping[key]
        legal = set(state.legal_actions(player))
        probs = profile.action_probabilities(state, player)
        if (set(probs) != legal or any(not math.isfinite(p) or p < 0 for p in probs.values())
                or abs(sum(probs.values()) - 1) > 1e-9):
            raise ValueError(f"invalid continuation policy at {key!r}")
        absent = {a for a, source, _ in entry["actions"] if source is None}
        if not absent <= legal:
            raise ValueError(f"invalid added action at {key!r}")
        added.update((player, key[1], action) for action in absent)
        if after_added:
            row = rows.setdefault(key, {"histories": 0, "on_policy_reach": 0.,
                "counterfactual_reach": [0., 0.], "fixed": "fixed_policy" in entry,
                "continuation_reason": entry.get("continuation_reason")})
            row["histories"] += 1
            row["on_policy_reach"] += reach[0]
            for p in range(2):
                row["counterfactual_reach"][p] += reach[p + 1]
        for action in sorted(legal):
            probability = probs[action]
            next_reach = [reach[0] * probability,
                          reach[1] * (1 if player == 0 else probability),
                          reach[2] * (1 if player == 1 else probability)]
            visit(state.child(action), next_reach, after_added or action in absent)

    visit(game.new_initial_state(), [1., 1., 1.], False)
    output = [{"player": p, "information_state": info, **row}
              for (p, info), row in sorted(rows.items())]
    return {"schema": "original-added-action-coverage/v1", "nodes": nodes,
            "added_actions": [{"player": p, "information_state": info, "action": a}
                              for p, info, a in sorted(added)],
            "continuation_information_sets": output,
            "interpretation": "Counterfactual reach omits the named player's action probabilities; "
            "sums across information sets are not probabilities."}
