from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import compose_v21_development_policies as composer
from solver_profiles import canonical_profile_hash


def test_manifest_is_development_only_and_binds_parent_and_source_hashes() -> None:
    manifest = composer.build_manifest()
    composer.validate_manifest(manifest)
    assert manifest["development_context_count"] == 50
    assert manifest["non_minimax_candidate_count"] == 331
    assert all(context_id.startswith("development-")
               for context_id in manifest["development_context_ids"])
    assert manifest["candidate_outcomes_read"] is False
    assert manifest["candidate_ev_computed"] is False
    assert manifest["minimax_candidate"]["status"] == "PENDING_DEVELOPMENT_MATRIX"
    assert manifest["parent_lineage"]["physical_fixture_id"].endswith("generation-6.json")
    assert len(manifest["parent_lineage"]["physical_fixture_sha256"]) == 64
    assert len(manifest["parent_lineage"]["native_preflight_sha256"]) == 64


def test_constant_policies_are_per_combo_pure_and_exactly_mapped() -> None:
    manifest = composer.build_manifest()
    constants = [row for row in manifest["candidate_records"]
                 if row["arm"] == "constant_legal_action"]
    assert len(constants) == 6
    assert all(row["status"] == "MATERIALIZED_DEVELOPMENT_ONLY" for row in constants)
    assert {row["semantic_action"] for row in constants} == set(composer.CONSTANT_ACTIONS)
    for candidate in constants:
        assert len(candidate["contexts"]) == 50
        for context in candidate["contexts"]:
            assert context["native_tree_sha256"]
            assert context["native_action_map_sha256"]
            assert context["range_sha256"]
            for combo_policy in context["per_combo_root_policy"]:
                assert len(combo_policy["hero_combo"]) == 8
                native_action = ("CALL" if candidate["semantic_action"] == "check"
                                 else composer.CONSTANT_ACTIONS[
                                     candidate["semantic_action"]
                                 ])
                assert combo_policy["distribution"] == [{
                    "native_action_id": native_action,
                    "probability_numerator": 1,
                    "probability_denominator": 1,
                }]


def test_unavailable_profiles_remain_pending_and_control_masks_are_false() -> None:
    manifest = composer.build_manifest()
    pending = [row for row in manifest["candidate_records"]
               if row["arm"] != "constant_legal_action"]
    assert len(pending) == 325
    assert all(row["policy_distributions"] == [] for row in pending)
    assert all(set(row["development_context_ids"]) ==
               set(manifest["development_context_ids"]) for row in pending)
    assert all(not profile["explicit_combo_keys_present"]
               for profile in manifest["pending_input_evidence"].values())
    assert all(profile["root_action_ids"] == [["check", "bet:0.5", "bet:1"]]
               for profile in manifest["pending_input_evidence"].values())
    assert all(
        "crosswalked to the canonical combos of its hash-bound historical source ranges"
        in row["pending_reason"]
        for row in pending
        if row["arm"] in {"strength_only", "blocker_blind", "nuts_blocker_only",
                          "conditional_blocker_aware", "compact_scorecard", "a_only"}
    )
    assert all(
        "does not map source combos to the different Gen6 target ranges or boards"
        in row["pending_reason"]
        for row in pending
        if row["arm"] in {"strength_only", "blocker_blind", "nuts_blocker_only",
                          "conditional_blocker_aware", "compact_scorecard", "a_only"}
    )
    controls = manifest["negative_control_selector_gates"]
    assert len(controls) == 322
    for gate in controls:
        assert gate["selector_eligible_by_context"]
        assert set(gate["selector_eligible_by_context"].values()) == {False}
        assert gate["required_policy_delta"] == "zero"
        assert gate["realized_policy_delta_status"] == "PENDING_INPUT_POLICY_DISTRIBUTIONS"


def test_a_only_scope_and_selective_configurations_are_frozen() -> None:
    manifest = composer.build_manifest()
    a_only = next(row for row in manifest["candidate_records"] if row["arm"] == "a_only")
    scope = a_only["designed_arm_scope_by_context"]
    fixture = json.loads(composer.FIXTURE_PATH.read_bytes())
    for context in fixture["contexts"]:
        if context["split"] != "development":
            continue
        expected = context["designed_arm_scope"]["a_only"]
        assert scope[context["context_id"]] is expected
    for arm in ("strength_only", "blocker_blind", "nuts_blocker_only",
                "conditional_blocker_aware", "compact_scorecard"):
        candidates = [row for row in manifest["candidate_records"] if row["arm"] == arm]
        assert len(candidates) == 64
        assert len({json.dumps(row["configuration"], sort_keys=True) for row in candidates}) == 64


