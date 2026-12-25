from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import prospective_economic_v21_design as design
import prospective_economic_v21_design_generation_2 as generation_2


def reseal(document: dict) -> None:
    payload = dict(document)
    payload.pop("design_sha256", None)
    document["design_sha256"] = design.canonical_sha256(payload)


def test_design_has_72_board_families_144_context_slots_and_six_controls() -> None:
    document = design.build_abstract_design()
    design.validate_abstract_design(document)

    assert len(document["contexts"]) == 150
    for split in design.SPLITS:
        contexts = [row for row in document["contexts"] if row["split"] == split]
        assert sum(row["design_slot"] == "positive_context_slot" for row in contexts) == 48
        assert sum(row["design_slot"] == "negative_abstention_control_slot"
                   for row in contexts) == 2
    assert len(document["transfer_selector_grid"]["configurations"]) == 64
    assert len(document["scorecard_grid"]["configurations"]) == 64
    blind_inputs = document["arm_specifications"]["blocker_blind"]["inputs"]
    assert blind_inputs == ["category_strength", "unconditioned_call_frequency"]
    assert document["feature_transforms"]["unconditioned_call_frequency"] == (
        "pre-removal range-weighted call frequency scalar in [0,1]"
    )
    candidate_ids = [candidate_id
                     for ids in document["candidate_identity_contract"][
                         "candidate_ids_by_arm"].values()
                     for candidate_id in ids]
    assert len(candidate_ids) == len(set(candidate_ids))
    assert all(candidate_id.startswith("arm=") and ";grid=" in candidate_id and
               ";config=" in candidate_id for candidate_id in candidate_ids)


def test_a_only_is_scoped_to_quads_but_measured_eligibility_stays_pending() -> None:
    document = design.build_abstract_design()
    lower = [row for row in document["contexts"]
             if row["design_slot"] == "positive_context_slot" and
             not row["stratum"].startswith("quads_")]
    quads = [row for row in document["contexts"]
             if row["design_slot"] == "positive_context_slot" and
             row["stratum"].startswith("quads_")]

    assert lower and all(row["designed_arm_scope"]["a_only"] is False for row in lower)
    assert quads and all(row["designed_arm_scope"]["a_only"] is True for row in quads)
    assert all(row["arm_eligibility_status"]["a_only"] == "PENDING_COVERAGE"
               for row in lower + quads)
    for pair_id in {row["matched_pair_id"] for row in lower + quads}:
        pair = [row for row in lower + quads if row["matched_pair_id"] == pair_id]
        assert len({row["board_seed"] for row in pair}) == 1
        assert len({row["range_seed"] for row in pair}) == 1
        assert len({row["blocker_variant_seed"] for row in pair}) == 2


def test_pair_validator_rejects_mismatched_family_seed() -> None:
    document = design.build_abstract_design()
    pair = [row for row in document["contexts"]
            if row["split"] == "development" and
            row["stratum"] == design.STRATA[0] and
            row["matched_pair_id"].endswith("family-1")]
    pair[0]["range_seed"] += 1
    reseal(document)
    with pytest.raises(design.DesignError, match="matched high/low board families"):
        design.validate_abstract_design(document)


def test_negative_controls_require_selective_arm_abstention() -> None:
    document = design.build_abstract_design()
    controls = [row for row in document["contexts"]
                if row["design_slot"] == "negative_abstention_control_slot"]
    assert len(controls) == 6
    for control in controls:
        assert control["positive_mass_status"].startswith("PENDING_MATERIALIZATION")
        requirements = control["control_requirements"]
        assert requirements["all_selective_selectors_false_per_combo"] is True
        assert requirements["realized_policy_delta_zero"] is True
        assert requirements["realized_reach_zero"] is True
        for config in design.build_abstract_design()["transfer_selector_grid"]["configurations"]:
            assert not design.selector_uses_donor(
                False, [1.0, 1.0], config["coefficients"], config["threshold_numerator"]
            )
        for config in design.build_abstract_design()["scorecard_grid"]["configurations"]:
            assert not design.selector_uses_donor(
                False, [1.0, 1.0, 1.0], config["coefficients"],
                config["threshold_numerator"]
            )


def test_unsupported_exact_action_is_explicit_and_never_substituted() -> None:
    document = design.build_abstract_design()
    row = document["contexts"][0]
    row["action_support"]["bet_25"] = {
        "status": "UNSUPPORTED", "reason": "bet:0.25 absent from this tree"
    }
    reseal(document)
    design.validate_abstract_design(document)

    row["action_support"]["bet_25"] = {
        "status": "SUPPORTED", "semantic_action": "bet:0.25", "action_id": "native-25",
        "tree_action_ids": ["native-33"], "tree_sha256": "a" * 64,
    }
    reseal(document)
    with pytest.raises(design.DesignError, match="exact tree action ID"):
        design.validate_abstract_design(document)


