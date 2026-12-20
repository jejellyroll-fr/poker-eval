"""Bridge the strategic constraint adapter to solver v3 ports and #455.

The port class implements the Python callbacks consumed by
``pypokereval.solver_v3_create`` (the Python surface of ``pe_vector_game_t``):

    is_terminal, is_chance, chance_outcome_count, chance_outcome_weight,
    apply_chance, acting_player, action_count, infoset_key, apply_action,
    terminal_values, and optionally strategy

Forced posts are exposed as deterministic one-outcome chance nodes. They never
create an optimizer lock or a policy row; their amounts remain in the declared
terminal payoffs and in the #455 context projections.

Fixed campaign locks are exported against the existing freeze lock contract
(#118, ``PE_INFOSET_LOCKED`` / ``PE_VALUES_LOCKED`` and the legacy
``cfr_storage_set_locked_strategy`` API). Periodic relock (#147/#148) is a
training-time EV-loss measurement for fixed locks; it is not an aggregate
constraint and is reported as unsupported here.
"""

from __future__ import annotations

from fractions import Fraction
from typing import Any

try:
    from .analysis_contract import (
        BRIDGE_SCHEMA,
        CONTEXT_SCHEMA,
        ELIGIBILITY_SCHEMA,
        ROW_SCHEMA,
        _complete_policy,
        _descriptor_mapping,
        _infoset_labels,
        _policy_lookup,
        aggregate_eligibility,
        build_analysis_rows,
        canonicalize_action_descriptor,
        rows_jsonl,
        rows_jsonl_sha256,
        solver_infoset_keys,
        stable_infoset_key,
    )
    from .constrained_equilibrium import (
        TOLERANCE,
        ZERO,
        canonical_digest,
        fail,
        fraction_text,
    )
except ImportError:  # pragma: no cover - direct script fallback
    from analysis_contract import (  # type: ignore
        BRIDGE_SCHEMA,
        CONTEXT_SCHEMA,
        ELIGIBILITY_SCHEMA,
        ROW_SCHEMA,
        _complete_policy,
        _descriptor_mapping,
        _infoset_labels,
        _policy_lookup,
        aggregate_eligibility,
        build_analysis_rows,
        canonicalize_action_descriptor,
        rows_jsonl,
        rows_jsonl_sha256,
        solver_infoset_keys,
        stable_infoset_key,
    )
    from constrained_equilibrium import (  # type: ignore
        TOLERANCE,
        ZERO,
        canonical_digest,
        fail,
        fraction_text,
    )

PORT_SCHEMA = "pe-solver-v3-port-export/v1"
LOCK_SCHEMA = "pe-solver-v3-lock-export/v1"
MAX_VECTOR_PLAYERS = 8
SOLVER_V3_CALLBACKS = (
    "is_terminal",
    "is_chance",
    "chance_outcome_count",
    "chance_outcome_weight",
    "apply_chance",
    "acting_player",
    "action_count",
    "infoset_key",
    "apply_action",
    "terminal_values",
)


def _decision_infosets(campaign: dict[str, Any]) -> dict[str, tuple[str, ...]]:
    game = campaign["game"]
    infosets: dict[str, tuple[str, ...]] = {}
    for node in game["nodes"].values():
        if node["kind"] != "decision":
            continue
        actions = tuple(action["id"] for action in node["actions"])
        previous = infosets.get(node["infoset"])
        if previous is not None and previous != actions:
            fail(f"infoset {node['infoset']} has inconsistent actions")
        infosets[node["infoset"]] = actions
    return infosets


