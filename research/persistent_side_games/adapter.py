"""Fold fixed-policy future hands into a bounded solver-v3 current-hand tree."""

from fractions import Fraction

from .model import apply_outcome, distribution, evaluate
from research.strategic_constraints.analysis_contract import (
    CONTEXT_HASH_ROLES, CONTEXT_SCHEMA,
)
from research.strategic_constraints.constrained_equilibrium import canonical_digest
from research.strategic_constraints.solver_bridge import CampaignSolverV3Port


def context_identity(parts):
    """Use the existing #455 role names; references describe this offline model."""
    if set(parts) != set(CONTEXT_HASH_ROLES):
        raise ValueError("all analysis context roles are required")
    return {"schema": CONTEXT_SCHEMA,
            "hashes": {role: canonical_digest(parts[role]) for role in CONTEXT_HASH_ROLES}}


def build_port(state, rules, actions, future_policy, horizon, policy_id, max_nodes=100_000):
    """One current decision with chance outcomes and exact future continuations.

    Actions map names to distributions of outcomes. Future behavior is fixed and
    may observe public state only. The current actor is the first seat.
    """
    if len(state.seats) != state.players or set(state.seats) != set(range(state.players)):
        raise ValueError("solver port requires all players seated at the root")
    if not actions or len(actions) > 16 or not policy_id:
        raise ValueError("bounded actions and a policy identity are required")
    if type(horizon) is not int or not 0 <= horizon <= 8:
        raise ValueError("horizon out of bounds")
    if type(max_nodes) is not int or not 1 <= max_nodes <= 100_000:
        raise ValueError("node budget out of bounds")
    nodes = {}
    root_actions = []
    used = 0
    values = {}
    probabilities = {}
    for action_index, (name, outcomes) in enumerate(actions.items()):
        if not isinstance(name, str) or not name:
            raise ValueError("action names must be nonempty strings")
        chance_key = f"action:{action_index}"
        root_actions.append({"id": name, "child": chance_key})
        chance = []
        for index, outcome in enumerate(distribution(outcomes)):
            following, immediate, _ = apply_outcome(state, outcome, rules)
            used += 1
            if used > max_nodes:
                raise ValueError("node budget exceeded")
            if horizon and used == max_nodes:
                raise ValueError("node budget exceeded")
            future, count = evaluate(following, rules, horizon, future_policy,
                                     max_nodes - used) if horizon else ((0,) * state.players, 0)
            used += count
            if used > max_nodes:
                raise ValueError("node budget exceeded")
            key = f"terminal:{action_index}:{index}"
            payoff = {str(p): str(immediate[p] + future[p]) for p in range(state.players)}
            values[key] = payoff
            nodes[key] = {"kind": "terminal", "payoffs": {
                p: float(Fraction(v)) for p, v in payoff.items()}}
            probabilities[key] = str(outcome.probability)
            chance.append({"probability": float(outcome.probability), "child": key})
        nodes[chance_key] = {"kind": "chance", "outcomes": chance}
    parts = {role: None for role in CONTEXT_HASH_ROLES}
    parts.update({
        "canonical_game": "persistent-side-game/v1",
        "game_tree": {"actions": list(actions), "terminals": values, "probabilities": probabilities},
        "frozen_policy": {"id": policy_id, "horizon": horizon},
        "ordered_history": {"hand": state.hand},
        "seat_state": state.public(),
        "rules": {"version": rules.version, "penalty": str(rules.penalty)},
        "payoff": {"unit": rules.unit, "chip_to_utility": str(rules.chip_to_utility)},
        "legal_actions": list(actions),
        "chance_provenance": "declared rational offline outcomes",
        "range_provenance": "synthetic fixture",
        "rake": 0, "antes": 0, "pot_commitments_stacks": "abstract chip payoffs",
    })
    identity = context_identity(parts)
    infoset = "side-game:" + canonical_digest(identity)
    nodes["root"] = {"kind": "decision", "player": str(state.seats[0]),
                     "infoset": infoset, "actions": root_actions}
    campaign = {"optimizer": {}, "game": {"players": [str(p) for p in range(state.players)],
                                         "root": "root", "nodes": nodes}}
    return CampaignSolverV3Port(campaign), campaign, {
        "schema": "pe-persistent-side-game-evaluation/v1",
        "context": identity, "horizon": horizon, "policy_id": policy_id,
        "edges": used, "unit": rules.unit, "terminal_values_exact": values,
        "uncertainty": "exact under declared fixed policy; model uncertainty unquantified",
        "limitations": ["no equilibrium guarantee", "unvalued marks at horizon",
                        "synthetic rules and public fixed future policy"],
    }
