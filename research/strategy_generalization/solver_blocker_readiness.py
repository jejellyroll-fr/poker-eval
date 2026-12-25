"""Report whether checked-in solver artifacts support blocker ablation (#555).

This is a fail-closed capability audit. It never interprets synthetic
blocker-ablation values as solver-derived evidence and emits no EV estimates.
"""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

SCHEMA = "pe-solver-blocker-readiness/v1"
STRATEGY_SCHEMA = "pe-plo4-frozen-strategy/v1"
REQUIRED_ARMS = ("frozen_solver", "blocker_blind", "nuts_only", "full_conditional")
REQUIRED_MODELS = ("nominal", "worst_case")


def _is_probability(value: Any) -> bool:
    return (isinstance(value, (int, float)) and not isinstance(value, bool)
            and math.isfinite(value) and 0.0 <= value <= 1.0)


def _index_targets(documents: Any) -> dict[tuple[str, str], dict[str, Any]]:
    """Index profile-row profiles by (profile_id, tree hash)."""
    targets: dict[tuple[str, str], dict[str, Any]] = {}
    for document in documents:
        profiles = document.get("profiles") if isinstance(document, dict) else None
        for profile in profiles if isinstance(profiles, list) else []:
            if not isinstance(profile, dict):
                continue
            profile_id = profile.get("profile_id")
            tree = profile.get("tree")
            tree_hash = tree.get("hash") if isinstance(tree, dict) else None
            if isinstance(profile_id, str) and isinstance(tree_hash, str):
                targets[(profile_id, tree_hash)] = profile
    return targets


def _policy_errors(policy: Any, target: dict[str, Any]) -> list[str]:
    """Check node identities, combo coverage and action dimensions of a policy.

    ``target`` is a profile-rows profile: it is the authority for the decision
    nodes, their acting seats and actions, and the number of combos per seat.
    A malformed target is reported as an error, never treated as covered.
    """
    if not isinstance(policy, dict) or policy.get("schema") != STRATEGY_SCHEMA:
        return [f"is not a {STRATEGY_SCHEMA} document"]
    try:
        tree = target["tree"]
        combos = [entry["live_combos"] for entry in target["ranges"]]
        range_hashes = [entry["hash"] for entry in target["ranges"]]
        nodes = {node["node"]: (node["player"], node["action_ids"], len(node["rows"]))
                 for node in target["nodes"]}
        if len(nodes) != tree["decisions"] or any(
                count != combos[player] for player, _, count in nodes.values()):
            return ["target profile rows do not cover the declared target tree"]
    except (KeyError, TypeError, IndexError):
        return ["target profile rows are malformed"]
    errors: list[str] = []
    if policy.get("tree_hash") != tree.get("hash"):
        errors.append("tree hash differs from the target tree")
    if policy.get("range_hashes") != range_hashes:
        errors.append("range hashes differ from the target ranges")
    decisions = policy.get("decisions")
    if not isinstance(decisions, list):
        return errors + ["has no decision list"]
    seen: set[int] = set()
    for decision in decisions:
        node_id = decision.get("node") if isinstance(decision, dict) else None
        if type(node_id) is not int or node_id not in nodes or node_id in seen:
            errors.append(f"has an unknown or duplicate decision node {node_id!r}")
            continue
        seen.add(node_id)
        player, action_ids, combo_count = nodes[node_id]
        if type(decision.get("player")) is not int or decision["player"] != player:
            errors.append(f"node {node_id} has the wrong acting seat")
        if decision.get("action_ids") != action_ids:
            errors.append(f"node {node_id} has the wrong actions")
        matrix = decision.get("probabilities")
        if (not isinstance(matrix, list) or len(matrix) != len(action_ids) or
                any(not isinstance(row, list) or len(row) != combo_count or
                    not all(_is_probability(value) for value in row) for row in matrix)):
            errors.append(f"node {node_id} does not cover every action and combo")
        elif any(abs(sum(column) - 1.0) > 1e-9 for column in zip(*matrix)):
            errors.append(f"node {node_id} has a combo that is not normalized")
    if seen != set(nodes):
        errors.append(f"omits {len(set(nodes) - seen)} target decision nodes")
    return errors