class CampaignSolverV3Port:
    """Solver v3 callback port for one declared campaign tree."""

    def __init__(self, campaign: dict[str, Any]):
        self.campaign = campaign
        self.game = campaign["game"]
        self.nodes = self.game["nodes"]
        self.players = list(self.game["players"])
        if not 2 <= len(self.players) <= MAX_VECTOR_PLAYERS:
            fail(
                f"solver v3 port supports 2 to {MAX_VECTOR_PLAYERS} players; "
                f"campaign declares {len(self.players)}"
            )
        self.player_index = {player: index for index, player in enumerate(self.players)}
        self.optimizer = campaign["optimizer"]
        self.root = self.game["root"]
        self.infoset_keys = solver_infoset_keys(campaign)
        self.infoset_actions = _decision_infosets(campaign)

    def _node(self, state: Any) -> dict[str, Any]:
        if not isinstance(state, str) or state not in self.nodes:
            raise ValueError(f"unknown solver state {state!r}")
        return self.nodes[state]

    def is_terminal(self, state: Any) -> bool:
        return self._node(state)["kind"] == "terminal"

    def is_chance(self, state: Any) -> bool:
        return self._node(state)["kind"] in ("chance", "forced")

    def chance_outcome_count(self, state: Any) -> int:
        node = self._node(state)
        if node["kind"] == "forced":
            return 1
        if node["kind"] != "chance":
            raise ValueError(f"state {state!r} is not a chance node")
        return len(node["outcomes"])

    def chance_outcome_weight(self, state: Any, outcome: int) -> float:
        node = self._node(state)
        if node["kind"] == "forced":
            if outcome != 0:
                raise ValueError("forced node has one deterministic outcome")
            return 1.0
        if node["kind"] != "chance":
            raise ValueError(f"state {state!r} is not a chance node")
        outcomes = node["outcomes"]
        if not isinstance(outcome, int) or not 0 <= outcome < len(outcomes):
            raise ValueError(f"chance outcome {outcome!r} is out of range")
        return float(outcomes[outcome]["probability"])

    def apply_chance(self, state: Any, outcome: int) -> str:
        node = self._node(state)
        if node["kind"] == "forced":
            if outcome != 0:
                raise ValueError("forced node has one deterministic outcome")
            return node["child"]
        if node["kind"] != "chance":
            raise ValueError(f"state {state!r} is not a chance node")
        outcomes = node["outcomes"]
        if not isinstance(outcome, int) or not 0 <= outcome < len(outcomes):
            raise ValueError(f"chance outcome {outcome!r} is out of range")
        return outcomes[outcome]["child"]

    def acting_player(self, state: Any) -> int:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        return self.player_index[node["player"]]

    def action_count(self, state: Any) -> int:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        return len(node["actions"])

    def infoset_key(self, state: Any) -> int:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        return self.infoset_keys[node["infoset"]]

    def apply_action(self, state: Any, action: int) -> str:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        if not isinstance(action, int) or not 0 <= action < len(node["actions"]):
            raise ValueError(f"action index {action!r} is out of range")
        return node["actions"][action]["child"]

    def terminal_values(self, state: Any, reach: Any = None) -> list[list[float]]:
        node = self._node(state)
        if node["kind"] != "terminal":
            raise ValueError(f"state {state!r} is not terminal")
        combos = 1
        if reach is not None:
            if not isinstance(reach, list) or not reach:
                raise ValueError("terminal_values reach must be a non-empty list")
            combos = len(reach[0])
        return [
            [float(node["payoffs"][player])] * combos
            for player in self.players
        ]


class FrozenPolicySolverV3Port(CampaignSolverV3Port):
    """Campaign port with a complete frozen behavioral policy callback."""

    def __init__(self, campaign: dict[str, Any],
                 policy: dict[tuple[str | None, str], dict[str, Fraction]]):
        super().__init__(campaign)
        self.policy = policy

    def policy_for(self, state: Any) -> dict[str, Fraction]:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        infoset = node["infoset"]
        distribution = self.policy.get((node["player"], infoset))
        if distribution is None:
            distribution = self.policy.get((None, infoset))
        if distribution is None:
            raise ValueError(f"missing frozen policy for infoset {infoset}")
        actions = tuple(action["id"] for action in node["actions"])
        if set(distribution) != set(actions):
            raise ValueError(f"frozen policy for {infoset} does not match its actions")
        if any(value < ZERO for value in distribution.values()) or \
                abs(sum(distribution.values(), ZERO) - Fraction(1)) > TOLERANCE:
            raise ValueError(f"frozen policy for {infoset} is not normalized")
        return distribution

    def strategy(self, state: Any, key: int, action: int, combos: int) -> list[float]:
        node = self._node(state)
        if node["kind"] != "decision":
            raise ValueError(f"state {state!r} is not a decision node")
        if key != self.infoset_keys[node["infoset"]]:
            raise ValueError("frozen policy key does not match the state infoset")
        if not isinstance(action, int) or not 0 <= action < len(node["actions"]):
            raise ValueError(f"action index {action!r} is out of range")
        if not isinstance(combos, int) or combos < 1:
            raise ValueError("combos must be positive")
        action_id = node["actions"][action]["id"]
        probability = float(self.policy_for(state)[action_id])
        return [probability] * combos


