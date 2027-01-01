"""Fold fixed-policy future hands into a bounded solver-v3 current-hand tree."""

from fractions import Fraction
import math

from .model import WinnerPlayerPolicy, apply_outcome, distribution, evaluate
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


def classify_compatibility(left, right, *, mapping=None):
    """Classify complete identities. Mapping is explicit, caller-declared evidence."""
    def valid(identity):
        return (isinstance(identity, dict) and identity.get("schema") == CONTEXT_SCHEMA
                and isinstance(identity.get("hashes"), dict)
                and set(identity["hashes"]) == set(CONTEXT_HASH_ROLES)
                and all(isinstance(v, str) and v.startswith("sha256:") and len(v) == 71
                        for v in identity["hashes"].values()))
    if not valid(left) or not valid(right):
        return "unknown"
    if left == right:
        return "exact"
    changed = {role for role in CONTEXT_HASH_ROLES if left["hashes"][role] != right["hashes"][role]}
    if (mapping and mapping.get("source") == canonical_digest(left)
            and mapping.get("target") == canonical_digest(right)
            and set(mapping.get("roles", ())) == changed and mapping.get("description")):
        return "mapped"
    return "incompatible"


def native_number(value, action, outcome, field):
    try:
        converted = float(value)
    except (OverflowError, ValueError) as error:
        raise ValueError(f"{action} outcome {outcome}: {field} outside native double range") from error
    if not math.isfinite(converted) or (value != 0 and converted == 0):
        raise ValueError(f"{action} outcome {outcome}: {field} outside native double range")
    return converted


def build_port(state, rules, actions, future_policy, horizon, policy_id, max_nodes=100_000,
               *, context_parts=None):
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
    named_outcomes = {}
    if context_parts is not None and not set(context_parts) <= set(CONTEXT_HASH_ROLES):
        raise ValueError("unknown context role")
    for action_index, (name, outcomes) in enumerate(actions.items()):
        if not isinstance(name, str) or not name:
            raise ValueError("action names must be nonempty strings")
        chance_key = f"action:{action_index}"
        root_actions.append({"id": name, "child": chance_key})
        chance = []
        named_outcomes[name] = []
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
            nodes[key] = {"kind": "terminal"}
            probabilities[key] = str(outcome.probability)
            named_outcomes[name].append({"terminal": key, "probability": str(outcome.probability),
                                        "values": payoff})
            chance.append({"probability": native_number(outcome.probability, name, index, "probability"),
                           "child": key})
            nodes[key]["payoffs"] = {p: native_number(Fraction(v), name, index, f"payoff player {p}")
                                     for p, v in payoff.items()}
        nodes[chance_key] = {"kind": "chance", "outcomes": chance}
    parts = {role: None for role in CONTEXT_HASH_ROLES}
    verified_policy = type(future_policy) is WinnerPlayerPolicy
    policy_spec = future_policy.specification() if verified_policy else None
    parts.update({
        "canonical_game": "persistent-side-game/v1",
        "game_tree": {"actions": list(actions), "terminals": values, "probabilities": probabilities},
        "frozen_policy": {"id": policy_id, "horizon": horizon, "specification": policy_spec,
                          "provenance": "verified_specification" if verified_policy else "caller_declared"},
        "ordered_history": {"hand": state.hand},
        "seat_state": state.public(),
        "rules": {"version": rules.version, "penalty": str(rules.penalty)},
        "payoff": {"unit": rules.unit, "chip_to_utility": str(rules.chip_to_utility)},
        "legal_actions": list(actions),
        "chance_provenance": "declared rational offline outcomes",
        "range_provenance": "synthetic fixture",
        "rake": 0, "antes": 0, "pot_commitments_stacks": "abstract chip payoffs",
    })
    for role, value in (context_parts or {}).items():
        parts[role] = {"model": parts[role], "declared": value}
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
        "actions": named_outcomes, "policy_specification": policy_spec,
        "policy_provenance": "verified_specification" if verified_policy else "caller_declared",
        "uncertainty": "exact under declared fixed policy; model uncertainty unquantified",
        "limitations": ["no equilibrium guarantee", "unvalued marks at horizon",
                        "synthetic rules and public fixed future policy"],
    }
