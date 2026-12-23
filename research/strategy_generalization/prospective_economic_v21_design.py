"""Outcome-blind v2.1 factorial design manifest and preflight contract.

This module freezes the 12-stratum sampling layout while deliberately
separating semantic action labels from context-specific native action IDs.
It does not produce native trees, candidate policies, or economic outcomes.
"""

from __future__ import annotations

import hashlib
import json
from typing import Any

SCHEMA = "pe-555-prospective-economic-factorial-design/v2.1"
PARENT_PROTOCOL_SHA256 = "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5"
PARENT_FIXTURE_SHA256 = "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"
SPLITS = ("development", "validation", "final_test")
STRATA = (
    "quads_high_call_removal", "quads_low_call_removal",
    "nut_full_house", "non_nut_full_house", "nut_flush", "non_nut_flush",
    "nut_straight", "non_nut_straight", "straight_flush",
    "strong_non_nut", "medium_showdown", "bluff_and_bluff_catcher",
)
ARMS = (
    "solver_reference", "constant_legal_action", "strength_only",
    "category_argmax", "full_transfer", "a_only", "blocker_blind",
    "nuts_blocker_only", "conditional_blocker_aware", "compact_scorecard",
    "selective", "frozen_minimax",
)
SELECTIVE_ARMS = (
    "a_only", "strength_only", "blocker_blind", "nuts_blocker_only",
    "conditional_blocker_aware", "compact_scorecard", "selective",
)
BET_SIZES = (0.25, 0.33, 0.5, 0.75, 1.0)
ACTION_LABELS = ("check", "bet_25", "bet_33", "bet_50", "bet_75", "bet_100")
HEURISTIC_COEFFICIENTS = (
    (1, 0), (0, 1), (1, 1), (2, 1), (1, 2), (1, -1), (-1, 1), (2, -1),
)
SCORECARD_COEFFICIENTS = (
    (1, 0, 0), (0, 1, 0), (0, 0, 1), (1, 1, 0),
    (1, 0, 1), (0, 1, 1), (1, 1, 1), (2, 1, -1),
)
THRESHOLDS = tuple(index / 8 for index in range(8))


