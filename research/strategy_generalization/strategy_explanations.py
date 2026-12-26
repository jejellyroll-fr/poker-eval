"""Deterministic, offline explanations backed only by versioned evidence."""

from __future__ import annotations

import hashlib
import json
import math
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    validate_target_row_profile_context,
)
from solver_blocker_ablation import build_four_arms
from solver_profiles import canonical_profile_hash

SCHEMA = "pe-strategy-explanation/v1"


def _canonical_bytes(path: Path) -> bytes:
    """Evidence digests cover LF bytes; a Windows checkout may hold CRLF."""
    return path.read_bytes().replace(b"\r\n", b"\n")


def _read(path: Path) -> tuple[dict[str, Any], str]:
    payload = _canonical_bytes(path)
    return json.loads(payload), "sha256:" + hashlib.sha256(payload).hexdigest()


def _decision(profile: dict[str, Any], node_id: int) -> dict[str, Any]:
    return next(row for row in profile["decisions"] if int(row["node"]) == node_id)


def _row(profile: dict[str, Any], node_id: int, hand: str) -> dict[str, Any]:
    node = next(row for row in profile["nodes"] if int(row["node"]) == node_id)
    return next(row for row in node["rows"] if row["hand"] == hand)


def require_claimed_actions(
    examples: list[dict[str, Any]], node: int, combo: str, target: str, transferred: str
) -> dict[str, Any]:
    """Return the example only if both policies mostly play the claimed actions."""
    example = next(row for row in examples if row["node"] == node and row["combo"] == combo)
    actions = example["legal_actions"]
    for key, claimed in (("target_argmax_probabilities", target),
                         ("transferred_probabilities", transferred)):
        probabilities = example[key]
        if actions[probabilities.index(max(probabilities))] != claimed:
            raise ValueError(f"claimed pattern is not supported for {combo} at node {node}")
    return example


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
        "blocker_context": "../blocker-context-reconstruction-plo4-v1.json",
        "blocker_ablation": "solver-blocker-ablation-v4.json",
        "blocker_certificates": "native-blocker-ablation-certification-v1.json",
        "root_certificates": "fixed-opponent-root-ev-plo4-v2.json",
        "complete_profile_certificates": "five-complete-profile-certificates-v1.json",
        "opponent_robustness": "../opponent-robustness-v1.json",
    }
    inputs: dict[str, dict[str, Any]] = {}
    hashes: dict[str, str] = {}
    for key, rel in rels.items():
        path = (result_dir / rel).resolve()
        inputs[key], hashes[key] = _read(path)
    manifest = inputs["manifest"]
    reference, argmax, transfer = inputs["reference"], inputs["target_argmax"], inputs["transfer"]
    for label, profile in (("reference", reference), ("target_argmax", argmax),
                           ("transfer", transfer)):
        if profile.get("strategy_hash") != canonical_profile_hash(profile):
            raise ValueError(f"explanation policy content hash mismatch: {label}")
    if any(profile["tree_hash"] != manifest["tree_hash"] for profile in (reference, argmax, transfer)):
        raise ValueError("explanation policies do not share the manifest tree")
    manifest_range_hashes = [item["hash"] for item in manifest["ranges"]]
    if reference["range_hashes"] != manifest_range_hashes:
        raise ValueError("reference policy range provenance is invalid")
    row_profiles = inputs["rows"]["profiles"]
    rows = next(profile for profile in row_profiles
                if profile["profile_id"] == "plo4-solver-two-raise-1")
    validate_target_row_profile_context(reference, rows, manifest,
                                        expected_profile_id="plo4-solver-two-raise-1")
    if rows["source_profile"]["strategy_hash"] != reference["strategy_hash"]:
        raise ValueError("row source strategy differs from the reference policy")
    attribution = inputs["combo_attribution"]
    blockers = inputs["blocker_context"]
    ablation = inputs["blocker_ablation"]
    blocker_certificates = inputs["blocker_certificates"]["rows"]
    opponent_robustness = inputs["opponent_robustness"]
    root_certificates = inputs["root_certificates"]
    complete_certificates = inputs["complete_profile_certificates"]["results"]
    if [item["hash"] for item in rows["ranges"]] != manifest_range_hashes:
        raise ValueError("row profile range hashes differ from the manifest")
    composed_reference = compose_one_seat_policy(reference, reference, 1)
    composed_argmax = compose_one_seat_policy(reference, argmax, 1)
    composed_transfer = compose_one_seat_policy(reference, transfer, 1)
    if opponent_robustness["target_context"]["tree_hash"] != manifest["tree_hash"]:
        raise ValueError("opponent robustness evidence has a different tree hash")
    if attribution["tree_hash"] != manifest["tree_hash"] or blockers["tree_hash"] != manifest["tree_hash"]:
        raise ValueError("supporting evidence has a different tree hash")
    if ablation["metadata"]["tree_hash"] != manifest["tree_hash"] or \
            root_certificates["tree_hash"] != manifest["tree_hash"] or \
            inputs["complete_profile_certificates"]["tree_hash"] != manifest["tree_hash"]:
        raise ValueError("certificate evidence has a different tree hash")
    if attribution["target_policy_hash"] != composed_argmax["strategy_hash"] or \
            attribution["transferred_policy_hash"] != composed_transfer["strategy_hash"]:
        raise ValueError("combo attribution target hash differs from target argmax")
    expected_ranges = manifest_range_hashes
    for label, candidate, composed in (
            ("target_solver-seat1", reference, composed_reference),
            ("target_fit_made_category_argmax-seat1", argmax, composed_argmax),
            ("certified_source_row_argmax-seat1", transfer, composed_transfer)):
        certificate = next(item for item in root_certificates["results"]
                           if item["label"] == label)
        if (certificate.get("candidate_policy_hash") != candidate["strategy_hash"]
                or certificate.get("composed_policy_hash") != composed["strategy_hash"]
                or certificate.get("tree_hash") != manifest["tree_hash"]
                or certificate.get("range_hashes") != expected_ranges):
            raise ValueError(f"root certificate policy provenance mismatch: {label}")
    for label, candidate in (("target_solver", reference),
                             ("target_fit_category_argmax", argmax),
                             ("certified_transfer", transfer)):
        complete = complete_certificates[label]
        if (complete.get("policy_hash") != candidate["strategy_hash"]
                or complete.get("tree_hash", manifest["tree_hash"]) != manifest["tree_hash"]):
            raise ValueError(f"complete profile certificate policy mismatch: {label}")
    reproduction = opponent_robustness["reproduction_ranges"]
    arm_hashes: dict[tuple[int, str], str] = {}
    for seat in (0, 1):
        arms, _ = build_four_arms(
            reference, rows, manifest, (reproduction["range0"], reproduction["range1"]),
            profile_id="plo4-solver-two-raise-1", seat=seat)
        for arm, arm_id in zip("ABCD", (
                "frozen_solver_reference", "blocker_blind_category_heuristic",
                "nuts_blocker_only_heuristic", "full_conditional_combo_heuristic"),
                strict=True):
            composed = reference if arm == "A" else compose_one_seat_policy(
                reference, arms[arm_id], seat)
            arm_hashes[(seat, arm)] = composed["strategy_hash"]
    certified_arms = {(item["hero_seat"], item["arm"]): item["strategy_hash"]
                      for item in blocker_certificates}
    if len(blocker_certificates) != len(arm_hashes) or certified_arms != arm_hashes:
        raise ValueError("blocker certificate policy provenance mismatch")
    blocker_rows = {(item["node"], item["hero_hand"]): item
                    for item in blockers["hero_conditioned_opponent_actions"]}
    combo_names = [str(item) for item in attribution["combo_order_seat1"]]
    if len(combo_names) != int(argmax["combo_width"]):
        raise ValueError("verified combo order does not match policy width")
    if any([row["hand"] for row in node["rows"]] != combo_names
           for node in rows["nodes"] if int(node["player"]) == 1):
        raise ValueError("combo order differs from the exported row order")
    target_context = opponent_robustness["target_context"]
    if target_context["range_hashes"] != manifest_range_hashes:
        raise ValueError("opponent robustness evidence has different range hashes")
    certificate_rows = root_certificates["results"]

    def root_result(label: str) -> dict[str, Any]:
        return next(item for item in certificate_rows if item["label"] == label)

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
            target_root = _decision(argmax, 0)
            transfer_root = _decision(transfer, 0)
            target_check = float(target_root["probabilities"][
                target_root["action_ids"].index("check")][combo_index])
            transfer_check = float(transfer_root["probabilities"][
                transfer_root["action_ids"].index("check")][combo_index])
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
                "conditional_action_ev_policy": (
                    "target solver baseline rows only; not candidate-specific action values"
                ),
                "baseline_combo_reach_weight": source_row["reach_weight"],
                "baseline_reach_policy": "target solver",
                "candidate_history_reach_probability": {
                    "target_argmax": 1.0 if node_id == 0 else target_check,
                    "transferred": 1.0 if node_id == 0 else transfer_check,
                },
                "candidate_conditional_action_ev_chips": {
                    "target_argmax": None,
                    "transferred": None,
                },
                "candidate_conditional_action_ev_status": "UNAVAILABLE_BASELINE_ROWS_ONLY",
                "history_reach_note": "own-policy root-check probability for node 3; opponent reach is not folded into this conditional factor",
                "controlled_root_ev_loss_chips": combo_losses.get(hand, 0.0) if changed else 0.0,
                "causal_scope": "controlled per-combo policy intervention against frozen target-solver seat 0",
                "opponent_blocker_contexts": {
                    str(blocker_node): blocker_rows[(blocker_node, hand)]["action_mass"]
                    for blocker_node in (30, 45)
                },
                "compatible_opponent_combo_count": {
                    str(blocker_node): blocker_rows[(blocker_node, hand)]["compatible_count"]
                    for blocker_node in (30, 45)
                },
            })
    unreachable_profile = root_result("target_fit_made_category_argmax-seat1")
    unreachable_nodes = [
        row for row in unreachable_profile["policy_dependent_node_reach"]
        if row["node"] in (30, 45) and row["joint_reach_probability"] == 0.0
    ]
    if len(unreachable_nodes) != 2:
        raise ValueError("expected both target argmax bet branches to be unreachable")
    finite_models = ablation["scope"]["constructed_finite_model_set_proxy"]
    passive_model = "check_call_passive_seat0"
    passive_ev = {
        candidate: float(opponent_robustness["candidate_ev_by_model_chips"][candidate][passive_model])
        for candidate in ("target_category_argmax", "certified_transfer")
    }
    passive_profile = opponent_robustness["opponent_model_policy_documents"][passive_model]
    if (canonical_profile_hash(passive_profile) != passive_profile["strategy_hash"]
            or opponent_robustness["model_provenance"][passive_model]["policy_hash"]
            != passive_profile["strategy_hash"]):
        raise ValueError("passive opponent model provenance differs from its profile")
    native_passive = {}
    for candidate, profile in (("target_category_argmax", argmax),
                               ("certified_transfer", transfer)):
        combined_id = f"{candidate}__vs__{passive_model}"
        native = opponent_robustness["native_certification"]["profiles"].get(combined_id)
        if native is None or native.get("native_verdict") != "certified":
            raise ValueError(f"passive-model native certificate missing: {combined_id}")
        combined = compose_one_seat_policy(passive_profile, profile, 1)
        if (native.get("candidate_policy_hash") != profile["strategy_hash"]
                or native.get("opponent_policy_hash") != passive_profile["strategy_hash"]
                or native.get("combined_policy_hash") != combined["strategy_hash"]):
            raise ValueError(f"passive-model native certificate provenance mismatch: {combined_id}")
        native_ev = float(native["native_root_ev_chips"][1])
        if abs(native_ev - passive_ev[candidate]) > 1e-10:
            raise ValueError(f"passive-model EV does not match native root: {combined_id}")
        native_passive[candidate] = native_ev
    passive_delta = native_passive["certified_transfer"] - native_passive["target_category_argmax"]
    passive_reversal = any(
        set(item["candidates"]) == {"certified_transfer", "target_category_argmax"}
        and passive_model in item["models"]
        for item in opponent_robustness["ranking_reversals"]
    )
    if not passive_reversal or abs(passive_delta - 1.552238805970148) > 1e-10:
        raise ValueError("passive-model full-root reversal is not supported by source evidence")
    require_claimed_actions(examples, 0, "AcAhKcKh", "check", "bet:0.5")
    call_evs = {}
    for hand in ("5c5d4h2c", "9h9d7s7h"):
        example = require_claimed_actions(examples, 3, hand, "fold", "call")
        call_evs[hand] = example["conditional_action_ev_chips"][
            example["legal_actions"].index("call")]
        if not call_evs[hand] < 0.0:
            raise ValueError(f"claimed counterexample needs a negative call EV for {hand}")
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
            "joint_weighted_mass": target_context["joint_weighted_mass"],
            "compatible_private_hand_pairs": target_context["compatible_private_hand_pairs"],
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
            "joint_weighted_mass": target_context["joint_weighted_mass"],
        },
        "examples": examples,
        "verified_patterns": {
            "quads_check_then_bet_transfer": {
                "combo": "AcAhKcKh",
                "card_fact": "two king hole cards plus Kd and Ks on the board make four kings",
                "target_argmax_action": "check",
                "transferred_action": "bet:0.5",
                "controlled_root_ev_loss_chips": combo_losses["AcAhKcKh"],
            },
            "fold_to_call_counterexample": {
                "combos": ["5c5d4h2c", "9h9d7s7h"],
                "target_argmax_action": "fold",
                "transferred_action": "call",
                "conditional_call_ev_chips": call_evs,
                "controlled_root_ev_loss_chips": {
                    hand: combo_losses[hand] for hand in ("5c5d4h2c", "9h9d7s7h")
                },
            },
            "blocker_conditioned_action_mass": {
                hand: {
                    str(node): {
                        "compatible_opponent_combos": blocker_rows[(node, hand)]["compatible_count"],
                        "action_mass": blocker_rows[(node, hand)]["action_mass"],
                    }
                    for node in (30, 45)
                }
                for hand in ("AcAhKcKh", "5c5d4h2c")
            },
            "profitable_fixed_opponent_deviation": {
                "baseline_policy": "target solver",
                "candidate_policy": "target-fit category argmax",
                "frozen_opponent": "target solver seat 0",
                "baseline_target_seat_ev_chips": root_result("target_solver-seat1")["policy_value_chips"][1],
                "candidate_target_seat_ev_chips": root_result("target_fit_made_category_argmax-seat1")["policy_value_chips"][1],
                "ev_delta_chips": root_result("target_fit_made_category_argmax-seat1")["policy_value_chips"][1]
                - root_result("target_solver-seat1")["policy_value_chips"][1],
            },
            "nominal_ev_and_exploitability_tradeoff": {
                "target_solver_ev_chips": complete_certificates["target_solver"]["policy_value_chips"][1],
                "target_solver_nashconv_chips": complete_certificates["target_solver"]["nashconv_chips"],
                "target_argmax_ev_chips": complete_certificates["target_fit_category_argmax"]["policy_value_chips"][1],
                "target_argmax_nashconv_chips": complete_certificates["target_fit_category_argmax"]["nashconv_chips"],
                "scope": "complete profile certificate, distinct from fixed-opponent EV",
            },
            "unreachable_opponent_decisions": {
                "profile": "target-fit category argmax seat 1",
                "nodes": unreachable_nodes,
                "interpretation": "conditional blocker masses are available at these histories, but policy-dependent root reach is zero, so these rows add no current root EV",
            },
            "finite_constructed_opponent_set": {
                "population_inference": finite_models["population_inference"],
                "prior": finite_models["prior"],
                "uniform_mean_root_ev_chips": finite_models["uniform_prior_mean_root_ev_chips"],
                "worst_case_root_ev_chips": finite_models["worst_case_root_ev_chips"],
                "opponent_policy_count": len(finite_models["model_weights"]),
                "passive_opponent_ranking_reversals": opponent_robustness["ranking_reversals"],
                "evidence_scope": "fixed synthetic stress model set; no observed-population inference",
                "passive_model_id": passive_model,
                "passive_model_policy_hash": passive_profile["strategy_hash"],
                "passive_opponent_ev_chips": passive_ev,
                "passive_transfer_minus_category_argmax_ev_chips": passive_delta,
                "passive_model_native_verdicts": {
                    candidate: "certified" for candidate in native_passive
                },
            },
            "node0_full_root_intervention": {
                "model_id": passive_model,
                "model_scope": "fixed synthetic check-call passive opponent policy",
                "baseline_candidate": "target-fit category argmax",
                "intervened_candidate": "certified transfer",
                "baseline_root_ev_chips": native_passive["target_category_argmax"],
                "intervened_root_ev_chips": native_passive["certified_transfer"],
                "root_ev_delta_chips": passive_delta,
                "ranking_reversal_verified": passive_reversal,
                "certificate_source": "eight-model finite opponent robustness native certificates",
            },
            "native_blocker_intervention_certificates": {
                "certificate_count": len(blocker_certificates),
                "all_certified": all(item["verdict"] == "certified" for item in blocker_certificates),
                "maximum_native_oracle_delta_chips": max(
                    float(item["max_abs_agreement_delta_chips"]) for item in blocker_certificates
                ),
                "scope": "full-root policies in the declared finite fixture",
            },
        },
        "unsupported": [
            {"claim": "population-level blocker benefit", "status": "UNSUPPORTED",
             "reason": "the evidence is one frozen target-solver opponent, not an observed population"},
            {"claim": "causal loss split into blocker removal vs showdown strength vs opponent reaction",
             "status": "UNSUPPORTED", "reason": "only controlled policy interventions are identified"},
        ],
        "uncertainty": "exact over the declared finite tree/ranges/policies; no sampling interval or population inference",
        "validity_boundaries": [
            "one board, tree, weighted range and source-target pair",
            "target-fit is in-sample", "showdown uses repository Omaha evaluator",
            ("the target solver reference is a frozen profile with NashConv "
             f"{complete_certificates['target_solver']['nashconv_chips']:.4f} chips "
             f"on a {manifest['pot']}-chip pot: it is not an equilibrium"),
        ],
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
        for field in ("controlled_root_ev_loss_chips", "baseline_combo_reach_weight"):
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
        actual = "sha256:" + hashlib.sha256(_canonical_bytes(path)).hexdigest()
        if actual != item["sha256"]:
            raise ValueError(f"evidence digest mismatch: {path.name}")
    expected = build_bundle(root)
    if bundle != expected:
        raise ValueError("bundle claims do not match verified source inputs")


def render_summary(root: Path, bundle: dict[str, Any]) -> str:
    verify_evidence(root, bundle)
    att = bundle["attribution"]
    return (f"{bundle['bundle_id']}: seat 1 EV {att['root_ev_by_subset_seat1']['none']:.10f} "
            f"to {att['root_ev_by_subset_seat1']['both']:.10f} chips; "
            f"node interaction {att['node_interaction_chips']:.10f} chips. "
            f"Scope: {bundle['uncertainty']}.")


def render_detail(root: Path, bundle: dict[str, Any]) -> str:
    verify_evidence(root, bundle)
    return json.dumps(bundle, indent=2, sort_keys=True, allow_nan=False) + "\n"


if __name__ == "__main__":
    here = Path(__file__).resolve().parent
    output = here / "results" / "fixed-opponent-plo4-v1" / "strategy-explanation-v1.json"
    bundle = build_bundle(here)
    verify_evidence(here, bundle)
    output.write_text(render_detail(here, bundle), encoding="utf-8")
    print(render_summary(here, bundle))
