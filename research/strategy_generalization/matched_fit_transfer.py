"""Matched target-fit/source-transfer diagnostics on corrected river rows.

This compares identical deterministic made-category rule generators on
v4-profile0 source and v3-profile1 target nodes. It is node-local only;
it makes no composed root-EV or fixed-opponent economic-loss claim.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from candidate_replay import evaluate_candidate
from cross_context_transfer import canonical_action_mapping_hash
from solver_profile_transfer import build_source_candidate, build_transfer_rows

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
SOURCE_REPORT = RESULTS / "solver-profile-rows-plo4-v4.json"
TARGET_REPORT = RESULTS / "solver-profile-rows-plo4-v3.json"
REPORT_PATH = RESULTS / "matched-fit-transfer-plo4-v1.json"
SOURCE_PROFILE_ID = "plo4-solver-flush-quads-0"
TARGET_PROFILE_ID = "plo4-solver-two-raise-1"


def _profile(path: Path, profile_id: str) -> dict[str, Any]:
    report = json.loads(path.read_text(encoding="utf-8"))
    matches = [p for p in report["profiles"] if p["profile_id"] == profile_id]
    if len(matches) != 1:
        raise ValueError(f"expected one profile {profile_id!r} in {path.name}")
    return matches[0]


def _category_support(node: dict[str, Any]) -> set[int]:
    return {int(row["made_category"]) for row in node["rows"]}


def evaluate() -> dict[str, Any]:
    source = _profile(SOURCE_REPORT, SOURCE_PROFILE_ID)
    target = _profile(TARGET_REPORT, TARGET_PROFILE_ID)
    source_nodes = {int(n["node"]): n for n in source["nodes"]}
    target_nodes = {int(n["node"]): n for n in target["nodes"]}
    nodes: list[dict[str, Any]] = []

    for node_id in sorted(set(source_nodes) & set(target_nodes)):
        source_node = source_nodes[node_id]
        target_node = target_nodes[node_id]
        if source_node["action_ids"] != target_node["action_ids"]:
            continue
        common = _category_support(source_node) & _category_support(target_node)
        if not common:
            continue
        source_digest = source_node["decision_context_hash"].removeprefix(
            "sha256:"
        )
        target_digest = target_node["decision_context_hash"].removeprefix(
            "sha256:"
        )
        actions = set(range(int(target_node["action_count"])))
        mapping = {str(i): i for i in sorted(actions)}
        mapping_hash = canonical_action_mapping_hash(mapping)
        source_candidate = build_source_candidate(source_node, source_digest)
        target_candidate = build_source_candidate(target_node, target_digest)
        source_candidate["rules"] = [
            rule for rule in source_candidate["rules"]
            if int(rule["threshold"]) in common
        ]
        target_candidate["rules"] = [
            rule for rule in target_candidate["rules"]
            if int(rule["threshold"]) in common
        ]
        # Both policies use the same common-category predicate budget, one
        # feature, matched actions, and the same deterministic fit procedure.
        if (len(source_candidate["rules"]) != len(common) or
                len(target_candidate["rules"]) != len(common)):
            raise ValueError(
                f"node {node_id}: matched rule budget {len(common)} not "
                f"satisfied by {len(source_candidate['rules'])}/"
                f"{len(target_candidate['rules'])} candidates"
            )
        source_candidate["context_sha256"] = target_digest
        target_rows = build_transfer_rows(target_node, target_digest)
        target_fit = evaluate_candidate(
            target_candidate,
            target_rows,
            expected_context_sha256=target_digest,
            allowed_features={"made_hand_score"},
            legal_actions=actions,
        )
        transferred = evaluate_candidate(
            source_candidate,
            target_rows,
            expected_context_sha256=target_digest,
            allowed_features={"made_hand_score"},
            legal_actions=actions,
        )
        nodes.append({
            "node": node_id,
            "acting_seat": target_node["player"],
            "action_ids": target_node["action_ids"],
            "source_context_sha256": source_digest,
            "target_context_sha256": target_digest,
            "action_mapping": mapping,
            "action_mapping_sha256": mapping_hash,
            "common_categories": sorted(common),
            "complexity": {
                "features": 1,
                "rules": len(common),
                "actions": len(actions),
            },
            "target_fit": target_fit,
            "source_transfer": transferred,
            "additional_transfer_regret_chips": (
                transferred["mean_local_regret_when_covered"] -
                target_fit["mean_local_regret_when_covered"]
            ),
        })

    if len(nodes) != 20:
        raise ValueError(f"expected 20 matched target nodes, found {len(nodes)}")
    return {
        "schema": "pe-strategy-generalization-matched-fit-transfer/v1",
        "source_profile": SOURCE_PROFILE_ID,
        "target_profile": TARGET_PROFILE_ID,
        "source_fixture": SOURCE_REPORT.name,
        "target_fixture": TARGET_REPORT.name,
        "candidate_family": "weighted-made-category-argmax-v1",
        "budget": {
            "features": 1,
            "rules": "same per matched node: common category support",
            "legal_actions": "same per matched node: identity mapped actions",
        },
        "tuning_attempts": 0,
        "selection": "diagnostic target-fit only; not held-out candidate selection",
        "target_tree_family": target["tree_family"],
        "target_tree_hash": target["tree"]["hash"],
        "node_count": len(nodes),
        "nodes": nodes,
        "limitations": [
            "Node-local river rows only; no policy composition or root economic EV.",
            "NashConv and fixed-opponent economic EV are not measured here.",
            "Source/target feature semantics and identity action mapping are explicit fixture assumptions.",
        ],
    }


def main() -> None:
    result = evaluate()
    REPORT_PATH.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n",
                           encoding="utf-8")
    print(json.dumps({"report": REPORT_PATH.name, "node_count": result["node_count"]}))


if __name__ == "__main__":
    main()