def frozen_policy_from_report(campaign: dict[str, Any], report: dict[str, Any],
                              policy_id: str) -> dict[tuple[str | None, str], dict[str, Fraction]]:
    return _complete_policy(campaign, report, policy_id)


def build_solver_v3_port(campaign: dict[str, Any]) -> CampaignSolverV3Port:
    return CampaignSolverV3Port(campaign)


def build_frozen_policy_port(
    campaign: dict[str, Any], report: dict[str, Any], policy_id: str,
) -> FrozenPolicySolverV3Port:
    return FrozenPolicySolverV3Port(
        campaign, frozen_policy_from_report(campaign, report, policy_id)
    )


def export_solver_v3_port(campaign: dict[str, Any]) -> dict[str, Any]:
    """Describe the port projection without importing the compiled binding."""
    port = CampaignSolverV3Port(campaign)
    nodes = campaign["game"]["nodes"]
    infosets = []
    for infoset in sorted(port.infoset_keys):
        actions = list(port.infoset_actions[infoset])
        nodes_for_infoset = sorted(
            node_id for node_id, node in nodes.items()
            if node["kind"] == "decision" and node["infoset"] == infoset
        )
        players_for_infoset = sorted({
            nodes[node_id]["player"] for node_id in nodes_for_infoset
        })
        descriptors, canonical = _labels_for(actions, campaign)
        infosets.append({
            "infoset": infoset,
            "solver_v3_key": f"0x{port.infoset_keys[infoset]:016x}",
            "solver_v3_key_u64": port.infoset_keys[infoset],
            "player": players_for_infoset[0] if len(players_for_infoset) == 1 else None,
            "actions": actions,
            "action_descriptors": descriptors,
            "actions_canonical": canonical,
            "decision_nodes": nodes_for_infoset,
            "decision_node_count": len(nodes_for_infoset),
        })
    forced_nodes = sorted(
        node_id for node_id, node in nodes.items() if node["kind"] == "forced"
    )
    chance_nodes = sorted(
        node_id for node_id, node in nodes.items() if node["kind"] == "chance"
    )
    return {
        "schema": PORT_SCHEMA,
        "supported": True,
        "port_surface": list(SOLVER_V3_CALLBACKS),
        "optional_frozen_policy_callback": "strategy",
        "python_selector": "pypokereval.solver_v3_create",
        "c_port": "pe_vector_game_t",
        "players": port.players,
        "player_count": len(port.players),
        "optimizer": port.optimizer,
        "root": port.root,
        "infosets": infosets,
        "infoset_keys_sha256": _digest_keys(port.infoset_keys),
        "chance_nodes": chance_nodes,
        "forced_nodes": forced_nodes,
        "forced_nodes_as_deterministic_chance": forced_nodes,
        "terminal_node_count": sum(
            1 for node in nodes.values() if node["kind"] == "terminal"
        ),
        "forced_posts_are_not_voluntary_investments": True,
        "forbidden_uses": [
            "forced nodes never create optimizer infosets or policy rows",
            "the port does not convert campaign payoffs into production poker rules",
        ],
    }


def _labels_for(actions: list[str], campaign: dict[str, Any]) -> tuple[list[str], bool]:
    return _infoset_labels(actions, _descriptor_mapping(campaign))


