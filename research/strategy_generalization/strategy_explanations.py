"""Deterministic, offline explanations backed only by versioned evidence."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import compose_one_seat_policy
from solver_profiles import canonical_profile_hash

SCHEMA = "pe-strategy-explanation/v1"


def _read(path: Path) -> tuple[dict[str, Any], str]:
    payload = path.read_bytes()
    return json.loads(payload), "sha256:" + hashlib.sha256(payload).hexdigest()


def _decision(profile: dict[str, Any], node_id: int) -> dict[str, Any]:
    return next(row for row in profile["decisions"] if int(row["node"]) == node_id)


def _row(profile: dict[str, Any], node_id: int, hand: str) -> dict[str, Any]:
    node = next(row for row in profile["nodes"] if int(row["node"]) == node_id)
    return next(row for row in node["rows"] if row["hand"] == hand)


def build_bundle(root: Path) -> dict[str, Any]:
    """Build a hash-bound explanation from the checked-in bounded PLO4 evidence."""
    result_dir = root / "results" / "fixed-opponent-plo4-v1"
    rels = {
        "manifest": "plo4-solver-two-raise-1-tree-manifest.json",
        "reference": "plo4-solver-two-raise-1-source-profile.json",
        "target_argmax": "target-fit-made-category-argmax-profile.json",
        "transfer": "v4-profile0-to-v3-profile1-certified_transfer-profile.json",
        "rows": "../solver-profile-rows-plo4-v3.json",
        "combo_attribution": "combo-attribution-v1.json",
        "blocker_context": "blocker-context-reconstruction-v1.json",
    }
    inputs: dict[str, dict[str, Any]] = {}
    hashes: dict[str, str] = {}
    for key, rel in rels.items():
        path = (result_dir / rel).resolve()
        inputs[key], hashes[key] = _read(path)
    manifest = inputs["manifest"]
    reference, argmax, transfer = inputs["reference"], inputs["target_argmax"], inputs["transfer"]
    if any(profile["tree_hash"] != manifest["tree_hash"] for profile in (reference, argmax, transfer)):
        raise ValueError("explanation policies do not share the manifest tree")
    manifest_range_hashes = [item["hash"] for item in manifest["ranges"]]
    if reference["range_hashes"] != manifest_range_hashes:
        raise ValueError("reference policy range provenance is invalid")
    row_profiles = inputs["rows"]["profiles"]
    rows = next(profile for profile in row_profiles
                if profile["profile_id"] == "plo4-solver-two-raise-1")
    attribution = inputs["combo_attribution"]
    blockers = inputs["blocker_context"]
    composed_argmax = compose_one_seat_policy(reference, argmax, 1)
    composed_transfer = compose_one_seat_policy(reference, transfer, 1)
    if attribution["tree_hash"] != manifest["tree_hash"] or blockers["tree_hash"] != manifest["tree_hash"]:
        raise ValueError("supporting evidence has a different tree hash")
    if attribution["target_policy_hash"] != composed_argmax["strategy_hash"] or \
            attribution["transferred_policy_hash"] != composed_transfer["strategy_hash"]:
        raise ValueError("combo attribution target hash differs from target argmax")
    blocker_rows = {(item["node"], item["hero_hand"]): item
                    for item in blockers["hero_conditioned_opponent_actions"]}
    combo_names = ["5c5d4h2c", "QcQdJdJh", "AcAhKcKh", "9h9d7s7h"]
    examples = []
    target_seat = 1
    combo_losses = attribution["isolated_combo_transfer_loss_chips"]
    nodes = ((0, "root"), (3, "r/check/bet:0.5"))
    for node_id, history in nodes:
        target_policy = _decision(argmax, node_id)
        transfer_policy = _decision(transfer, node_id)
        for combo_index, hand in enumerate(combo_names):
            source_row = _row(rows, node_id, hand)
            target_probs = [float(v[combo_index]) for v in target_policy["probabilities"]]
            transfer_probs = [float(v[combo_index]) for v in transfer_policy["probabilities"]]
            changed = any(abs(left - right) > 1e-12
                          for left, right in zip(target_probs, transfer_probs, strict=True))
            examples.append({
                "evidence_id": f"node-{node_id}-combo-{hand}",
                "node": node_id,
                "public_history": history,
                "acting_seat": target_seat,
                "combo": hand,
                "legal_actions": target_policy["action_ids"],
                "target_argmax_probabilities": target_probs,
                "transferred_probabilities": transfer_probs,
                "conditional_action_ev_chips": source_row["conditional_action_ev"],
                "combo_reach_weight": source_row["reach_weight"],
                "controlled_root_ev_loss_chips": combo_losses.get(hand, 0.0) if changed else 0.0,
                "causal_scope": "controlled per-combo policy intervention against frozen target-solver seat 0",
                "opponent_blocker_contexts": {
                    str(blocker_node): blocker_rows[(blocker_node, hand)]["action_mass"]
                    for blocker_node in (30, 45)
                },
            })
    bundle = {
        "schema": SCHEMA,
        "bundle_id": "plo4-river-target1-intervention-explanation-v1",
        "context": {
            "game": "heads-up PLO4 river",
            "board": manifest["board"],
            "tree_hash": manifest["tree_hash"],
            "target_profile_id": "plo4-solver-two-raise-1",
            "target_seat": target_seat,
            "frozen_opponent": "target solver policy, seat 0",
            "joint_weighted_mass": 16.75,
            "compatible_private_hand_pairs": 13,
        },
        "policies": {
            "reference_hash": reference["strategy_hash"],
            "target_argmax_candidate_hash": argmax["strategy_hash"],
            "transferred_candidate_hash": transfer["strategy_hash"],
            "target_argmax_composed_hash": canonical_profile_hash(composed_argmax),
            "transferred_composed_hash": canonical_profile_hash(composed_transfer),
        },
        "evidence": {key: {"path": rels[key], "sha256": digest}
                     for key, digest in hashes.items()},
        "attribution": {
            "tree_hash": attribution["tree_hash"],
            "root_ev_by_subset_seat1": attribution["root_ev_by_subset_seat1"],
            "node_interaction_chips": attribution["interaction_chips"],
            "shapley_economic_loss_chips": attribution["shapley_economic_loss_chips"],
            "reach_audit_max_abs_delta": blockers["reach_audit_max_abs_delta"],
            "pairwise_ev_audit_max_abs_delta": blockers["pairwise_ev_audit_max_abs_delta"],
        },
        "examples": examples,
        "unsupported": [
            {"claim": "population-level blocker benefit", "status": "UNSUPPORTED",
             "reason": "the evidence is one frozen target-solver opponent, not an observed population"},
            {"claim": "causal loss split into blocker removal vs showdown strength vs opponent reaction",
             "status": "UNSUPPORTED", "reason": "only controlled policy interventions are identified"},
        ],
        "uncertainty": "exact over the declared finite tree/ranges/policies; no sampling interval or population inference",
        "validity_boundaries": ["one board, tree, weighted range and source-target pair",
                                "target-fit is in-sample", "showdown uses repository Omaha evaluator"],
    }
    validate_bundle(bundle)
    return bundle


def validate_bundle(bundle: dict[str, Any]) -> None:
    if bundle.get("schema") != SCHEMA:
        raise ValueError("unsupported explanation schema")
    context = bundle.get("context", {})
    if context.get("tree_hash") != bundle.get("attribution", {}).get("tree_hash"):
        raise ValueError("explanation context tree hash mismatch")
    if not bundle.get("evidence") or not bundle.get("examples"):
        raise ValueError("explanation needs evidence and examples")
    for example in bundle["examples"]:
        probabilities = example["target_argmax_probabilities"] + example["transferred_probabilities"]
        if any(not math.isfinite(float(value)) or not 0 <= float(value) <= 1 for value in probabilities):
            raise ValueError("invalid action probability")
        width = len(example["legal_actions"])
        if len(example["target_argmax_probabilities"]) != width or len(example["transferred_probabilities"]) != width:
            raise ValueError("action probability width mismatch")
        if abs(sum(example["target_argmax_probabilities"]) - 1.0) > 1e-9 or abs(sum(example["transferred_probabilities"]) - 1.0) > 1e-9:
            raise ValueError("action probabilities do not normalize")
        for field in ("controlled_root_ev_loss_chips", "combo_reach_weight"):
            if not math.isfinite(float(example[field])):
                raise ValueError(f"non-finite {field}")
    for item in bundle["unsupported"]:
        if item.get("status") != "UNSUPPORTED" or "reason" not in item:
            raise ValueError("unsupported claims must preserve a reason")
        if "value" in item:
            raise ValueError("unsupported claims cannot carry an authoritative value")


def verify_evidence(root: Path, bundle: dict[str, Any]) -> None:
    """Verify referenced bytes against the digest ledger before rendering."""
    validate_bundle(bundle)
    result_dir = root / "results" / "fixed-opponent-plo4-v1"
    for item in bundle["evidence"].values():
        path = (result_dir / item["path"]).resolve()
        actual = "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != item["sha256"]:
            raise ValueError(f"evidence digest mismatch: {path.name}")


def render_summary(bundle: dict[str, Any]) -> str:
    validate_bundle(bundle)
    att = bundle["attribution"]
    return (f"{bundle['bundle_id']}: seat 1 EV {att['root_ev_by_subset_seat1']['none']:.10f} "
            f"to {att['root_ev_by_subset_seat1']['both']:.10f} chips; "
            f"node interaction {att['node_interaction_chips']:.10f} chips. "
            f"Scope: {bundle['uncertainty']}.")


def render_detail(bundle: dict[str, Any]) -> str:
    validate_bundle(bundle)
    return json.dumps(bundle, indent=2, sort_keys=True, allow_nan=False) + "\n"


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    output = here / "results" / "fixed-opponent-plo4-v1" / "strategy-explanation-v1.json"
    bundle = build_bundle(here)
    verify_evidence(here, bundle)
    output.write_text(render_detail(bundle), encoding="utf-8")
    print(render_summary(bundle))
