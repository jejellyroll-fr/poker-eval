"""Report whether checked-in solver artifacts support blocker ablation (#555).

This is a fail-closed capability audit. It never interprets synthetic
blocker-ablation values as solver-derived evidence and emits no EV estimates.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

SCHEMA = "pe-solver-blocker-readiness/v1"


def _is_complete_policy(value: Any) -> bool:
    """Accept only a nonempty node-to-action-vector policy document."""
    if not isinstance(value, dict) or not value:
        return False
    for node_id, vectors in value.items():
        if not str(node_id).isdigit() or not isinstance(vectors, list) or not vectors:
            return False
        if any(not isinstance(probability, (int, float)) or isinstance(probability, bool)
               or not math.isfinite(float(probability)) or not 0.0 <= float(probability) <= 1.0
               for probability in vectors):
            return False
        if abs(sum(float(probability) for probability in vectors) - 1.0) > 1e-9:
            return False
    return True


def _validate_transfer_experiments(experiments: Any) -> list[str]:
    if experiments is None:
        return []
    if not isinstance(experiments, list):
        return ["complete-transfer experiments field is not a list"]
    invalid: list[str] = []
    for index, experiment in enumerate(experiments):
        if not isinstance(experiment, dict):
            invalid.append(f"complete-transfer experiment {index} is not an object")
            continue
        policy = experiment.get("transferred_policy_by_node")
        if policy is not None and not _is_complete_policy(policy):
            invalid.append(f"complete-transfer experiment {index} has an incomplete persisted policy")
    return invalid


def assess(profile_rows: dict[str, Any], complete_transfer: dict[str, Any]) -> dict[str, Any]:
    profiles = profile_rows.get("profiles")
    invalid: list[str] = []
    well_formed = isinstance(profiles, list) and bool(profiles)
    if not well_formed:
        invalid.append("profile rows must contain a nonempty profiles list")

    has_conditional_ev = True
    has_policy_rows = True
    observed_seats: set[int] = set()
    node_count = row_count = 0
    profile_ids: set[str] = set()
    if well_formed:
        for profile_index, profile in enumerate(profiles):
            if not isinstance(profile, dict):
                invalid.append(f"profile {profile_index} is not an object")
                continue
            profile_id = profile.get("profile_id")
            if not isinstance(profile_id, str) or not profile_id or profile_id in profile_ids:
                invalid.append(f"profile {profile_index} has a missing or duplicate profile_id")
            else:
                profile_ids.add(profile_id)
            nodes = profile.get("nodes")
            if not isinstance(nodes, list) or not nodes:
                invalid.append(f"profile {profile_id!r} has no decision nodes")
                continue
            node_ids: set[int] = set()
            for node_index, node in enumerate(nodes):
                if not isinstance(node, dict):
                    invalid.append(f"profile {profile_id!r} node {node_index} is not an object")
                    continue
                node_id = node.get("node")
                actions = node.get("action_ids")
                rows = node.get("rows")
                player = node.get("player")
                if not isinstance(node_id, int) or node_id in node_ids:
                    invalid.append(f"profile {profile_id!r} has missing or duplicate node id")
                else:
                    node_ids.add(node_id)
                if player not in (0, 1):
                    invalid.append(f"profile {profile_id!r} node {node_id!r} has invalid acting seat")
                else:
                    observed_seats.add(player)
                if (not isinstance(actions, list) or not actions or
                        any(not isinstance(action, str) or not action for action in actions) or
                        len(set(actions)) != len(actions)):
                    invalid.append(f"profile {profile_id!r} node {node_id!r} has invalid action ids")
                    action_count = 0
                else:
                    action_count = len(actions)
                if not isinstance(rows, list) or not rows:
                    invalid.append(f"profile {profile_id!r} node {node_id!r} has no combo rows")
                    continue
                node_count += 1
                row_count += len(rows)
                hands: set[str] = set()
                for row_index, row in enumerate(rows):
                    prefix = f"profile {profile_id!r} node {node_id!r} row {row_index}"
                    if not isinstance(row, dict):
                        invalid.append(f"{prefix} is not an object")
                        continue
                    hand = row.get("hand")
                    if not isinstance(hand, str) or not hand or hand in hands:
                        invalid.append(f"{prefix} has missing or duplicate combo identity")
                    else:
                        hands.add(hand)
                    reach = row.get("reach_weight")
                    if (not isinstance(reach, (int, float)) or isinstance(reach, bool) or
                            not math.isfinite(float(reach)) or float(reach) < 0.0):
                        invalid.append(f"{prefix} has invalid reach weight")
                    evs = row.get("conditional_action_ev")
                    if (not isinstance(evs, list) or len(evs) != action_count or
                            any(not isinstance(value, (int, float)) or isinstance(value, bool)
                                or not math.isfinite(float(value)) for value in (evs or []))):
                        has_conditional_ev = False
                        invalid.append(f"{prefix} has incomplete or non-finite conditional EVs")
                    probs = row.get("action_probabilities")
                    if (not isinstance(probs, list) or len(probs) != action_count or
                            any(not isinstance(value, (int, float)) or isinstance(value, bool)
                                or not math.isfinite(float(value)) or not 0.0 <= float(value) <= 1.0
                                for value in (probs or [])) or
                            (isinstance(probs, list) and probs and
                             abs(sum(float(value) for value in probs) - 1.0) > 1e-9)):
                        has_policy_rows = False
                        invalid.append(f"{prefix} has invalid action probabilities")

    has_rows = bool(well_formed and node_count and row_count and not invalid)
    experiments = complete_transfer.get("experiments") if isinstance(complete_transfer, dict) else None
    has_complete_transfers = isinstance(experiments, list) and bool(experiments)
    # Current certified transfer reports summarize changed columns, but do not
    # persist the full target-seat action vector needed for paired traversal.
    has_persisted_transfer_policy = any(
        isinstance(experiment, dict) and _is_complete_policy(experiment.get("transferred_policy_by_node"))
        for experiment in (experiments or [])
    )
    blockers: list[str] = []
    supported_inputs = []
    seats = sorted(observed_seats)
    if has_conditional_ev and row_count:
        supported_inputs.append("per-combo conditional action EV rows for source profiles")
    if has_policy_rows and row_count:
        supported_inputs.append("per-combo source policy probabilities")
    if not has_rows:
        blockers.append("profile-row artifact lacks valid nonempty decision and combo rows")
    if not has_conditional_ev:
        blockers.append("complete finite conditional action EV vectors are unavailable")
    if not has_policy_rows:
        blockers.append("complete normalized per-combo action probabilities are unavailable")
    if not has_persisted_transfer_policy:
        blockers.append("no complete persisted transferred policy is available")
    campaign = complete_transfer.get("blocker_ablation", {}) if isinstance(complete_transfer, dict) else {}
    if not isinstance(campaign, dict):
        invalid.append("blocker_ablation campaign field is not an object")
        campaign = {}
    required_arms = {"frozen_solver", "blocker_blind", "nuts_only", "full_conditional"}
    arms = campaign.get("policy_arms", [])
    if not isinstance(arms, list) or any(not isinstance(arm, str) for arm in arms):
        invalid.append("blocker policy_arms must be a list of labels")
        arms = []
    has_complete_arms = required_arms.issubset(set(arms)) and campaign.get("all_policies_complete") is True
    opponent_models = campaign.get("opponent_models", [])
    has_opponent_models = (
        isinstance(opponent_models, list) and
        {"nominal", "worst_case"}.issubset(set(opponent_models)) and
        campaign.get("models_held_out") is True
    )
    has_matched_budget = campaign.get("shared_feature_tuning_coverage_budget") is True
    if not has_opponent_models:
        blockers.append("no held-out nominal/worst-case opponent response-model family beyond the frozen solver policy")
    if not has_complete_arms:
        blockers.append("no paired complete blocker-blind, nuts-only, and full blocker candidate policies")
    if not has_matched_budget:
        blockers.append("no matched solver-derived blocker campaign with shared feature, tuning, and coverage budgets")
    invalid.extend(_validate_transfer_experiments(experiments))
    status = "INVALID" if invalid else (
        "READY" if not blockers and has_rows and has_conditional_ev and has_policy_rows else
        ("PARTIAL" if has_rows and has_conditional_ev and has_policy_rows else "UNSUPPORTED")
    )
    return {
        "schema": SCHEMA,
        "status": status,
        "claim": ("Solver-derived blocker ablation is fully supported." if status == "READY" else
                  "No solver-derived blocker-ablation result is available."),
        "emitted_numerical_evidence": False,
        "available_artifact_capabilities": supported_inputs,
        "source_profile_row_coverage": {
            "profile_count": len(profiles) if isinstance(profiles, list) else 0,
            "decision_node_count": node_count,
            "combo_row_count": row_count,
            "acting_seats": seats,
            "includes_per_combo_reference_policy": has_policy_rows,
            "includes_conditional_action_ev": has_conditional_ev,
        },
        "complete_transfer_experiments_present": has_complete_transfers,
        "complete_transferred_policy_persisted": has_persisted_transfer_policy,
        "blockers": blockers,
        "invalid_evidence": invalid,
        "required_unblockers": [
            "persist hash-bound complete profiles for frozen reference, target-fit, and all blocker candidate arms",
            "declare a nominal frozen-solver opponent plus held-out and misspecified response models with compatible per-combo policies",
            "materialize blocker-conditioned compatible opponent ranges, fold/call/raise mass, showdown equity, and continuation values",
            "run four arms on identical weighted ranges, tree, tuning, complexity, coverage, and held-out contexts",
            "validate each blocker-conditioned value and root aggregation with an independent exhaustive oracle",
        ],
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    rows = json.loads((root / "results/solver-profile-rows-plo4-v4.json").read_text())
    transfer = json.loads((root / "results/solver-complete-policy-transfer-plo4-v1.json").read_text())
    print(json.dumps(assess(rows, transfer), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