def _digest_keys(keys: dict[str, int]) -> str:
    return canonical_digest({
        infoset: f"0x{key:016x}" for infoset, key in sorted(keys.items())
    })


def export_lock_records(campaign: dict[str, Any]) -> list[dict[str, Any]]:
    """Export campaign fixed locks against the v3 storage lock contract."""
    game = campaign["game"]
    optimizer = campaign["optimizer"]
    infoset_actions: dict[str, list[str]] = {}
    for node in game["nodes"].values():
        if node["kind"] == "decision" and node["player"] == optimizer:
            infoset_actions[node["infoset"]] = [
                action["id"] for action in node["actions"]
            ]
    keys = solver_infoset_keys(campaign)
    records: list[dict[str, Any]] = []
    for infoset, distribution in campaign["locks"].items():
        actions = infoset_actions.get(infoset)
        if actions is None:
            fail(f"lock references unknown optimizer infoset {infoset}")
        if set(distribution) != set(actions):
            fail(f"lock for {infoset} does not match its actions")
        values = [distribution[action] for action in actions]
        if any(value < ZERO for value in values) or \
                abs(sum(values, ZERO) - Fraction(1)) > TOLERANCE:
            fail(f"lock for {infoset} must be a complete normalized distribution")
        floats = [float(value) for value in values]
        if any(not (0.0 <= value <= 1.0) for value in floats) or \
                abs(sum(floats) - 1.0) > 1e-9:
            fail(f"lock for {infoset} fails the storage-port probability contract")
        records.append({
            "infoset": infoset,
            "solver_v3_key": f"0x{keys[infoset]:016x}",
            "solver_v3_key_u64": keys[infoset],
            "player": optimizer,
            "flags": ["PE_INFOSET_LOCKED"],
            "flag_mask": 1,
            "action_order": actions,
            "values": floats,
            "exact_values": [fraction_text(value) for value in values],
            "storage_arrays": {
                "PE_VALUES_LOCKED": "complete [action][combo] distribution; combo_count=1",
            },
            "combo_count": 1,
            "semantics": "freeze_complete_distribution_issue118",
            "legacy_cfr_api": "cfr_storage_set_locked_strategy",
            "relock_mode": False,
            "periodic_relock": False,
        })
    return records


def lock_contract_summary(campaign: dict[str, Any]) -> dict[str, Any]:
    return {
        "schema": LOCK_SCHEMA,
        "supported": True,
        "locks": export_lock_records(campaign),
        "fixed_lock_count": len(campaign["locks"]),
        "freeze_mode_supported": True,
        "periodic_relock_supported": False,
        "periodic_relock_reason": (
            "periodic relock (#147/#148) is a training-time EV-loss measurement "
            "for fixed node locks; aggregate constraints are enforced by the "
            "sequence-form LP and have no per-iteration lock target"
        ),
        "relock_ev_loss_claimed": False,
        "aggregate_constraints_are_not_locks": [
            constraint["id"] for constraint in campaign["constraints"]
        ],
        "aggregate_constraint_count": len(campaign["constraints"]),
        "fixed_locks_are_separate_from_aggregate_constraints": True,
    }