def _check_transfers(
    experiments: Any,
    targets: dict[tuple[str, str], dict[str, Any]],
    persisted: Any,
) -> tuple[bool, list[str]]:
    """Return (every supported transfer is persisted in full, invalid evidence)."""
    if experiments is None:
        return False, []
    if not isinstance(experiments, list):
        return False, ["complete-transfer experiments field is not a list"]
    invalid: list[str] = []
    supported = covered = 0
    for index, experiment in enumerate(experiments):
        if not isinstance(experiment, dict):
            invalid.append(f"complete-transfer experiment {index} is not an object")
            continue
        if experiment.get("transferred_policy_by_node") is not None:
            invalid.append(
                f"complete-transfer experiment {index} has an incomplete persisted policy: "
                f"inline node vectors carry no combo coverage, persist a {STRATEGY_SCHEMA} document")
        if experiment.get("status") != "supported":
            continue
        supported += 1
        source = experiment.get("target_profile")
        transferred = experiment.get("transferred_profile")
        if not isinstance(source, dict) or not isinstance(transferred, dict):
            continue
        target = targets.get((str(source.get("profile_id")), str(source.get("tree_hash"))))
        strategy_hash = transferred.get("strategy_hash")
        matches = [
            document for document in persisted
            if isinstance(document, dict) and isinstance(strategy_hash, str)
            and document.get("strategy_hash") == strategy_hash
            and document.get("tree_hash") == source.get("tree_hash")
        ]
        if target is None or not matches:
            continue
        errors = _policy_errors(matches[0], target)
        if errors:
            invalid.extend(f"complete-transfer experiment {index} persisted policy {error}"
                           for error in errors)
        else:
            covered += 1
    return bool(supported) and covered == supported, invalid


def _check_campaign_policies(
    campaign: dict[str, Any],
    field: str,
    labels: tuple[str, ...],
    targets: dict[tuple[str, str], dict[str, Any]],
) -> tuple[bool, list[str]]:
    """Require one complete policy document per label on the campaign target."""
    documents = campaign.get(field)
    if documents is None:
        return False, []
    reference = campaign.get("target")
    if not isinstance(documents, dict) or not isinstance(reference, dict):
        return False, [f"campaign {field} requires an object and a target profile reference"]
    target = targets.get((str(reference.get("profile_id")), str(reference.get("tree_hash"))))
    if target is None:
        return False, [f"campaign {field} target is absent from the supplied profile rows"]
    invalid: list[str] = []
    for label in labels:
        if label not in documents:
            invalid.append(f"campaign {field} is missing {label}")
        else:
            invalid.extend(f"campaign {field} {label} {error}"
                           for error in _policy_errors(documents[label], target))
    return not invalid, invalid


def _reference_policy_status(documents: tuple[Any, ...]) -> str:
    """Say how far from equilibrium the audited solver profiles are."""
    gaps: list[float] = []
    for document in documents:
        profiles = document.get("profiles") if isinstance(document, dict) else None
        for profile in profiles if isinstance(profiles, list) else ():
            try:
                gap = profile["source_profile"]["certificate"]["nashconv_chips"]
            except (KeyError, TypeError):
                continue
            if type(gap) in (int, float) and math.isfinite(gap):
                gaps.append(gap)
    measured = (f"certified NashConv {min(gaps):.2f} to {max(gaps):.2f} chips"
                if gaps else "no NashConv certificate recorded")
    return ("the solver profiles are frozen bounded-iteration references "
            f"({measured}), not equilibria")