def test_supported_action_ids_must_be_unique_and_bound_to_one_tree() -> None:
    document = design.build_abstract_design()
    row = document["contexts"][0]
    supported = {
        "check": {"status": "SUPPORTED", "semantic_action": "check", "action_id": "same",
                  "tree_action_ids": ["same", "bet-25"], "tree_sha256": "a" * 64},
        "bet_25": {"status": "SUPPORTED", "semantic_action": "bet:0.25", "action_id": "same",
                   "tree_action_ids": ["same", "bet-25"], "tree_sha256": "a" * 64},
    }
    row["action_support"].update(supported)
    reseal(document)
    with pytest.raises(design.DesignError, match="unique native action IDs"):
        design.validate_abstract_design(document)


def test_native_action_ids_and_tree_action_lists_must_be_nonempty_unique_strings() -> None:
    document = design.build_abstract_design()
    row = document["contexts"][0]
    row["action_support"]["check"] = {
        "status": "SUPPORTED", "semantic_action": "check", "action_id": "",
        "tree_action_ids": ["check"], "tree_sha256": "a" * 64,
    }
    reseal(document)
    with pytest.raises(design.DesignError, match="exact tree action ID"):
        design.validate_abstract_design(document)

    row["action_support"]["check"] = {
        "status": "SUPPORTED", "semantic_action": "check", "action_id": "check",
        "tree_action_ids": ["check", "check"], "tree_sha256": "a" * 64,
    }
    reseal(document)
    with pytest.raises(design.DesignError, match="exact tree action ID"):
        design.validate_abstract_design(document)


def test_arm_mechanism_selection_and_training_are_canonical() -> None:
    document = design.build_abstract_design()
    for field in ("mechanism", "selection", "training_data"):
        mutated = copy.deepcopy(document)
        mutated["arm_specifications"]["blocker_blind"][field] = "not defined"
        reseal(mutated)
        with pytest.raises(design.DesignError, match="operational specification"):
            design.validate_abstract_design(mutated)


def test_full_transfer_is_root_only_and_blind_call_feature_is_scalar() -> None:
    document = design.build_abstract_design()
    assert all(spec["scope"] == "hero_root_decision_only"
               for spec in document["arm_specifications"].values())
    assert "complete mapped donor action distribution per combo" in (
        document["arm_specifications"]["full_transfer"]["mechanism"]
    )
    assert "unconditioned_call_frequency" in document["arm_specifications"]["blocker_blind"]["inputs"]
    assert document["feature_transforms"]["unconditioned_call_frequency"] == (
        "pre-removal range-weighted call frequency scalar in [0,1]"
    )
    assert document["arm_specifications"]["nuts_blocker_only"]["inputs"] == [
        "absolute_nuts", "weaker_call_removed_mass"
    ]
    assert "strictly weaker than hero" in document["feature_transforms"][
        "weaker_call_removed_mass"
    ]
    assert "strictly stronger than hero" in document["feature_transforms"][
        "stronger_call_removed_mass"
    ]


def test_candidate_ids_are_namespaced_and_collisions_are_rejected() -> None:
    document = design.build_abstract_design()
    ids_by_arm = document["candidate_identity_contract"]["candidate_ids_by_arm"]
    assert ids_by_arm["strength_only"][0] != ids_by_arm["blocker_blind"][0]
    mutated = copy.deepcopy(document)
    mutated_ids = mutated["candidate_identity_contract"]["candidate_ids_by_arm"]
    mutated_ids["blocker_blind"][0] = mutated_ids["strength_only"][0]
    reseal(mutated)
    with pytest.raises(design.DesignError, match="candidate_id must be fully namespaced"):
        design.validate_abstract_design(mutated)


def test_blocker_blind_response_vector_is_rejected() -> None:
    document = design.build_abstract_design()
    mutated = copy.deepcopy(document)
    mutated["feature_transforms"]["unconditioned_call_frequency"] = (
        "pre-removal fold/call/raise frequency vector"
    )
    reseal(mutated)
    with pytest.raises(design.DesignError, match="one scalar pre-removal call frequency"):
        design.validate_abstract_design(mutated)


