from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import prospective_economic_v21_design as design


def test_design_has_72_stratum_slots_and_six_negative_controls() -> None:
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
    assert document["arm_specifications"]["blocker_blind"].endswith(
        "removal, reach and conditional response features are forbidden"
    )


def test_a_only_abstains_outside_quads_strata() -> None:
    document = design.build_abstract_design()
    lower = [row for row in document["contexts"]
             if row["design_slot"] == "positive_context_slot" and
             not row["stratum"].startswith("quads_")]
    quads = [row for row in document["contexts"]
             if row["design_slot"] == "positive_context_slot" and
             row["stratum"].startswith("quads_")]

    assert lower and all(row["arm_eligibility"]["a_only"] is False for row in lower)
    assert quads and all(row["arm_eligibility"]["a_only"] is True for row in quads)


def test_negative_controls_require_selective_arm_abstention() -> None:
    document = design.build_abstract_design()
    controls = [row for row in document["contexts"]
                if row["design_slot"] == "negative_abstention_control_slot"]
    assert len(controls) == 6
    for control in controls:
        assert control["positive_mass_status"].startswith("PENDING_MATERIALIZATION")
        assert all(control["required_policy_change"][arm] is False
                   for arm in design.SELECTIVE_ARMS)


def test_unsupported_exact_action_is_explicit_and_never_substituted() -> None:
    document = design.build_abstract_design()
    row = document["contexts"][0]
    row["native_action_mapping_status"] = "UNSUPPORTED"
    row["native_action_mapping_reason"] = "bet:0.25 absent from this tree"
    design.validate_abstract_design(document)

    row["native_action_mapping_status"] = "SUPPORTED"
    row["native_action_mapping"] = {
        "check": {"semantic_action": "check", "action_id": "check", "tree_sha256": "a" * 64},
        "bet_25": {"semantic_action": "bet:0.33", "action_id": "bet:0.33", "tree_sha256": "a" * 64},
        "bet_33": {"semantic_action": "bet:0.33", "action_id": "bet:0.33", "tree_sha256": "a" * 64},
        "bet_50": {"semantic_action": "bet:0.5", "action_id": "bet:0.5", "tree_sha256": "a" * 64},
        "bet_75": {"semantic_action": "bet:0.75", "action_id": "bet:0.75", "tree_sha256": "a" * 64},
        "bet_100": {"semantic_action": "bet:1.0", "action_id": "bet:1.0", "tree_sha256": "a" * 64},
    }
    with pytest.raises(design.DesignError, match="exact action IDs"):
        design.validate_abstract_design(document)


def test_lineage_and_sample_size_are_bound() -> None:
    document = design.build_abstract_design()
    mutated = copy.deepcopy(document)
    mutated["parent_lineage"]["v2_fixture_sha256"] = "0" * 64
    with pytest.raises(design.DesignError, match="lineage"):
        design.validate_abstract_design(mutated)
    mutated = copy.deepcopy(document)
    mutated["contexts"].pop()
    with pytest.raises(design.DesignError, match="144 positive contexts"):
        design.validate_abstract_design(mutated)


def test_underspecified_candidate_arm_is_rejected() -> None:
    document = design.build_abstract_design()
    del document["arm_specifications"]["blocker_blind"]
    with pytest.raises(design.DesignError, match="operational specification"):
        design.validate_abstract_design(document)


def test_serialized_design_is_deterministic() -> None:
    first = design.serialize_design(design.build_abstract_design())
    second = design.serialize_design(design.build_abstract_design())
    assert first == second
    assert json.loads(first)["execution_status"].startswith("NOT EXECUTABLE")