def assess(
    profile_rows: dict[str, Any],
    complete_transfer: dict[str, Any],
    target_profile_rows: tuple[dict[str, Any], ...] = (),
    persisted_policies: tuple[dict[str, Any], ...] = (),
) -> dict[str, Any]:
    """Audit which blocker-ablation inputs the supplied evidence establishes.

    ``target_profile_rows`` describes the trees that transferred policies were
    built for, and ``persisted_policies`` are the digest-verified strategy
    documents. Without them no transferred policy counts as persisted.
    """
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
                if type(node_id) is not int or node_id in node_ids:
                    invalid.append(f"profile {profile_id!r} has missing or duplicate node id")
                else:
                    node_ids.add(node_id)
                if type(player) is not int or player not in (0, 1):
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
    targets = _index_targets((profile_rows, *target_profile_rows))
    has_persisted_transfer_policy, transfer_errors = _check_transfers(
        experiments, targets, persisted_policies)
    invalid.extend(transfer_errors)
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
    # Labels and booleans are declarations: each one also needs its artifacts.
    arms = campaign.get("policy_arms", [])
    if not isinstance(arms, list) or any(not isinstance(arm, str) for arm in arms):
        invalid.append("blocker policy_arms must be a list of labels")
        arms = []
    arm_artifacts, arm_errors = _check_campaign_policies(
        campaign, "arm_policies", REQUIRED_ARMS, targets)
    invalid.extend(arm_errors)
    has_complete_arms = (arm_artifacts and set(REQUIRED_ARMS).issubset(arms)
                         and campaign.get("all_policies_complete") is True)
    models = campaign.get("opponent_models", [])
    if not isinstance(models, list) or any(not isinstance(model, str) for model in models):
        invalid.append("blocker opponent_models must be a list of labels")
        models = []
    model_artifacts, model_errors = _check_campaign_policies(
        campaign, "opponent_policies", REQUIRED_MODELS, targets)
    invalid.extend(model_errors)
    has_opponent_models = (model_artifacts and set(REQUIRED_MODELS).issubset(models)
                           and campaign.get("models_held_out") is True)
    if not has_opponent_models:
        blockers.append("no held-out nominal/worst-case opponent response-model family beyond the frozen solver profile, which is not an equilibrium")
    if not has_complete_arms:
        blockers.append("no paired complete blocker-blind, nuts-only, and full blocker candidate policies")
    # There is no validator for blocker-conditioned ranges, continuation values
    # or matched campaign results, so this audit never clears this blocker and
    # never reports READY.
    blockers.append("no matched solver-derived blocker campaign with shared feature, tuning, and coverage budgets")
    status = "INVALID" if invalid else (
        "PARTIAL" if has_rows and has_conditional_ev and has_policy_rows else "UNSUPPORTED"
    )
    return {
        "schema": SCHEMA,
        "status": status,
        "claim": "No solver-derived blocker-ablation result is available.",
        "emitted_numerical_evidence": False,
        "reference_policy_status": _reference_policy_status(
            (profile_rows, *target_profile_rows)),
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


def load_persisted_policies(directory: Path) -> tuple[dict[str, Any], ...]:
    """Load strategy documents listed by artifact indexes, verifying digests."""
    documents: list[dict[str, Any]] = []
    for index_path in sorted(directory.rglob("*artifact-index.json")):
        for entry in json.loads(index_path.read_text(encoding="utf-8"))["files"]:
            path = index_path.parent / entry["path"]
            # The digests cover LF bytes; a Windows checkout may hold CRLF.
            payload = path.read_bytes().replace(b"\r\n", b"\n")
            if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                raise ValueError(f"policy artifact digest mismatch: {path.name}")
            document = json.loads(payload)
            if document.get("schema") == STRATEGY_SCHEMA:
                documents.append(document)
    return tuple(documents)


def build_report(results: Path) -> dict[str, Any]:
    def read(name: str) -> dict[str, Any]:
        return json.loads((results / name).read_text(encoding="utf-8"))

    return assess(
        read("solver-profile-rows-plo4-v4.json"),
        read("solver-complete-policy-transfer-plo4-v1.json"),
        target_profile_rows=(read("solver-profile-rows-plo4-v3.json"),),
        persisted_policies=load_persisted_policies(results / "fixed-opponent-plo4-v1"),
    )


def main() -> None:
    results = Path(__file__).resolve().parent / "results"
    print(json.dumps(build_report(results), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
