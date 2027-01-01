"""Bounded four-arm PLO4 river blocker ablation on solver-derived rows.

Candidate policies are deterministic and offline. The blocker-blind arm uses
the existing category candidate builder; the nuts-only arm adds one explicit
top-opponent-hand blocking predicate; the full conditional arm selects by the
per-combo conditional action EV rows. All arms are re-evaluated from the root
against the same frozen target opponent.
"""

from __future__ import annotations

import argparse
import copy
import json
import math
import os
from collections import defaultdict
from pathlib import Path
from typing import Any

import solver_profile_rows as rows_export
from blocker_context_reconstruction import conditional_opponent_actions
from fixed_opponent_profile_eval import (
    build_target_fit_argmax_policy,
    compose_one_seat_policy,
    exhaustive_pair_best_response_values,
    exhaustive_pair_policy_values,
    validate_target_row_profile_context,
)
from opponent_robustness import build_finite_model_set, evaluate_finite_opponent_set
from solver_profiles import SolverProfileError, canonical_profile_hash

_MODEL_COUNT_WORDS = {7: "seven", 8: "eight"}


def _one_hot_candidate(
    target: dict[str, Any],
    rows_profile: dict[str, Any],
    *,
    seat: int,
    nuts_combo_ids: set[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Build either full per-combo or made-category × nuts-blocker policy."""
    candidate = copy.deepcopy(target)
    row_nodes = {int(node["node"]): node for node in rows_profile["nodes"]}
    width = int(target["combo_width"])
    grouped_choices: dict[int, dict[tuple[int, bool], int]] = {}
    for decision in candidate["decisions"]:
        node_id = int(decision["node"])
        if int(decision["player"]) != seat:
            continue
        node = row_nodes[node_id]
        action_count = len(decision["action_ids"])
        matrix = [[0.0] * width for _ in range(action_count)]
        grouped_choices[node_id] = {}
        groups: dict[tuple[int, bool], list[dict[str, Any]]] = defaultdict(list)
        for combo, row in enumerate(node["rows"]):
            if len(row.get("conditional_action_ev", [])) != action_count:
                raise SolverProfileError(f"node {node_id} has incomplete conditional EVs")
            values = [float(value) for value in row["conditional_action_ev"]]
            reach = float(row["reach_weight"])
            if (not all(math.isfinite(value) for value in values) or
                    not math.isfinite(reach) or reach < 0.0):
                raise SolverProfileError(f"node {node_id} has invalid EV/reach rows")
            hand = str(row["hand"])
            blocked_nuts = nuts_combo_ids is not None and any(
                {hand[index:index + 2] for index in range(0, len(hand), 2)} &
                {nuts_hand[index:index + 2]
                    for index in range(0, len(nuts_hand), 2)}
                for nuts_hand in nuts_combo_ids
            )
            groups[(int(row["made_category"]), bool(blocked_nuts))].append(row)
            # The full conditional arm selects each combo directly.
            best = max(range(action_count), key=lambda action: (values[action], -action))
            if nuts_combo_ids is None:
                matrix[best][combo] = 1.0
        if nuts_combo_ids is not None:
            for key, group in groups.items():
                total = sum(float(row["reach_weight"]) for row in group)
                if total <= 0.0:
                    raise SolverProfileError(
                        f"node {node_id} category/blocker group {key} has zero reach"
                    )
                scores = [sum(float(row["reach_weight"]) *
                              float(row["conditional_action_ev"][action])
                              for row in group) / total
                          for action in range(action_count)]
                best = max(range(action_count), key=lambda action: (scores[action], -action))
                grouped_choices[node_id][key] = best
            for combo, row in enumerate(node["rows"]):
                hand = str(row["hand"])
                blocked_nuts = any(
                    {hand[index:index + 2] for index in range(0, len(hand), 2)} &
                    {nuts_hand[index:index + 2]
                        for index in range(0, len(nuts_hand), 2)}
                    for nuts_hand in nuts_combo_ids
                )
                action = grouped_choices[node_id][
                    (int(row["made_category"]), bool(blocked_nuts))
                ]
                matrix[action][combo] = 1.0
        if nuts_combo_ids is None:
            # Each selected combo receives a deterministic action from its row EVs.
            for combo, row in enumerate(node["rows"]):
                values = [float(value) for value in row["conditional_action_ev"]]
                best = max(range(action_count), key=lambda action: (values[action], -action))
                matrix[best][combo] = 1.0
        decision["probabilities"] = matrix
    candidate["averaging"] = "declared"
    candidate["strategy_hash"] = canonical_profile_hash(candidate)
    metadata = {"feature": "made_category_and_top_opponent_combo_blocker"
                if nuts_combo_ids is not None else "per_combo_conditional_action_ev",
                "nuts_combo_ids": sorted(nuts_combo_ids or [])}
    return candidate, metadata


def build_four_arms(
    target: dict[str, Any],
    target_rows: dict[str, Any],
    manifest: dict[str, Any],
    ranges_text: tuple[str, str],
    *,
    profile_id: str,
    seat: int = 1,
) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    """Create complete solver, blocker-blind, nuts-only and conditional arms."""
    validate_target_row_profile_context(
        target, target_rows, manifest, expected_profile_id=profile_id
    )
    blocker_blind = build_target_fit_argmax_policy(target, target_rows)
    opponent_seat = 1 - seat
    opponent_range = rows_export.parse_weighted_range(
        ranges_text[opponent_seat], f"range{opponent_seat}"
    )
    board_cards = rows_export._board_cards_from_text(manifest["board"])
    board_mask = rows_export._board_mask(board_cards)
    opponent = [hand for hand in opponent_range if not (hand["mask"] & board_mask)]
    ranks = {hand["label"]: rows_export.omaha_best_value(hand["cards"], board_cards)
             for hand in opponent}
    best_rank = max(ranks.values())
    nuts = {hand for hand, rank in ranks.items() if rank == best_rank}
    nuts_only, nuts_meta = _one_hot_candidate(
        target, target_rows, seat=seat, nuts_combo_ids=nuts
    )
    full_conditional, conditional_meta = _one_hot_candidate(
        target, target_rows, seat=seat
    )
    arms = {
        "frozen_solver_reference": target,
        "blocker_blind_category_heuristic": blocker_blind,
        "nuts_blocker_only_heuristic": nuts_only,
        "full_conditional_combo_heuristic": full_conditional,
    }
    metadata = {
        "policy_scope": "single frozen target solver opponent; no population model",
        "blocker_blind": {
            "features": ["made_category"],
            "excluded": ["hero-conditioned opponent range", "blocker identity"],
            "population_aware": False,
            "limitation": "target-fitted aggregate category EV rule, not a population model",
        },
        "nuts_only": nuts_meta | {
            "features": ["made_category", "blocks_top_ranked_opponent_combo"],
            "excluded": ["non-top-rank blockers", "fold removal", "unblocker effects"],
            "top_rank_combo_ids": sorted(nuts),
        },
        "full_conditional": conditional_meta | {
            "features": ["per-combo conditional action EV"],
            "hidden_opponent_combo_observed": False,
            "limitation": "conditional EVs use the declared frozen opponent continuation policy",
        },
        "same_context": True,
        "same_legal_actions": True,
        "same_weighted_ranges": True,
        "seat": seat,
        "tree_hash": manifest["tree_hash"],
        "target_policy_hash": target["strategy_hash"],
        "target_rows_profile_id": profile_id,
    }
    return arms, metadata


def evaluate_four_arms(
    target: dict[str, Any],
    target_rows: dict[str, Any],
    manifest: dict[str, Any],
    ranges_text: tuple[str, str],
    *,
    profile_id: str,
    seat: int = 1,
    registry: dict[str, Any] | None = None,
) -> dict[str, Any]:
    arms, metadata = build_four_arms(
        target, target_rows, manifest, ranges_text, profile_id=profile_id, seat=seat
    )
    hero_range = rows_export.parse_weighted_range(ranges_text[seat], f"range{seat}")
    conditioned_contexts = []
    opponent_node_ids = sorted(
        int(node["id"]) for node in manifest["nodes"]
        if not node.get("terminal") and int(node["player"]) == 1 - seat
    )
    for node_id in opponent_node_ids:
        for hero_combo_index, hero_hand in enumerate(hero_range):
            context = conditional_opponent_actions(
                manifest, target, ranges_text, seat, node_id, hero_combo_index
            )
            conditioned_contexts.append({
                "node": node_id,
                "hero_seat": seat,
                "hero_combo_index": hero_combo_index,
                "hero_hand": hero_hand["label"],
                "status": context["status"],
                "action_ids": context["action_ids"],
                "conditional_opponent_action_probabilities": context["probabilities"],
                "compatible_opponent_mass": context["compatible_mass"],
                "compatible_opponent_combos": context["compatible_opponent_combos"],
                "action_conditioned_continuation": context[
                    "action_conditioned_continuation"
                ],
                "actor_combo_continuation_ev": context[
                    "actor_combo_continuation_ev"
                ],
            })
    baseline_values = exhaustive_pair_policy_values(manifest, target, ranges_text)
    results: dict[str, Any] = {}
    reference = arms["frozen_solver_reference"]
    for arm_id, candidate in arms.items():
        composed = compose_one_seat_policy(reference, candidate, seat)
        values = exhaustive_pair_policy_values(manifest, composed, ranges_text)
        best_response = exhaustive_pair_best_response_values(manifest, composed, ranges_text)
        gaps = [best_response[player] - values[player] for player in (0, 1)]
        results[arm_id] = {
            "policy_hash": composed["strategy_hash"],
            "candidate_hash": candidate["strategy_hash"],
            "root_values_chips": values,
            "target_seat_ev_chips": values[seat],
            "best_response_values_chips": best_response,
            "best_response_gaps_chips": gaps,
            "nashconv_chips": sum(gaps),
            "exploitability_chips": sum(gaps) / 2.0,
            "delta_vs_frozen_target_chips": values[seat] - baseline_values[seat],
            "status": (
                "UNSUPPORTED_NO_POPULATION_MODEL"
                if arm_id == "blocker_blind_category_heuristic"
                else "SUPPORTED_FROZEN_MODEL_ONLY"
            ),
            "computed_diagnostic_proxy": (
                "SUPPORTED_BLOCKER_BLIND_CATEGORY_PROXY"
                if arm_id == "blocker_blind_category_heuristic" else None
            ),
        }
    candidate_profiles = {
        "target_solver": arms["frozen_solver_reference"],
        **{arm_id: arms[arm_id] for arm_id in arms
           if arm_id != "frozen_solver_reference"},
    }
    finite_models, aggregate_check = build_finite_model_set(
        target,
        json.loads((Path(__file__).resolve().parents[2] /
                    "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                    "plo4-solver-two-raise-1-fitted-profile.json").read_text()),
        json.loads((Path(__file__).resolve().parents[2] /
                    "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                    "target-fit-made-category-argmax-profile.json").read_text()),
        json.loads((Path(__file__).resolve().parents[2] /
                    "research/strategy_generalization/results/fixed-opponent-plo4-v1/"
                    "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text()),
        ranges_text, seat=1 - seat, registry=registry, aggregate_revision="v2",
    )
    finite_set_evaluation = evaluate_finite_opponent_set(
        manifest, target, candidate_profiles, finite_models, ranges_text, hero_seat=seat,
        nominal_model=f"target_solver_seat{1 - seat}",
    )
    model_weights = {model_id: 1.0 / len(finite_models) for model_id in finite_models}
    finite_set_summary = {
        "status": "CONSTRUCTED_FINITE_MODEL_SET_PROXY",
        "population_inference": False,
        "prior": (f"uniform over the {_MODEL_COUNT_WORDS.get(len(finite_models), len(finite_models))} "
                  "explicitly declared persisted/stress policies"),
        "model_weights": model_weights,
        "model_policy_hashes": {
            model_id: profile["strategy_hash"] for model_id, profile in finite_models.items()
        },
        "opponent_seat": 1 - seat,
        "model_provenance": finite_set_evaluation["model_provenance"],
        "root_target_seat_ev_by_model_chips": finite_set_evaluation[
            "candidate_ev_by_model_chips"
        ],
        "uniform_prior_mean_root_ev_chips": {
            candidate: sum(model_weights[model] * value for model, value in values.items())
            for candidate, values in finite_set_evaluation[
                "candidate_ev_by_model_chips"
            ].items()
        },
        "worst_case_root_ev_chips": finite_set_evaluation["worst_case_ev_chips"],
        "worst_case_model": finite_set_evaluation["worst_case_model"],
        "aggregate_preserving_model_check": aggregate_check,
        "limitations": finite_set_evaluation["limitations"],
    }
    if aggregate_check.get("registry_ref") is not None:
        finite_set_summary["model_provenance"][
            "same_aggregate_different_combo_seat0"
        ]["registry_ref"] = aggregate_check["registry_ref"]
    blocker_policy = arms["blocker_blind_category_heuristic"]
    for arm_id, candidate in arms.items():
        differences = []
        for ref_node, arm_node in zip(blocker_policy["decisions"], candidate["decisions"], strict=True):
            if int(ref_node["player"]) != seat:
                continue
            for combo in range(int(blocker_policy["combo_width"])):
                ref_action = max(range(len(ref_node["action_ids"])), key=lambda action: float(
                    ref_node["probabilities"][action][combo]))
                arm_action = max(range(len(arm_node["action_ids"])), key=lambda action: float(
                    arm_node["probabilities"][action][combo]))
                if ref_action != arm_action:
                    differences.append((int(ref_node["node"]), combo))
        finite_set_summary.setdefault("feature_decision_audit", {})[arm_id] = {
            "policy_hash": results[arm_id]["policy_hash"],
            "candidate_profile_hash": candidate["strategy_hash"],
            "differs_from_blocker_blind_category_cells": len(differences),
            "differing_node_combo_cells": differences,
            "feature_set": (metadata["blocker_blind"]["features"] if arm_id ==
                            "blocker_blind_category_heuristic" else
                            metadata["nuts_only"]["features"] if arm_id ==
                            "nuts_blocker_only_heuristic" else
                            metadata["full_conditional"]["features"] if arm_id ==
                            "full_conditional_combo_heuristic" else ["frozen solver policy"]),
        }
    blocker_blind_value = results["blocker_blind_category_heuristic"]["target_seat_ev_chips"]
    for result in results.values():
        result["relative_ev_delta_vs_blocker_blind_chips"] = (
            result["target_seat_ev_chips"] - blocker_blind_value
        )
    groups: dict[str, list[str]] = defaultdict(list)
    for arm_id, result in results.items():
        groups[result["policy_hash"]].append(arm_id)
    artifact_path = (Path(__file__).resolve().parents[2] /
                     "research/strategy_generalization/results/"
                     "blocker-context-reconstruction-plo4-v1.json")
    adapter_report = json.loads(artifact_path.read_text())
    if (adapter_report.get("tree_hash") != manifest.get("tree_hash") or
            adapter_report.get("strategy_hash") != target.get("strategy_hash")):
        raise SolverProfileError("blocker adapter artifact provenance differs from target")
    reference_gap = results["frozen_solver_reference"]["nashconv_chips"]
    return {"schema": "pe-plo4-solver-blocker-ablation/v1",
            "reference_policy_status": (
                f"frozen_solver_reference has NashConv {reference_gap:.4f} chips: it is not "
                "an equilibrium, and a certificate's guarantee=nash field describes the "
                "best-response measurement, not this profile"),
            "metadata": metadata, "arms": results,
            "hero_conditioned_blocker_contexts": conditioned_contexts,
            "independent_blocker_adapter_audit": {
                "artifact": artifact_path.name,
                "decision_count": adapter_report["decision_count"],
                "combo_reach_row_count": adapter_report["combo_reach_row_count"],
                "reach_audit_max_abs_delta": adapter_report["reach_audit_max_abs_delta"],
                "pairwise_ev_audit_row_count": len(adapter_report["pairwise_ev_audit"]),
                "pairwise_ev_audit_max_abs_delta":
                    adapter_report["pairwise_ev_audit_max_abs_delta"],
                "independent_profile_root_value_chips":
                    adapter_report["independent_profile_root_value_chips"],
            },
            "policy_equivalence_groups": [sorted(group) for group in groups.values()
                                           if len(group) > 1],
            "scope": {
                "actual_population_models": False,
                "population_aware_arm_status": "UNSUPPORTED_NO_POPULATION_MODEL",
                "candidate_proxy": (
                    "blocker-blind category rule scored under a uniform prior over a "
                    "constructed finite opponent model set; no population inference"
                ),
                "constructed_finite_model_set_proxy": finite_set_summary,
                "full_tree_equilibrium_claim": False,
                "numerical_scope": "exact fixed-policy PLO4 river evaluation",
            }}


def load_declared_fixture(root: Any) -> tuple[dict[str, Any], dict[str, Any],
                                               dict[str, Any], tuple[str, str]]:
    """Load persisted target profile, manifest and rows without generated state."""
    from pathlib import Path

    root = Path(root)
    result_dir = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1"
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    rows_report = json.loads((root / "research/strategy_generalization/results/"
                              "solver-profile-rows-plo4-v3.json").read_text())
    rows = next(profile for profile in rows_report["profiles"]
                if profile["profile_id"] == "plo4-solver-two-raise-1")
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    return target, rows, manifest, ranges


def write_immutable(path: Path, payload: bytes) -> None:
    """Publish a report atomically and allow only byte-identical reruns."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        if path.read_bytes() != payload:
            raise FileExistsError(f"refusing to replace report {path.name}")
        return
    staged = path.with_name(f".{path.name}.{os.getpid()}.stage")
    try:
        with staged.open("xb") as stream:
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.link(staged, path)
    finally:
        staged.unlink(missing_ok=True)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parents[2]
    target, rows, manifest, ranges = load_declared_fixture(root)
    registry = json.loads((root / "research/strategy_generalization/results/"
                           "opponent-model-registry-v1.json").read_text())
    report = evaluate_four_arms(
        target, rows, manifest, ranges, profile_id="plo4-solver-two-raise-1", seat=1,
        registry=registry,
    )
    payload = (json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n").encode()
    write_immutable(args.output, payload)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