def test_parent_and_generator_hashes_are_valid() -> None:
    document = design.build_abstract_design()
    lineage = document["parent_lineage"]
    assert lineage["v2_r1_run_manifest_sha256"] == design.V2_R1_RUN_MANIFEST_SHA256
    assert design._is_sha256(document["design_source_identities"]["module_sha256"])
    assert design._is_sha256(document["design_sha256"])


def test_lineage_and_sample_size_are_bound() -> None:
    document = design.build_abstract_design()
    mutated = copy.deepcopy(document)
    mutated["parent_lineage"]["v2_fixture_sha256"] = "0" * 64
    with pytest.raises(design.DesignError, match="lineage"):
        design.validate_abstract_design(mutated)
    mutated = copy.deepcopy(document)
    mutated["parent_lineage"]["v2_r1_generation_plan_sha256"] = "0" * 64
    reseal(mutated)
    with pytest.raises(design.DesignError, match="lineage"):
        design.validate_abstract_design(mutated)
    mutated = copy.deepcopy(document)
    mutated["contexts"].pop()
    reseal(mutated)
    with pytest.raises(design.DesignError, match="144 positive contexts"):
        design.validate_abstract_design(mutated)


def test_underspecified_candidate_arm_is_rejected() -> None:
    document = design.build_abstract_design()
    del document["arm_specifications"]["blocker_blind"]
    reseal(document)
    with pytest.raises(design.DesignError, match="operational specification"):
        design.validate_abstract_design(document)


def test_invalid_or_unknown_arm_features_are_rejected() -> None:
    document = design.build_abstract_design()
    document["arm_specifications"]["blocker_blind"]["inputs"] = ["removed_call_mass"]
    reseal(document)
    with pytest.raises(design.DesignError, match="operational specification"):
        design.validate_abstract_design(document)

    document = design.build_abstract_design()
    document["arm_specifications"]["blocker_blind"]["fallback"] = "nearest-size"
    reseal(document)
    with pytest.raises(design.DesignError, match="operational specification"):
        design.validate_abstract_design(document)


def test_grid_is_canonical_not_just_64_entries() -> None:
    document = design.build_abstract_design()
    document["transfer_selector_grid"]["configurations"][0]["threshold_numerator"] = 1
    reseal(document)
    with pytest.raises(design.DesignError, match="canonical 64-config"):
        design.validate_abstract_design(document)


def test_serialized_design_is_deterministic() -> None:
    first = design.serialize_design(design.build_abstract_design())
    second = design.serialize_design(design.build_abstract_design())
    assert first == second
    assert json.loads(first)["execution_status"].startswith("NOT EXECUTABLE")


def test_minimax_aggregates_matched_variants_then_weights_families_equally() -> None:
    document = design.build_abstract_design()
    assert document["minimax_procedure"]["context_aggregation"] == (
        "average the matched high/low blocker variants within each board family, "
        "then weight board families equally; blocker variants are not independent units"
    )


def test_minimax_inputs_exclude_policies_derived_from_the_matrix() -> None:
    rows = generation_2.effective_minimax_procedure()["input_candidate_ids"]
    index = design.candidate_identity_index()
    derived = set(index["frozen_minimax"]) | set(index["selective"])
    assert derived.isdisjoint(rows)
    assert set(rows) == {candidate_id for ids in index.values()
                         for candidate_id in ids} - derived
    assert len(rows) == len(set(rows)) == 330


def test_generation_2_supersedes_generation_1_without_editing_it() -> None:
    fixtures = ROOT / "research/strategy_generalization/fixtures"
    parent_bytes = (fixtures / "prospective-economic-factorial-v21-design.json").read_bytes()
    assert hashlib.sha256(parent_bytes).hexdigest() == generation_2.PARENT_DESIGN_FILE_SHA256
    assert parent_bytes.decode("utf-8") == design.serialize_design(design.build_abstract_design())
    committed = (fixtures / "prospective-economic-factorial-v21-design-generation-2.json"
                 ).read_text(encoding="utf-8")
    assert committed == generation_2.serialize_generation_2(generation_2.build_generation_2())
    document = json.loads(committed)
    assert document["supersedes"]["design_sha256"] == json.loads(parent_bytes)["design_sha256"]
    assert document["execution_status"].startswith("NOT EXECUTABLE")


def test_generation_2_rejects_a_reintroduced_minimax_row() -> None:
    document = generation_2.build_generation_2()
    contract = document["minimax_input_contract"]
    contract["candidate_ids"].append(design.candidate_identity_index()["frozen_minimax"][0])
    contract["candidate_ids_sha256"] = design.canonical_sha256(contract["candidate_ids"])
    reseal(document)
    with pytest.raises(design.DesignError, match="supersession contract"):
        generation_2.validate_generation_2(document)