def test_mutations_reject_candidate_collision_missing_exact_action_and_hash_change() -> None:
    manifest = composer.build_manifest()
    mutated = copy.deepcopy(manifest)
    mutated["candidate_records"][1]["candidate_id"] = mutated["candidate_records"][0][
        "candidate_id"
    ]
    with pytest.raises(composer.ComposerError, match="unique and fully represented"):
        composer.validate_manifest(mutated)

    mutated = copy.deepcopy(manifest)
    first_constant = next(row for row in mutated["candidate_records"]
                          if row["arm"] == "constant_legal_action")
    first_constant["contexts"][0]["per_combo_root_policy"][0]["distribution"][0][
        "native_action_id"
    ] = "UNSUPPORTED_NEAREST_SIZE"
    with pytest.raises(composer.ComposerError, match="normalized"):
        composer.validate_manifest(mutated)

    fixture = json.loads(composer.FIXTURE_PATH.read_bytes())
    native = json.loads(composer.NATIVE_PATH.read_bytes())
    first_dev = next(row for row in native["contexts"] if row.get("split") == "development")
    first_dev["action_map"].pop()
    with pytest.raises(composer.ComposerError, match="lacks exact action mapping"):
        composer._development_inputs(fixture, native)

    mutated = copy.deepcopy(manifest)
    mutated["parent_lineage"]["physical_fixture_sha256"] = "0" * 64
    with pytest.raises(composer.ComposerError, match="parent hashes"):
        composer.validate_manifest(mutated)


def test_manifest_bytes_are_deterministic_and_self_hashed() -> None:
    first = composer.serialize_manifest(composer.build_manifest())
    second = composer.serialize_manifest(composer.build_manifest())
    assert first == second
    assert first == composer.OUTPUT_PATH.read_bytes()
    sidecar_hash = composer.OUTPUT_PATH.with_suffix(
        composer.OUTPUT_PATH.suffix + ".sha256"
    ).read_text(encoding="ascii").split()[0]
    assert sidecar_hash == composer.sha256_bytes(first)
    document = json.loads(first)
    stored_hash = document.pop("manifest_sha256")
    assert stored_hash == composer.sha256_value(document)


def test_mutations_reject_pending_status_control_omission_and_wrong_action_id() -> None:
    manifest = composer.build_manifest()

    mutated = copy.deepcopy(manifest)
    pending = next(row for row in mutated["candidate_records"]
                   if row["status"] == "INPUT_PROFILE_PENDING")
    pending["status"] = "READY"
    with pytest.raises(composer.ComposerError, match="status does not match"):
        composer.validate_manifest(mutated)

    mutated = copy.deepcopy(manifest)
    mutated["negative_control_selector_gates"].pop()
    with pytest.raises(composer.ComposerError, match="cover every selective candidate"):
        composer.validate_manifest(mutated)

    fixture = json.loads(composer.FIXTURE_PATH.read_bytes())
    native = json.loads(composer.NATIVE_PATH.read_bytes())
    native_context = next(row for row in native["contexts"]
                          if row.get("split") == "development")
    raise_25 = next(row for row in native_context["action_map"]
                    if row["semantic_action_id"] == "RAISE_25")
    raise_25["native_action_id"] = "RAISE_33"
    with pytest.raises(composer.ComposerError, match="incorrect native action mapping"):
        composer._development_inputs(fixture, native)


def test_manifest_validator_checks_present_embedded_hash() -> None:
    manifest = json.loads(composer.serialize_manifest(composer.build_manifest()))
    manifest["manifest_sha256"] = "0" * 64
    with pytest.raises(composer.ComposerError, match="embedded manifest hash"):
        composer.validate_manifest(manifest)


def test_manifest_rejects_candidate_payload_relabeling() -> None:
    manifest = composer.build_manifest()
    candidate = next(row for row in manifest["candidate_records"]
                     if row["arm"] == "blocker_blind")
    candidate["configuration"]["threshold_numerator"] += 1
    with pytest.raises(composer.ComposerError, match="payload does not match"):
        composer.validate_manifest(manifest)

    manifest = composer.build_manifest()
    candidate = next(row for row in manifest["candidate_records"]
                     if row["arm"] == "blocker_blind")
    candidate["arm"] = "strength_only"
    with pytest.raises(composer.ComposerError, match="payload does not match"):
        composer.validate_manifest(manifest)


def test_manifest_rejects_constant_action_and_control_arm_relabeling() -> None:
    manifest = composer.build_manifest()
    constant = next(row for row in manifest["candidate_records"]
                    if row["arm"] == "constant_legal_action")
    constant["semantic_action"] = "bet_25"
    with pytest.raises(composer.ComposerError, match="constant action"):
        composer.validate_manifest(manifest)

    manifest = composer.build_manifest()
    manifest["negative_control_selector_gates"][0]["arm"] = "strength_only"
    with pytest.raises(composer.ComposerError, match="negative control arm"):
        composer.validate_manifest(manifest)


def test_cited_donor_and_fallback_profiles_are_the_policies_frozen_in_the_design() -> None:
    lineage = json.loads(composer.DESIGN_PATH.read_bytes())["parent_lineage"]
    for role, path in (("donor", composer.DONOR_PROFILE_PATH),
                       ("fallback", composer.FALLBACK_PROFILE_PATH)):
        profile = json.loads(path.read_bytes())
        identity = canonical_profile_hash(profile)
        assert profile["strategy_hash"] == identity
        assert identity == f"sha256:{lineage[f'v2_{role}_policy_sha256']}"