def _policy_summary(campaign: dict[str, Any], report: dict[str, Any],
                    policy_id: str) -> dict[str, Any]:
    entry = report["policies"][policy_id]
    if not entry.get("feasible") or not entry.get("behavioral_policy"):
        return {
            "available": False,
            "policy_id": policy_id,
            "reason": entry.get("reason") or "analysis policy is infeasible",
            "row_schema": ROW_SCHEMA,
            "context_schema": CONTEXT_SCHEMA,
            "eligibility_schema": ELIGIBILITY_SCHEMA,
        }
    rows = build_analysis_rows(campaign, report, policy_id)
    total = _total_reach(campaign, report, policy_id)
    positive = sum(1 for row in rows if row["reach_weight"] > 0.0)
    return {
        "available": True,
        "policy_id": policy_id,
        "row_schema": ROW_SCHEMA,
        "context_schema": CONTEXT_SCHEMA,
        "eligibility_schema": ELIGIBILITY_SCHEMA,
        "row_count": len(rows),
        "context_count": len({
            row["decision_context"]["decision_context_hash"] for row in rows
        }),
        "rows_jsonl_sha256": rows_jsonl_sha256(rows),
        "hand_mapping": "abstraction_key",
        "weight_kind": "realization_reach",
        "weight_semantics_status": "exact_finite_tree_enumeration",
        "rows_positive_reach": positive,
        "rows_zero_reach": len(rows) - positive,
        "reach_weight_sum": float(total),
        "reach_weight_sum_exact": fraction_text(total),
        "conditional_action_ev_available": False,
        "eligibility": aggregate_eligibility(rows),
        "per_row_eligibility": True,
        "context_identity_status": "complete_references_unverified",
        "analysis_scope": (
            "one row per optimizer decision-node occurrence; each row carries "
            "its own ordered-history context identity and eligibility; rows do "
            "not infer concrete cards, conditional EV, or tree navigation"
        ),
        "unsupported_cases": [
            "concrete card mapping",
            "conditional action EV and uncertainty",
            "verified context artifacts",
            "full-tree navigation",
            "aggregate frequency to unique hand-level strategy inference",
        ],
    }


def _total_reach(campaign: dict[str, Any], report: dict[str, Any],
                 policy_id: str) -> Fraction:
    policy = _complete_policy(campaign, report, policy_id)
    nodes = campaign["game"]["nodes"]
    total = ZERO

    def walk(node_id: str, probability: Fraction) -> None:
        nonlocal total
        node = nodes[node_id]
        kind = node["kind"]
        if kind == "terminal":
            return
        if kind == "chance":
            for outcome in node["outcomes"]:
                walk(outcome["child"], probability * outcome["probability"])
            return
        if kind == "forced":
            walk(node["child"], probability)
            return
        distribution = _policy_lookup(policy, campaign, node)
        if node["player"] == campaign["optimizer"]:
            total += probability
        for action in node["actions"]:
            walk(action["child"], probability * distribution[action["id"]])

    walk(campaign["game"]["root"], Fraction(1))
    return total


def attach_contracts(report: dict[str, Any], campaign: dict[str, Any]) -> None:
    """Attach solver-v3, lock and #455 analysis summaries to a report."""
    port_ok = 2 <= len(campaign["game"]["players"]) <= MAX_VECTOR_PLAYERS
    if port_ok:
        report["solver_v3_port"] = export_solver_v3_port(campaign)
    else:
        report["solver_v3_port"] = {
            "schema": PORT_SCHEMA,
            "supported": False,
            "reason": (
                f"pe_vector_game_t supports 2 to {MAX_VECTOR_PLAYERS} players; "
                f"campaign declares {len(campaign['game']['players'])}"
            ),
        }
    report["locks_contract"] = lock_contract_summary(campaign)
    if not port_ok:
        report["analysis_contract"] = {
            "schema": BRIDGE_SCHEMA,
            "supported": False,
            "reason": report["solver_v3_port"]["reason"],
        }
        return
    report["analysis_contract"] = {
        "schema": BRIDGE_SCHEMA,
        "supported": True,
        "row_schema": ROW_SCHEMA,
        "context_schema": CONTEXT_SCHEMA,
        "eligibility_schema": ELIGIBILITY_SCHEMA,
        "policies": {
            "unconstrained_br": _policy_summary(
                campaign, report, "unconstrained_br"
            ),
            "constrained_optimal": _policy_summary(
                campaign, report, "constrained_optimal"
            ),
        },
    }


__all__ = [
    "CampaignSolverV3Port",
    "FrozenPolicySolverV3Port",
    "attach_contracts",
    "build_analysis_rows",
    "build_frozen_policy_port",
    "build_solver_v3_port",
    "canonicalize_action_descriptor",
    "export_lock_records",
    "export_solver_v3_port",
    "lock_contract_summary",
    "rows_jsonl",
    "rows_jsonl_sha256",
    "solver_infoset_keys",
    "stable_infoset_key",
]
