"""Outcome-blind v2.1 factorial design manifest and preflight contract.

This module freezes the 12-stratum sampling layout while deliberately
separating semantic action labels from context-specific native action IDs.
It does not produce native trees, candidate policies, or economic outcomes.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

SCHEMA = "pe-555-prospective-economic-factorial-design/v2.1"
PARENT_PROTOCOL_SHA256 = "ccfb7f392ed533233a932cceacd266c08999a61ffce2ef280300889ee704dce5"
PARENT_FIXTURE_SHA256 = "aca81cfeedf993c84d5579a0e22b055d74c63264cc82d2a3c7cb45d14313097f"
V2_R1_GENERATION_PLAN_SHA256 = "8f856ac7cb9650c0be8c0a7d212cb6bac856db74fb48d681f3ca9ea63f849db7"
V2_R1_RUN_MANIFEST_SHA256 = "f5f90e6f25199c52012e74a477a5f3e81434a57d904798b6db9d37757a9a721f"
V2_R1_RUNNER_SHA256 = "9fb397456eaa3dae905750be5300149613203f82124a5df4c15223f406643026"
V2_NATIVE_LANE_SHA256 = "d02c3cb44fe94d6906456d9559bbd2b020403df1ac46428837bbed77f5da6ba8"
V2_DONOR_POLICY_SHA256 = "c91600ea453419b36c5089f9cf2c59549f0d9f2f0f5957c32ba751c284f02bec"
V2_DONOR_ARTIFACT_SHA256 = "ab971f6ec114edb067f4dfe7f69e537cb7edd2a3f3888bf32a0c2e438b6a709e"
V2_FALLBACK_POLICY_SHA256 = "ae6153cc7f441e120a19ac333531ece380b8f6790f4355db61ecbecf65919f7a"
V2_CANDIDATE_PROCEDURE_SHA256 = "10ecbf1ee55af2f88e312863b8fba0c7a555f527ae60c9f4f349634050fd77a6"
V2_SEMANTIC_MAPPER_SHA256 = "425f14575e0f0eaec1a0ad232fdee7917a46c69df48cd23f1426b388375c3d50"
V2_OPPONENT_SOURCE_SHA256 = "3477f4559b18ab10f82f618f1b21061a28d2765683d8febbc81170436d40f386"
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


def _is_sha256(value: Any) -> bool:
    if not isinstance(value, str) or len(value) != 64:
        return False
    try:
        int(value, 16)
    except ValueError:
        return False
    return True


def canonical_sha256(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def _grid(coefficients: tuple[tuple[int, ...], ...]) -> list[dict[str, Any]]:
    return [
        {"config_id": f"c{coefficient_index:02d}-t{threshold_index:02d}",
         "coefficients": list(vector), "threshold_numerator": threshold_index,
         "threshold_denominator": 8}
        for coefficient_index, vector in enumerate(coefficients)
        for threshold_index in range(8)
    ]


def selector_uses_donor(eligible: bool, features: list[float], coefficients: list[int],
                       threshold_numerator: int) -> bool:
    """Apply eligibility before the frozen grid score and threshold."""
    if not eligible:
        return False
    if len(features) != len(coefficients) or any(not 0.0 <= value <= 1.0 for value in features):
        raise DesignError("selector features must match coefficient width and lie in [0,1]")
    if not 0 <= threshold_numerator <= 7:
        raise DesignError("selector threshold numerator must be in [0,7]")
    return sum(weight * feature for weight, feature in zip(coefficients, features)) >= (
        threshold_numerator / 8
    )


def _arm(mechanism: str, inputs: list[str], fallback: str,
         training: str = "none", selection: str = "none") -> dict[str, Any]:
    return {"scope": "hero_root_decision_only", "mechanism": mechanism,
            "inputs": inputs, "fallback": fallback, "training_data": training,
            "selection": selection}


def _canonical_arm_specifications() -> dict[str, dict[str, Any]]:
    return {
        "solver_reference": _arm("retain frozen context-specific native solver average profile", [], "none"),
        "constant_legal_action": _arm("one pure root action policy per exact supported semantic action", ["native_action_support"], "not_applicable"),
        "strength_only": _arm("transfer iff eligible mask is true and grid score meets threshold", ["category_strength", "within_category_rank"], "frozen_fallback", "development_only_grid_selection"),
        "category_argmax": _arm("choose modal target-solver action by exact made category", ["target_solver_root_action_frequency", "exact_made_category"], "frozen_fallback", "development_only", "highest_frequency_then_lexical_native_action_id"),
        "full_transfer": _arm("copy complete mapped donor action distribution per combo at hero root", ["donor_root_distribution", "certified_semantic_mapping"], "frozen_fallback_and_count_abstention"),
        "a_only": _arm("copy complete mapped donor distribution iff v2 quads-or-better selector matches", ["exact_omaha_category", "donor_root_distribution", "certified_semantic_mapping"], "frozen_fallback_and_count_abstention"),
        "blocker_blind": _arm("transfer iff eligible mask is true and grid score meets threshold", ["category_strength", "unconditioned_call_frequency"], "frozen_fallback", "development_only_grid_selection"),
        "nuts_blocker_only": _arm("transfer iff eligible mask is true and grid score meets threshold", ["absolute_nuts", "weaker_call_removed_mass"], "frozen_fallback", "development_only_grid_selection"),
        "conditional_blocker_aware": _arm("transfer iff eligible mask is true and grid score meets threshold", ["weaker_call_removed_mass", "stronger_call_removed_mass"], "frozen_fallback", "development_only_grid_selection"),
        "compact_scorecard": _arm("transfer iff eligible mask is true and sparse integer score reaches threshold", ["category_strength", "weaker_call_removed_mass", "stronger_call_removed_mass"], "frozen_fallback", "development_only_scorecard_grid_selection"),
        "selective": _arm("select candidate by frozen deterministic development ranking", ["independent_context_ev", "maximum_regret", "complexity", "candidate_id"], "lexical_final_tie_break", "development_only", "mean_ev_then_max_regret_then_lower_complexity_then_lexical_id"),
        "frozen_minimax": _arm("solve certified simplex minimax regret after development matrix", ["development_ev_matrix", "distinct_opponent_behaviors"], "not_applicable", "development_only_after_ev_matrix", "independent_primal_dual_certificate_then_frozen_mixture_hash"),
    }


def _candidate_id(arm_namespace: str, grid_namespace: str, config: str) -> str:
    return f"arm={arm_namespace};grid={grid_namespace};config={config}"


def candidate_identity_index() -> dict[str, list[str]]:
    """Return every frozen candidate policy ID grouped by arm namespace."""
    grid_arms = {
        "strength_only": "transfer64",
        "blocker_blind": "transfer64",
        "nuts_blocker_only": "transfer64",
        "conditional_blocker_aware": "transfer64",
        "compact_scorecard": "scorecard64",
    }
    result: dict[str, list[str]] = {}
    for arm, grid in grid_arms.items():
        result[arm] = [
            _candidate_id(arm, grid, row["config_id"])
            for row in _grid(SCORECARD_COEFFICIENTS if arm == "compact_scorecard"
                             else HEURISTIC_COEFFICIENTS)
        ]
    fixed_configs = {
        "solver_reference": ("fixed", ("root-average-profile",)),
        "constant_legal_action": ("semantic-action", ACTION_LABELS),
        "category_argmax": ("fixed", ("category-modal-action",)),
        "full_transfer": ("fixed", ("complete-mapped-donor",)),
        "a_only": ("fixed", ("v2-quads-or-better",)),
        "selective": ("selection", ("development-ranking",)),
        "frozen_minimax": ("minimax", ("pending-development-matrix",)),
    }
    for arm, (grid, configs) in fixed_configs.items():
        result[arm] = [_candidate_id(arm, grid, config) for config in configs]
    return result


def build_abstract_design() -> dict[str, Any]:
    """Build deterministic IDs and split/family manifest, without card outcomes."""
    contexts: list[dict[str, Any]] = []
    for split_index, split in enumerate(SPLITS):
        for stratum_index, stratum in enumerate(STRATA):
            for family_index in range(2):
                context_id = f"{split}-{stratum}-family-{family_index + 1}"
                board_family_id = f"{split}-{stratum}-board-{family_index + 1}"
                board_seed = 720000 + split_index * 10000 + stratum_index * 100 + family_index * 10
                for variant_index, variant in enumerate(("high_blocker", "low_blocker")):
                    contexts.append({
                        "context_id": f"{context_id}-{variant}",
                        "split": split,
                        "stratum": stratum,
                        "board_family_id": board_family_id,
                        "matched_pair_id": context_id,
                        "blocker_variant": variant,
                        "board_seed": board_seed,
                        "range_seed": board_seed,
                        "blocker_variant_seed": board_seed + variant_index,
                        "design_slot": "positive_context_slot",
                        "positive_mass_status": "PENDING_STRATUM_SELECTOR_AND_RANGE_VALIDATION",
                        "designed_arm_scope": {
                            arm: (arm != "a_only" or stratum.startswith("quads_"))
                            for arm in ARMS
                        },
                        "eligibility_mask_status": "PENDING_STRUCTURAL_JOINT_MASS_ACTION_PREFLIGHT",
                        "arm_eligibility_status": {arm: "PENDING_COVERAGE" for arm in ARMS},
                        "action_support": {label: {"status": "PENDING_NATIVE_TREE"}
                                           for label in ACTION_LABELS},
                    })
        for control_index in range(2):
            contexts.append({
                "context_id": f"{split}-negative-control-{control_index + 1}",
                "split": split,
                "stratum": "negative_abstention_control",
                "board_family_id": f"{split}-negative-board-{control_index + 1}",
                "board_seed": 729000 + split_index * 100 + control_index,
                "range_seed": 729000 + split_index * 100 + control_index,
                "design_slot": "negative_abstention_control_slot",
                "positive_mass_status": "PENDING_MATERIALIZATION_AND_ZERO_MASS_VALIDATION",
                "designed_arm_scope": {arm: False for arm in SELECTIVE_ARMS},
                "eligibility_mask_status": "FROZEN_FALSE_BY_ZERO_MASS_CONTROL; PHYSICAL CHECK PENDING",
                "arm_eligibility_status": {arm: "PENDING_ZERO_MASS_ORACLE" for arm in ARMS},
                "control_requirements": {
                    "all_selective_selectors_false_per_combo": True,
                    "realized_policy_delta_zero": True,
                    "realized_reach_zero": True,
                    "validation_status": "PENDING_MATERIALIZATION_AND_POLICY_EXECUTION",
                },
                "action_support": {label: {"status": "PENDING_NATIVE_TREE"}
                                   for label in ACTION_LABELS},
            })
    document = {
        "schema": SCHEMA,
        "protocol_id": "plo4-semantic-hybrid-factorial-v2.1",
        "execution_status": "NOT EXECUTABLE: ABSTRACT DESIGN ONLY",
        "parent_lineage": {
            "v2_protocol_sha256": PARENT_PROTOCOL_SHA256,
            "v2_fixture_sha256": PARENT_FIXTURE_SHA256,
            "v2_bytes_preserved": True,
            "supersedes_v2": False,
            "v2_r1_generation_plan_sha256": V2_R1_GENERATION_PLAN_SHA256,
            "v2_r1_run_manifest_sha256": V2_R1_RUN_MANIFEST_SHA256,
            "v2_r1_runner_sha256": V2_R1_RUNNER_SHA256,
            "v2_native_lane_binary_sha256": V2_NATIVE_LANE_SHA256,
            "v2_donor_policy_sha256": V2_DONOR_POLICY_SHA256,
            "v2_donor_source_artifact_sha256": V2_DONOR_ARTIFACT_SHA256,
            "v2_fallback_policy_sha256": V2_FALLBACK_POLICY_SHA256,
            "v2_candidate_procedure_sha256": V2_CANDIDATE_PROCEDURE_SHA256,
            "v2_semantic_mapper_sha256": V2_SEMANTIC_MAPPER_SHA256,
            "v2_opponent_source_sha256": V2_OPPONENT_SOURCE_SHA256,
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
            "unconditioned_call_frequency": "pre-removal range-weighted call frequency scalar in [0,1]",
            "removed_class_mass": "removed class mass divided by pre-removal joint mass",
            "weaker_call_removed_mass": "sum hero_weight*opponent_weight for opponent holdings whose private cards intersect hero's cards, whose frozen combo-conditioned policy calls, and which rank strictly weaker than hero by the independent legal showdown oracle; divide by pre-removal joint mass over all range pairs before card-collision removal",
            "stronger_call_removed_mass": "sum hero_weight*opponent_weight for opponent holdings whose private cards intersect hero's cards, whose frozen combo-conditioned policy calls, and which rank strictly stronger than hero by the independent legal showdown oracle; divide by pre-removal joint mass over all range pairs before card-collision removal",
            "tie_call_removed_mass": "sum hero_weight*opponent_weight for opponent holdings whose private cards intersect hero's cards, whose frozen combo-conditioned policy calls, and which tie hero by the independent legal showdown oracle; divide by pre-removal joint mass over all range pairs before card-collision removal; report separately",
            "absolute_nuts": "Boolean from the independent exhaustive legal Omaha oracle, encoded as 0 or 1",
            "response_classification": "frozen opponent policy action per combo; stronger/weaker/tie from independent legal showdown oracle",
        },
        "transfer_selector_grid": {
            "rule": "transfer donor iff eligible_mask is true and w1*x1 + w2*x2 >= tau; otherwise retain fallback",
            "eligible_mask": "semantic stratum match AND positive-weight compatible joint mass AND exact supported action mapping",
            "coefficients": [list(vector) for vector in HEURISTIC_COEFFICIENTS],
            "thresholds": [{"numerator": index, "denominator": 8} for index in range(8)],
            "configurations": _grid(HEURISTIC_COEFFICIENTS),
            "tie_break_for_identical_grid_outputs": "lexical candidate ID",
        },
        "scorecard_grid": {
            "rule": "transfer donor iff eligible_mask is true and a*x1 + b*x2 + c*x3 >= tau; otherwise retain fallback",
            "eligible_mask": "semantic stratum match AND positive-weight compatible joint mass AND exact supported action mapping",
            "coefficients": [list(vector) for vector in SCORECARD_COEFFICIENTS],
            "thresholds": [{"numerator": index, "denominator": 8} for index in range(8)],
            "configurations": _grid(SCORECARD_COEFFICIENTS),
            "tie_break_for_identical_grid_outputs": "lexical candidate ID",
        },
        "candidate_identity_contract": {
            "format": "arm=<arm namespace>;grid=<grid namespace>;config=<canonical config id>",
            "candidate_ids_by_arm": candidate_identity_index(),
            "uniqueness_scope": "all fixed arms and all arm-specific grid candidates across every grid",
            "dedupe_key": "candidate_id plus canonical per-combo action distribution",
            "matrix_row_identity": "candidate_id",
            "lexical_tie_break_identity": "candidate_id",
        },
        "arm_specifications": json.loads(json.dumps(_canonical_arm_specifications())),
        "minimax_procedure": {
            "matrix_rows": "candidate policy candidate_id from candidate_identity_contract",
            "matrix_columns": "distinct frozen opponent behavior",
            "context_aggregation": "average the matched high/low blocker variants within each board family, then weight board families equally; blocker variants are not independent units",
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
            "selector_mask_precedes_threshold": True,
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
        "pending_execution_bindings": {
            "v2_source_bindings": "all parent v2 generation/run/donor/fallback/lane hashes are recorded above",
            "v21_module_and_script_sha256": "recorded by generator output; see design-source identities",
            "native_tree_and_profile_hashes": "PENDING_PHYSICAL_CONTEXT_AND_TREE_GENERATION",
        },
        "design_source_identities": {
            "module_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "generator_script_sha256": hashlib.sha256(
                Path(__file__).with_name("generate_prospective_economic_v21_design.py").read_bytes()
            ).hexdigest(),
        },
        "candidate_outcomes_read": False,
        "contexts": contexts,
    }
    document["design_sha256"] = canonical_sha256(document)
    return document


def validate_abstract_design(document: dict[str, Any]) -> None:
    _require(document.get("schema") == SCHEMA, "unsupported v2.1 design schema")
    lineage = document.get("parent_lineage", {})
    expected_lineage = {
        "v2_protocol_sha256": PARENT_PROTOCOL_SHA256,
        "v2_fixture_sha256": PARENT_FIXTURE_SHA256,
        "v2_r1_generation_plan_sha256": V2_R1_GENERATION_PLAN_SHA256,
        "v2_r1_run_manifest_sha256": V2_R1_RUN_MANIFEST_SHA256,
        "v2_r1_runner_sha256": V2_R1_RUNNER_SHA256,
        "v2_native_lane_binary_sha256": V2_NATIVE_LANE_SHA256,
        "v2_donor_policy_sha256": V2_DONOR_POLICY_SHA256,
        "v2_donor_source_artifact_sha256": V2_DONOR_ARTIFACT_SHA256,
        "v2_fallback_policy_sha256": V2_FALLBACK_POLICY_SHA256,
        "v2_candidate_procedure_sha256": V2_CANDIDATE_PROCEDURE_SHA256,
        "v2_semantic_mapper_sha256": V2_SEMANTIC_MAPPER_SHA256,
        "v2_opponent_source_sha256": V2_OPPONENT_SOURCE_SHA256,
    }
    _require(lineage.get("v2_protocol_sha256") == PARENT_PROTOCOL_SHA256 and
             lineage.get("v2_fixture_sha256") == PARENT_FIXTURE_SHA256 and
             lineage.get("v2_bytes_preserved") is True and
             all(lineage.get(key) == value for key, value in expected_lineage.items()),
             "v2 parent lineage or immutability binding differs")
    _require(document.get("arms") == list(ARMS), "v2.1 arm order or membership differs")
    arm_specs = document.get("arm_specifications")
    _require(isinstance(arm_specs, dict) and
             arm_specs == _canonical_arm_specifications(),
             "every candidate arm requires an operational specification")
    transfer_grid = document.get("transfer_selector_grid", {})
    scorecard_grid = document.get("scorecard_grid", {})
    _require(transfer_grid.get("coefficients") == [list(v) for v in HEURISTIC_COEFFICIENTS] and
             transfer_grid.get("thresholds") == [{"numerator": i, "denominator": 8}
                                                  for i in range(8)] and
             transfer_grid.get("configurations") == _grid(HEURISTIC_COEFFICIENTS) and
             scorecard_grid.get("coefficients") == [list(v) for v in SCORECARD_COEFFICIENTS] and
             scorecard_grid.get("thresholds") == [{"numerator": i, "denominator": 8}
                                                  for i in range(8)] and
             scorecard_grid.get("configurations") == _grid(SCORECARD_COEFFICIENTS),
             "frozen tuning grids differ from the canonical 64-config definitions")
    identity_contract = document.get("candidate_identity_contract", {})
    candidate_ids_by_arm = identity_contract.get("candidate_ids_by_arm", {})
    expected_candidate_ids = candidate_identity_index()
    all_candidate_ids = [candidate_id for ids in candidate_ids_by_arm.values()
                         for candidate_id in ids]
    _require(candidate_ids_by_arm == expected_candidate_ids and
             len(all_candidate_ids) == len(set(all_candidate_ids)) and
             identity_contract.get("format") ==
             "arm=<arm namespace>;grid=<grid namespace>;config=<canonical config id>" and
             identity_contract.get("dedupe_key") ==
             "candidate_id plus canonical per-combo action distribution" and
             identity_contract.get("matrix_row_identity") == "candidate_id" and
             identity_contract.get("lexical_tie_break_identity") == "candidate_id",
             "candidate_id must be fully namespaced and unique across arms and grids")
    _require(document.get("feature_transforms", {}).get("unconditioned_call_frequency") ==
             "pre-removal range-weighted call frequency scalar in [0,1]",
             "blocker-blind response feature must be one scalar pre-removal call frequency")
    _require(document.get("semantic_action_labels") == list(ACTION_LABELS) and
             document.get("bet_sizes_pot_fraction") == list(BET_SIZES),
             "semantic action set differs from frozen v2.1 sizes")
    lineage = document.get("parent_lineage", {})
    for key in ("v2_r1_generation_plan_sha256", "v2_r1_run_manifest_sha256",
                "v2_r1_runner_sha256", "v2_native_lane_binary_sha256",
                "v2_donor_policy_sha256", "v2_donor_source_artifact_sha256",
                "v2_fallback_policy_sha256", "v2_candidate_procedure_sha256",
                "v2_semantic_mapper_sha256", "v2_opponent_source_sha256"):
        _require(_is_sha256(lineage.get(key)), f"parent lineage identity is invalid: {key}")
    root = Path(__file__).resolve().parents[2]
    source_files = {
        "v2_protocol_sha256": root / "research/strategy_generalization/results/prospective-economic-protocol-v2.json",
        "v2_fixture_sha256": root / "research/strategy_generalization/fixtures/prospective-economic-heldout-v2.json",
        "v2_r1_run_manifest_sha256": root / "research/strategy_generalization/results/prospective-economic-v2-reference-run-r1.json",
        "v2_r1_runner_sha256": root / "research/strategy_generalization/run_prospective_economic_v2_reference_generation.py",
        "v2_candidate_procedure_sha256": root / "research/strategy_generalization/generate_prospective_economic_v2.py",
        "v2_donor_source_artifact_sha256": root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/fixed-opponent-root-ev-plo4-v2.json",
        "v2_semantic_mapper_sha256": root / "research/strategy_generalization/decision_signature_mapping.py",
        "v2_opponent_source_sha256": root / "research/strategy_generalization/fixed_opponent_profile_eval.py",
    }
    for key, path in source_files.items():
        _require(path.is_file() and hashlib.sha256(path.read_bytes()).hexdigest() ==
                 expected_lineage[key], f"parent source bytes differ for {key}")
    run_manifest = json.loads(source_files["v2_r1_run_manifest_sha256"].read_text(encoding="utf-8"))
    _require(run_manifest.get("protocol_sha256") == V2_R1_GENERATION_PLAN_SHA256 and
             run_manifest.get("native_lane_binary_sha256") == V2_NATIVE_LANE_SHA256,
             "v2 r1 run manifest protocol/lane identities differ")
    donor_doc = json.loads(source_files["v2_donor_source_artifact_sha256"].read_text(encoding="utf-8"))
    _require(donor_doc.get("certified_transfer_policy_hash") ==
             f"sha256:{V2_DONOR_POLICY_SHA256}" and
             donor_doc.get("complete_profile_certificates", {}).get(
                 "target_fit_category_argmax", {}).get("policy_hash") ==
             f"sha256:{V2_FALLBACK_POLICY_SHA256}",
             "v2 donor or fallback policy identity differs from bound source artifact")
    source_ids = document.get("design_source_identities", {})
    module_path = Path(__file__).resolve()
    generator_path = module_path.with_name("generate_prospective_economic_v21_design.py")
    _require(_is_sha256(source_ids.get("module_sha256")) and
             source_ids.get("module_sha256") == hashlib.sha256(module_path.read_bytes()).hexdigest() and
             _is_sha256(source_ids.get("generator_script_sha256")) and
             generator_path.is_file() and
             source_ids.get("generator_script_sha256") ==
             hashlib.sha256(generator_path.read_bytes()).hexdigest(),
             "v2.1 generator source identities are required")
    recorded_design_sha = document.get("design_sha256")
    without_hash = dict(document)
    without_hash.pop("design_sha256", None)
    _require(_is_sha256(recorded_design_sha) and
             recorded_design_sha == canonical_sha256(without_hash),
             "abstract design self-generation hash differs")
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
                         {"high_blocker", "low_blocker"} and
                         len({item.get("board_seed") for item in pair}) == 1 and
                         len({item.get("range_seed") for item in pair}) == 1 and
                         len({item.get("board_family_id") for item in pair}) == 1 and
                         len({item.get("matched_pair_id") for item in pair}) == 1
                         for pair in pairs.values()),
                     f"{split}/{stratum} must have two matched high/low board families")
        for row in positives:
            scope = row.get("designed_arm_scope")
            states = row.get("arm_eligibility_status")
            _require(isinstance(scope, dict) and set(scope) == set(ARMS) and
                     all(isinstance(value, bool) for value in scope.values()) and
                     isinstance(states, dict) and set(states) == set(ARMS) and
                     all(value == "PENDING_COVERAGE" for value in states.values()),
                     "positive design slots must keep measured arm eligibility pending")
        for row in negatives:
            scope = row.get("designed_arm_scope")
            requirements = row.get("control_requirements", {})
            _require(isinstance(scope, dict) and
                     all(scope.get(arm) is False for arm in SELECTIVE_ARMS) and
                     all(value == "PENDING_ZERO_MASS_ORACLE"
                         for value in row.get("arm_eligibility_status", {}).values()) and
                     requirements.get("all_selective_selectors_false_per_combo") is True and
                     requirements.get("realized_policy_delta_zero") is True and
                     requirements.get("realized_reach_zero") is True and
                     requirements.get("validation_status") ==
                     "PENDING_MATERIALIZATION_AND_POLICY_EXECUTION",
                     "negative controls must require abstention by selective arms")
    for row in contexts:
        support = row.get("action_support")
        _require(isinstance(support, dict) and set(support) == set(ACTION_LABELS),
                 "per-action native support statuses are required")
        expected_actions = {
            "check": "check", "bet_25": "bet:0.25", "bet_33": "bet:0.33",
            "bet_50": "bet:0.5", "bet_75": "bet:0.75", "bet_100": "bet:1.0",
        }
        for label, item in support.items():
            _require(isinstance(item, dict) and
                     item.get("status") in {"PENDING_NATIVE_TREE", "SUPPORTED", "UNSUPPORTED"},
                     f"invalid action support state for {label}")
            if item.get("status") == "SUPPORTED":
                tree_ids = item.get("tree_action_ids")
                _require(item.get("semantic_action") == expected_actions[label] and
                         isinstance(item.get("action_id"), str) and
                         bool(item["action_id"]) and isinstance(tree_ids, list) and
                         bool(tree_ids) and
                         all(isinstance(value, str) and value for value in tree_ids) and
                         len(tree_ids) == len(set(tree_ids)) and
                         item["action_id"] in tree_ids and
                         _is_sha256(item.get("tree_sha256")),
                         f"supported action {label} must bind exact tree action ID and SHA-256")
            if item.get("status") == "UNSUPPORTED":
                _require(isinstance(item.get("reason"), str) and item["reason"].strip(),
                         f"unsupported action {label} requires a reason")
        supported = [item for item in support.values() if item.get("status") == "SUPPORTED"]
        action_ids = [item.get("action_id") for item in supported]
        _require(len(action_ids) == len(set(action_ids)),
                 "supported semantic actions must have unique native action IDs")
        if supported:
            tree_hashes = {item.get("tree_sha256") for item in supported}
            tree_action_lists = {tuple(item.get("tree_action_ids", [])) for item in supported}
            _require(len(tree_hashes) == 1 and len(tree_action_lists) == 1,
                     "supported action identities must bind one exact native tree")


def serialize_design(document: dict[str, Any]) -> str:
    validate_abstract_design(document)
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=False) + "\n"