class DesignError(ValueError):
    """Raised when a design manifest fails its frozen contract."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise DesignError(message)


def canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _grid(coefficients: tuple[tuple[int, ...], ...]) -> list[dict[str, Any]]:
    return [
        {"candidate_id": f"grid-c{coefficient_index:02d}-t{threshold_index:02d}",
         "coefficients": list(vector), "threshold_numerator": threshold_index,
         "threshold_denominator": 8}
        for coefficient_index, vector in enumerate(coefficients)
        for threshold_index in range(8)
    ]


def build_abstract_design() -> dict[str, Any]:
    """Build deterministic IDs and split/family manifest, without card outcomes."""
    contexts: list[dict[str, Any]] = []
    for split_index, split in enumerate(SPLITS):
        for stratum_index, stratum in enumerate(STRATA):
            for family_index in range(2):
                context_id = f"{split}-{stratum}-family-{family_index + 1}"
                board_family_id = f"{split}-{stratum}-board-{family_index + 1}"
                for variant_index, variant in enumerate(("high_blocker", "low_blocker")):
                    contexts.append({
                        "context_id": f"{context_id}-{variant}",
                        "split": split,
                        "stratum": stratum,
                        "board_family_id": board_family_id,
                        "matched_pair_id": context_id,
                        "blocker_variant": variant,
                        "seed": (720000 + split_index * 10000 + stratum_index * 100 +
                                 family_index * 10 + variant_index),
                        "design_slot": "positive_context_slot",
                        "positive_mass_status": "PENDING_STRATUM_SELECTOR_AND_RANGE_VALIDATION",
                        "arm_eligibility": {
                            arm: (arm != "a_only" or stratum.startswith("quads_"))
                            for arm in ARMS
                        },
                        "native_action_mapping_status": "PENDING_NATIVE_TREE",
                    })
        for control_index in range(2):
            contexts.append({
                "context_id": f"{split}-negative-control-{control_index + 1}",
                "split": split,
                "stratum": "negative_abstention_control",
                "board_family_id": f"{split}-negative-board-{control_index + 1}",
                "seed": 729000 + split_index * 100 + control_index,
                "design_slot": "negative_abstention_control_slot",
                "positive_mass_status": "PENDING_MATERIALIZATION_AND_ZERO_MASS_VALIDATION",
                "arm_eligibility": {arm: False for arm in ARMS},
                "required_policy_change": {arm: False for arm in SELECTIVE_ARMS},
                "native_action_mapping_status": "PENDING_NATIVE_TREE",
            })
    return {
        "schema": SCHEMA,
        "protocol_id": "plo4-semantic-hybrid-factorial-v2.1",
        "execution_status": "NOT EXECUTABLE: ABSTRACT DESIGN ONLY",
        "parent_lineage": {
            "v2_protocol_sha256": PARENT_PROTOCOL_SHA256,
            "v2_fixture_sha256": PARENT_FIXTURE_SHA256,
            "v2_bytes_preserved": True,
            "supersedes_v2": False,
        },
        "new_outcome_blind_assumptions": {
            "strata": list(STRATA),
            "positive_context_definition": (
                "per-arm named-stratum selector has positive-weight hero mass and "
                "at least one legal positive-weight compatible opponent holding"
            ),
            "a_only_scope": "eligible only in the two quads strata; abstains elsewhere",
            "negative_control_scope": list(SELECTIVE_ARMS),
            "family_layout": "two independent board families per stratum per split",
            "matched_counterfactual": "each family has one high-blocker and one low-blocker context; match board and all non-blocker context fields",
            "evaluation_scope": "unopened river root only",
            "sample_size_rationale": (
                "two matched board families per stratum are a bounded descriptive pilot, "
                "not population-level power"
            ),
            "feature_budget": "matched heuristic arms use at most two features and 64 deterministic configurations",
            "scorecard_budget": "sparse integer linear rule with at most three features",
            "selective_selection": "development mean EV, then maximum regret, then lower complexity, then lexical arm ID",
            "minimax_freeze": "generate only after the development EV matrix and independent certificate; freeze before validation",
        },
        "feature_transforms": {
            "normalization": "all thresholded feature values are finite and in [0,1]",
            "category_strength": "ordered exact Omaha made-hand category index normalized to [0,1]",
            "within_category_rank": "exact rank over unblocked legal opponent holdings normalized within category; never condition ranking on hero blockers",
            "unconditioned_response": "pre-removal range-weighted fold/call/raise frequency vector",
            "removed_class_mass": "removed class mass divided by pre-removal joint mass",
            "absolute_nuts": "Boolean from the independent exhaustive legal Omaha oracle, encoded as 0 or 1",
            "response_classification": "frozen opponent policy action per combo; stronger/weaker/tie from independent legal showdown oracle",
        },
        "transfer_selector_grid": {
            "rule": "transfer donor iff w1*x1 + w2*x2 >= tau; otherwise retain fallback",
            "coefficients": [list(vector) for vector in HEURISTIC_COEFFICIENTS],
            "thresholds": [{"numerator": index, "denominator": 8} for index in range(8)],
            "configurations": _grid(HEURISTIC_COEFFICIENTS),
            "tie_break_for_identical_grid_outputs": "lexical candidate ID",
        },
        "scorecard_grid": {
            "rule": "transfer donor iff a*x1 + b*x2 + c*x3 >= tau; otherwise retain fallback",
            "coefficients": [list(vector) for vector in SCORECARD_COEFFICIENTS],
            "thresholds": [{"numerator": index, "denominator": 8} for index in range(8)],
            "configurations": _grid(SCORECARD_COEFFICIENTS),
            "tie_break_for_identical_grid_outputs": "lexical candidate ID",
        },
        "arm_specifications": {
            "solver_reference": "context-specific frozen native solver average profile",
            "constant_legal_action": "one root policy for each exact legal semantic action: check and each listed bet size; other rows retain target profile",
            "strength_only": "apply transfer_selector_grid to category_strength and within_category_rank",
            "category_argmax": "development-only target-solver action frequencies by exact made category; empty category falls back; ties use lexical native action ID",
            "full_transfer": "copy complete mapped donor action distributions for the hero at all mapped decision/combo rows; mapping failure falls back and counts abstention",
            "a_only": "apply the v2 quads-or-better selector; copy complete mapped donor distribution; mapping failure falls back and counts abstention",
            "blocker_blind": "apply transfer_selector_grid to category_strength and unconditioned_response only; removal, reach and conditional response features are forbidden",
            "nuts_blocker_only": "apply transfer_selector_grid to absolute_nuts and removed_value_call_mass",
            "conditional_blocker_aware": "apply transfer_selector_grid to removed_weaker_call_mass and removed_stronger_call_mass",
            "compact_scorecard": "apply scorecard_grid to category_strength, removed_weaker_call_mass and removed_stronger_call_mass",
            "selective": "select among complete development-generated candidates by mean independent-context EV, then maximum regret, then lower complexity, then lexical candidate ID",
            "frozen_minimax": "derive only after the exact development EV matrix; require independent certificate and freeze the resulting mixture hash before validation",
        },
        "minimax_procedure": {
            "matrix_rows": "candidate policy",
            "matrix_columns": "distinct frozen opponent behavior",
            "context_aggregation": "equal weight per independent context; matched blocker variants are paired descriptively and are not extra independent families",
            "opponent_behavior_prior": "uniform over distinct behavioral policy families",
            "objective": "minimize worst-case regret over declared opponent behaviors with simplex weights and scalar r",
            "independent_certificate": "verify primal and dual witnesses against exact matrix and candidate hashes",
            "certificate_tolerance_chips": 1e-10,
            "optimal_mixture_tie_break": "maximize uniform-prior EV, then lexicographically maximize weights by candidate ID",
        },
        "complexity_and_duplicates": {
            "blocker_blind_vs_aware": "same two-feature architecture and 64-configuration budget",
            "other_arms": "disclose actual feature/parameter complexity; do not claim matched complexity",
            "duplicate_configurations": "canonicalize behavioral duplicates but count them inside the fixed 64-config budget; do not replenish",
        },
        "coverage_gate": {
            "before_candidate_ev": "per stratum, sizing, action and arm; both positive-weight eligible hero mass and positive-weight compatible opponent mass are required",
            "negative_controls": "all selective-arm selectors must be false for every combo; realized policy delta and reach must be zero",
            "realized_intervention": "measured separately from structural eligibility using frozen policy-dependent reach and changed action distribution",
        },
        "arms": list(ARMS),
        "semantic_action_labels": list(ACTION_LABELS),
        "bet_sizes_pot_fraction": list(BET_SIZES),
        "action_mapping_contract": {
            "identity_rule": "exact semantic action ID only; no nearest-size substitution",
            "missing_action": "UNSUPPORTED unless a separately identified tree is generated",
            "native_tree_sha256_required_for_supported_action": True,
            "current_status": "PENDING_NATIVE_TREE_AND_ACTION_ID_RESOLUTION",
        },
        "range_generation": {
            "status": "PENDING_STRATIFIED_BOARD_AND_RANGE_MATERIALIZATION",
            "seed_rule": "context seed is deterministic from split, stratum and board-family index",
            "weighted_joint_mass": "sum hero_weight * opponent_weight over legal disjoint pairs",
        },
        "candidate_outcomes_read": False,
        "contexts": contexts,
    }


def validate_abstract_design(document: dict[str, Any]) -> None:
    _require(document.get("schema") == SCHEMA, "unsupported v2.1 design schema")
    lineage = document.get("parent_lineage", {})
    _require(lineage.get("v2_protocol_sha256") == PARENT_PROTOCOL_SHA256 and
             lineage.get("v2_fixture_sha256") == PARENT_FIXTURE_SHA256 and
             lineage.get("v2_bytes_preserved") is True,
             "v2 parent lineage or immutability binding differs")
    _require(document.get("arms") == list(ARMS), "v2.1 arm order or membership differs")
    arm_specs = document.get("arm_specifications")
    _require(isinstance(arm_specs, dict) and set(arm_specs) == set(ARMS) and
             all(isinstance(value, str) and value.strip() for value in arm_specs.values()),
             "every candidate arm requires an operational specification")
    transfer_grid = document.get("transfer_selector_grid", {})
    scorecard_grid = document.get("scorecard_grid", {})
    _require(len(transfer_grid.get("configurations", [])) == 64 and
             len(scorecard_grid.get("configurations", [])) == 64,
             "both frozen tuning grids must contain exactly 64 configurations")
    _require(document.get("semantic_action_labels") == list(ACTION_LABELS) and
             document.get("bet_sizes_pot_fraction") == list(BET_SIZES),
             "semantic action set differs from frozen v2.1 sizes")
    contexts = document.get("contexts")
    _require(isinstance(contexts, list) and len(contexts) == 150,
             "v2.1 abstract design must contain 144 positive contexts and six controls")
    ids = [row.get("context_id") for row in contexts]
    _require(len(ids) == len(set(ids)) and all(isinstance(value, str) for value in ids),
             "context IDs must be unique strings")
    for split in SPLITS:
        rows = [row for row in contexts if row.get("split") == split]
        _require(len(rows) == 50, f"{split} must contain 48 positive contexts and 2 controls")
        positives = [row for row in rows if row.get("design_slot") == "positive_context_slot"]
        negatives = [row for row in rows
                     if row.get("design_slot") == "negative_abstention_control_slot"]
        _require(len(positives) == 48 and len(negatives) == 2,
                 f"{split} context balance differs from frozen design")
        for stratum in STRATA:
            stratum_rows = [row for row in positives if row.get("stratum") == stratum]
            families = {row.get("board_family_id") for row in stratum_rows}
            pairs: dict[str, list[dict[str, Any]]] = {}
            for row in stratum_rows:
                pairs.setdefault(row.get("matched_pair_id"), []).append(row)
            _require(len(stratum_rows) == 4 and len(families) == 2 and len(pairs) == 2 and
                     all({item.get("blocker_variant") for item in pair} ==
                         {"high_blocker", "low_blocker"} for pair in pairs.values()),
                     f"{split}/{stratum} must have two matched high/low board families")
        for row in negatives:
            changes = row.get("required_policy_change")
            _require(isinstance(changes, dict) and
                     all(changes.get(arm) is False for arm in SELECTIVE_ARMS),
                     "negative controls must require abstention by selective arms")
    for row in contexts:
        mapping_status = row.get("native_action_mapping_status")
        _require(mapping_status in {"PENDING_NATIVE_TREE", "SUPPORTED", "UNSUPPORTED"},
                 "invalid native action mapping status")
        mapping = row.get("native_action_mapping")
        if mapping_status == "SUPPORTED":
            expected_actions = {
                "check": "check", "bet_25": "bet:0.25", "bet_33": "bet:0.33",
                "bet_50": "bet:0.5", "bet_75": "bet:0.75", "bet_100": "bet:1.0",
            }
            _require(isinstance(mapping, dict) and
                     all(label in mapping and isinstance(mapping[label], dict) and
                         mapping[label].get("semantic_action") == expected_actions[label] and
                         isinstance(mapping[label].get("action_id"), str) and
                         len(mapping[label]["action_id"]) > 0 and
                         isinstance(mapping[label].get("tree_sha256"), str) and
                         len(mapping[label]["tree_sha256"]) == 64
                         for label in ACTION_LABELS),
                     "supported mappings require exact action IDs and tree hashes")
        elif mapping_status == "UNSUPPORTED":
            reason = row.get("native_action_mapping_reason")
            _require(isinstance(reason, str) and reason,
                     "unsupported mappings require a reason")


def serialize_design(document: dict[str, Any]) -> str:
    validate_abstract_design(document)
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
