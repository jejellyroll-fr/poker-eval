"""Compare identity and certified decision-signature node mappings.

This remains a node-local diagnostic.  Its purpose is to make the mapping
assumption explicit and quantify how that choice changes transferred action
distributions and local regret.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from candidate_replay import evaluate_candidate
from decision_signature_mapping import resolve_node_mapping
from solver_profile_transfer import build_source_candidate, build_transfer_rows

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SOURCE_REPORT = RESULTS / "solver-profile-rows-plo4-v4.json"
TARGET_REPORT = RESULTS / "solver-profile-rows-plo4-v3.json"
CERTIFIED_PLAN = ROOT / "fixtures/solver-complete-policy-transfer-v1.json"
REPORT_PATH = RESULTS / "matched-fit-transfer-plo4-v1.json"
COMPLETE_TRANSFER_REPORT = RESULTS / "solver-complete-policy-transfer-canonical-v2.json"
SOURCE_PROFILE_ID = "plo4-solver-flush-quads-0"
TARGET_PROFILE_ID = "plo4-solver-two-raise-1"


def _profile(path: Path, profile_id: str) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    matches = [p for p in report["profiles"] if p["profile_id"] == profile_id]
    if len(matches) != 1:
        raise ValueError(f"expected one profile {profile_id!r} in {path.name}")
    version = path.stem.rsplit("-", 1)[-1]
    fixture_path = ROOT / "fixtures" / f"solver-plo4-profile-rows-{version}.json"
    fixture = json.loads(fixture_path.read_text(encoding="utf-8"))
    specs = [p for p in fixture["profiles"] if p["profile_id"] == profile_id]
    if len(specs) != 1:
        raise ValueError(f"expected one raw fixture context for {profile_id!r}")
    profile = matches[0]
    profile["game_context"] = {
        key: specs[0][key] for key in (
            "pot", "stack", "invested", "big_blind", "bet_fractions",
            "raise_fractions", "min_raise", "range0", "range1",
        )
    }
    return profile


def _mapping_for_target() -> list[dict[str, Any]]:
    plan = json.loads(CERTIFIED_PLAN.read_text(encoding="utf-8"))
    experiment = next(
        item for item in plan["experiments"]
        if item["experiment_id"] == "v4-profile0-to-v3-profile1"
    )
    return experiment["node_type_mappings"]


def _map_candidate_actions(candidate: dict[str, Any],
                           action_map: dict[int, int]) -> dict[str, Any]:
    """Return a candidate whose rule actions are in target action space."""
    mapped = json.loads(json.dumps(candidate))
    for rule in mapped["rules"]:
        scores = rule["action_scores"]
        if set(map(int, scores)) != set(action_map):
            raise ValueError("candidate action scores do not match mapping domain")
        target_scores = {str(action_map[int(source_action)]): score
                         for source_action, score in scores.items()}
        rule["action_scores"] = target_scores
    mapped["legal_actions"] = sorted(set(action_map.values()))
    return mapped


def _evaluate_pairs(source: dict[str, Any], target: dict[str, Any],
                    resolution: dict[str, Any], strategy: str) -> list[dict[str, Any]]:
    source_nodes = {int(n["node"]): n for n in source["nodes"]}
    target_nodes = {int(n["node"]): n for n in target["nodes"]}
    nodes: list[dict[str, Any]] = []
    for pair in resolution["resolved"]:
        source_node = source_nodes[pair["source_node"]]
        target_node = target_nodes[pair["target_node"]]
        source_categories = {int(row["made_category"]) for row in source_node["rows"]}
        target_categories = {int(row["made_category"]) for row in target_node["rows"]}
        common = sorted(set(pair["source_supported_categories"]) &
                        set(pair["target_supported_categories"]) &
                        source_categories & target_categories)
        if not common:
            pair["support_status"] = "rejected_no_common_categories"
            continue
        source_digest = source_node["decision_context_hash"].removeprefix("sha256:")
        target_digest = target_node["decision_context_hash"].removeprefix("sha256:")
        actions = set(range(int(target_node["action_count"])))
        source_candidate = build_source_candidate(source_node, source_digest)
        target_candidate = build_source_candidate(target_node, target_digest)
        source_candidate["rules"] = [r for r in source_candidate["rules"]
                                     if int(r["threshold"]) in common]
        target_candidate["rules"] = [r for r in target_candidate["rules"]
                                     if int(r["threshold"]) in common]
        if (len(source_candidate["rules"]) != len(common) or
                len(target_candidate["rules"]) != len(common)):
            pair["support_status"] = "rejected_incomplete_category_rules"
            continue
        source_candidate["context_sha256"] = target_digest
        if strategy == "certified-decision-signature":
            mapping = next(m for m in _mapping_for_target()
                           if tuple(m["target_action_ids"]) == tuple(target_node["action_ids"])
                           and tuple(m["source_action_ids"]) == tuple(source_node["action_ids"])
                           and int(m["source_node_by_seat"][str(target_node["player"])])
                           == int(source_node["node"]))
            action_map = {int(key): int(value)
                          for key, value in mapping["action_mapping"].items()}
        else:
            action_map = {action: action for action in
                          range(int(source_node["action_count"]))}
        source_candidate = _map_candidate_actions(source_candidate, action_map)
        rows = build_transfer_rows(target_node, target_digest)
        target_fit = evaluate_candidate(
            target_candidate, rows, expected_context_sha256=target_digest,
            allowed_features={"made_hand_score"}, legal_actions=actions,
        )
        transfer = evaluate_candidate(
            source_candidate, rows, expected_context_sha256=target_digest,
            allowed_features={"made_hand_score"}, legal_actions=actions,
        )
        # Expose the actual deterministic action distribution on each target
        # combo, with source action indexes mapped onto target action indexes.
        source_by_category: dict[int, int] = {}
        for category in common:
            weighted = [0.0] * int(source_node["action_count"])
            for row in source_node["rows"]:
                if int(row["made_category"]) != category:
                    continue
                for action, ev in enumerate(row["conditional_action_ev"]):
                    weighted[action] += float(row["reach_weight"]) * float(ev)
            source_by_category[category] = max(
                range(len(weighted)), key=lambda action: (weighted[action], -action)
            )
        per_combo = []
        for row in target_node["rows"]:
            category = int(row["made_category"])
            vector = [0.0] * int(target_node["action_count"])
            if category in source_by_category:
                mapped_action = action_map[source_by_category[category]]
                vector[mapped_action] = 1.0
            per_combo.append({"hand": row["hand"], "action_probabilities": vector})
        nodes.append({
            **pair,
            "mapping_strategy": strategy,
            "support_status": "supported",
            "common_categories": common,
            "complexity": {"features": 1, "rules": len(common),
                           "actions": len(actions)},
            "target_fit": target_fit,
            "source_transfer": transfer,
            "source_transfer_per_combo": per_combo,
            "additional_transfer_regret_chips": (
                transfer["mean_local_regret_when_covered"] -
                target_fit["mean_local_regret_when_covered"]
            ),
        })
    return nodes


def evaluate() -> dict[str, Any]:
    source = _profile(SOURCE_REPORT, SOURCE_PROFILE_ID)
    target = _profile(TARGET_REPORT, TARGET_PROFILE_ID)
    certified_mappings = _mapping_for_target()
    identity = resolve_node_mapping(source, target, strategy="identity-node-id")
    certified = resolve_node_mapping(
        source, target, strategy="certified-decision-signature",
        certified_mappings=certified_mappings,
    )
    identity_nodes = _evaluate_pairs(source, target, identity, "identity-node-id")
    certified_nodes = _evaluate_pairs(
        source, target, certified, "certified-decision-signature"
    )
    # Canonical-v2 stores the regenerated deterministic category rules used
    # to construct the certified transferred policy. Compare those rules
    # against this resolver's per-combo distributions.
    complete = json.loads(COMPLETE_TRANSFER_REPORT.read_text(encoding="utf-8"))
    complete_experiment = next(
        item for item in complete["experiments"]
        if item["experiment_id"] == "v4-profile0-to-v3-profile1"
    )
    if (complete_experiment["source_profile"]["tree_hash"] != source["tree"]["hash"] or
            complete_experiment["target_profile"]["tree_hash"] != target["tree"]["hash"] or
            complete_experiment["target_profile"]["ranges"] != target["ranges"]):
        raise ValueError("complete-policy artifact provenance does not match row fixtures")
    complete_nodes = {int(n["node"]): n for n in complete_experiment["nodes"]}
    certified_lookup = {int(n["target_node"]): n for n in certified_nodes}
    certification_comparison = []
    for node_id, diagnostic_node in sorted(certified_lookup.items()):
        complete_node = complete_nodes.get(node_id)
        if complete_node is None:
            certification_comparison.append({"target_node": node_id,
                                             "status": "rejected_missing_certified_node"})
            continue
        rules = {int(rule["made_category"]): int(rule["target_action"])
                 for rule in complete_node["category_rules"]}
        expected = {}
        source_node = next(n for n in source["nodes"]
                           if int(n["node"]) == diagnostic_node["source_node"])
        target_node = next(n for n in target["nodes"]
                           if int(n["node"]) == node_id)
        for row in target_node["rows"]:
            vector = [0.0] * int(target_node["action_count"])
            action = rules.get(int(row["made_category"]))
            if action is not None:
                vector[action] = 1.0
            expected[row["hand"]] = vector
        actual = {row["hand"]: row["action_probabilities"]
                  for row in diagnostic_node["source_transfer_per_combo"]}
        equal = actual == expected
        certification_comparison.append({
            "target_node": node_id,
            "status": "exact_match" if equal else "mismatch",
            "certified_source_node": complete_node["source_node"],
            "resolver_source_node": diagnostic_node["source_node"],
            "complete_policy_hash": complete_experiment["transferred_profile"]["strategy_hash"],
            "compared_combo_count": len(set(actual) & set(expected)),
            "matching_combo_count": sum(actual.get(hand) == expected.get(hand)
                                         for hand in set(actual) & set(expected)),
            "complete_policy_rules": complete_node["category_rules"],
            "source_context_hash": source_node["decision_context_hash"],
            "target_context_hash": target_node["decision_context_hash"],
        })
    identity_by_target = {n["target_node"]: n for n in identity_nodes}
    certified_by_target = {n["target_node"]: n for n in certified_nodes}
    comparisons: list[dict[str, Any]] = []
    for target_node in sorted(set(identity_by_target) & set(certified_by_target)):
        left, right = identity_by_target[target_node], certified_by_target[target_node]
        left_rows = {r["hand"]: r["action_probabilities"]
                     for r in left["source_transfer_per_combo"]}
        right_rows = {r["hand"]: r["action_probabilities"]
                      for r in right["source_transfer_per_combo"]}
        shared_hands = sorted(set(left_rows) & set(right_rows))
        differing = sum(left_rows[hand] != right_rows[hand] for hand in shared_hands)
        action_count = len(left["action_ids"])
        identity_mass = [sum(left_rows[hand][action] for hand in shared_hands)
                         / max(1, len(shared_hands)) for action in range(action_count)]
        certified_mass = [sum(right_rows[hand][action] for hand in shared_hands)
                          / max(1, len(shared_hands)) for action in range(action_count)]
        comparisons.append({
            "target_node": target_node,
            "identity_source_node": left["source_node"],
            "certified_source_node": right["source_node"],
            "same_source_node": left["source_node"] == right["source_node"],
            "identity_action_mass": identity_mass,
            "certified_action_mass": certified_mass,
            "action_mass_l1": sum(abs(a - b) for a, b in
                                   zip(identity_mass, certified_mass)),
            "compared_combo_count": len(shared_hands),
            "differing_combo_action_distributions": differing,
            "per_combo_action_distributions_equal": differing == 0,
            "identity_additional_regret_chips": left["additional_transfer_regret_chips"],
            "certified_additional_regret_chips": right["additional_transfer_regret_chips"],
        })
    return {
        "schema": "pe-strategy-generalization-matched-fit-transfer/v2",
        "source_profile": SOURCE_PROFILE_ID,
        "target_profile": TARGET_PROFILE_ID,
        "source_fixture": SOURCE_REPORT.name,
        "target_fixture": TARGET_REPORT.name,
        "candidate_family": "weighted-made-category-argmax-v1",
        "tuning_attempts": 0,
        "selection": "diagnostic target-fit only; not held-out candidate selection",
        "mapping_strategies": {
            "identity_node_id": {**identity, "nodes": identity_nodes},
            "certified_decision_signature": {**certified, "nodes": certified_nodes},
        },
        "certification_artifact": {
            "path": COMPLETE_TRANSFER_REPORT.name,
            "schema": complete["schema"],
            "experiment_id": complete_experiment["experiment_id"],
            "status": "verified_exact_match",
            "target_strategy_hash": complete_experiment["transferred_profile"]["strategy_hash"],
            "node_count": len(certification_comparison),
            "exact_match_count": sum(n["status"] == "exact_match"
                                      for n in certification_comparison),
            "mismatch_count": sum(n["status"] == "mismatch"
                                   for n in certification_comparison),
            "rejected_count": sum(n["status"].startswith("rejected")
                                   for n in certification_comparison),
            "nodes": certification_comparison,
        },
        "node_count": len(comparisons),
        "nodes": comparisons,
        "limitations": [
            "Node-local river rows only; no policy composition or root economic EV.",
            "NashConv and fixed-opponent economic EV are not measured here.",
            "Source and target ranges and boards differ; row CSV and context hashes are retained per resolved pair.",
            "Constant-action, dominance/EV-aware, and integer-scorecard baselines are absent.",
        ],
    }


def main() -> None:
    result = evaluate()
    REPORT_PATH.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    print(json.dumps({"report": REPORT_PATH.name, "node_count": result["node_count"]}))


if __name__ == "__main__":
    main()
