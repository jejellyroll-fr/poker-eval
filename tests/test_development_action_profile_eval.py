from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import fixed_opponent_profile_eval
from development_action_profile_eval import (
    _canonical_json_sha256,
    _legal_action_mapping,
    _preflight_context_output_dirs,
    _safe_component,
    _validate_action_mapping,
    _validate_frozen_contexts,
    _validate_native_tree_settings,
    evaluate_development_context,
    evaluate_development_contexts,
    force_root_action_profile,
    root_action_combo_ledger,
)
from solver_profiles import canonical_profile_hash


def tiny_context() -> tuple[dict, dict]:
    tree_hash = "sha256:" + "a" * 64
    range_hashes = ["sha256:" + "b" * 64, "sha256:" + "c" * 64]
    manifest = {
        "schema": "pe-plo4-river-tree/v1",
        "tree_hash": tree_hash,
        "board": ["2c", "3d", "4h", "5s", "9c"],
        "ranges": [{"hash": value} for value in range_hashes],
        "nodes": [
            {"id": 0, "path": "r", "terminal": False, "player": 1,
             "actions": [{"id": "check", "child": 1},
                         {"id": "bet:0.5", "child": 2}]},
            {"id": 1, "path": "r/check", "terminal": False, "player": 0,
             "actions": [{"id": "check", "child": 3},
                         {"id": "bet:0.5", "child": 4}]},
            {"id": 2, "path": "r/bet:0.5", "terminal": False, "player": 0,
             "actions": [{"id": "fold", "child": 5},
                         {"id": "call", "child": 6}]},
            {"id": 3, "terminal": True, "terminal_kind": "fold",
             "payoff": [0, -4]},
            {"id": 4, "terminal": True, "terminal_kind": "fold",
             "payoff": [0, 4]},
            {"id": 5, "terminal": True, "terminal_kind": "fold",
             "payoff": [-5, 5]},
            {"id": 6, "terminal": True, "terminal_kind": "fold",
             "payoff": [-1, 1]},
        ],
    }
    profile = {
        "schema": "pe-plo4-frozen-strategy/v1",
        "game": "plo4_river_tree",
        "tree_hash": tree_hash,
        "range_hashes": range_hashes,
        "board": manifest["board"],
        "combo_width": 1,
        "averaging": "average_policy",
        "quantization": "float64",
        "decisions": [
            {"node": 0, "path": "r", "player": 1,
             "action_ids": ["check", "bet:0.5"],
             "probabilities": [[0.5], [0.5]]},
            {"node": 1, "path": "r/check", "player": 0,
             "action_ids": ["check", "bet:0.5"],
             "probabilities": [[0.25], [0.75]]},
            {"node": 2, "path": "r/bet:0.5", "player": 0,
             "action_ids": ["fold", "call"],
             "probabilities": [[0.5], [0.5]]},
        ],
    }
    profile["strategy_hash"] = canonical_profile_hash(profile)
    return manifest, profile


def test_force_root_action_keeps_opponent_continuation_and_rehashes():
    _, profile = tiny_context()
    forced = force_root_action_profile(profile, hero_seat=1, action_id="bet:0.5")
    assert forced["decisions"][0]["probabilities"] == [[0.0], [1.0]]
    assert forced["decisions"][1]["probabilities"] == [[0.25], [0.75]]
    assert forced["decisions"][2]["probabilities"] == [[0.5], [0.5]]
    assert forced["strategy_hash"] == canonical_profile_hash(forced)
    assert forced["strategy_hash"] != profile["strategy_hash"]


def test_frozen_action_mapping_can_include_additional_legal_bet_size():
    assert _validate_action_mapping({
        "check": "check", "bet_50": "bet:0.5", "bet_100": "bet:1.0"
    }) == {"check": "check", "bet_50": "bet:0.5", "bet_100": "bet:1.0"}


def test_optional_bet_sizes_are_skipped_when_absent_from_native_root():
    mapping = _validate_action_mapping({
        "check": "check", "bet_50": "bet:0.5", "bet_100": "bet:1"
    })
    assert _legal_action_mapping(mapping, ["check", "bet:0.5"]) == {
        "check": "check", "bet_50": "bet:0.5"
    }
    with pytest.raises(ValueError, match="required frozen root action"):
        _legal_action_mapping(mapping, ["check", "bet:1"])


def test_native_tree_stack_setting_binds_both_seats():
    context = {"context_id": "development-a", "stack": 150, "pot": 100,
               "invested": [0, 0], "first_to_act": 0, "big_blind": 2}
    manifest = {"stacks": [150, 150], "pot": 100, "invested": [0, 0],
                "first_to_act": 0, "big_blind": 2}
    _validate_native_tree_settings(manifest, context)
    manifest["stacks"] = [150, 149]
    with pytest.raises(ValueError, match="tree stacks differ"):
        _validate_native_tree_settings(manifest, context)


@pytest.mark.parametrize("value", ["../escape", "nested/path", "..", "", "has space"])
def test_output_path_components_reject_traversal_and_ambiguous_names(value: str):
    with pytest.raises(ValueError, match="safe filename component"):
        _safe_component(value, "context identifier")


def test_action_ledger_reports_compatible_mass_ev_and_opponent_response():
    manifest, profile = tiny_context()
    ranges = ("6c7c8cTc:1", "6d7d8dTd:1")
    check = root_action_combo_ledger(
        manifest, profile, ranges, hero_seat=1, action_id="check"
    )
    bet = root_action_combo_ledger(
        manifest, profile, ranges, hero_seat=1, action_id="bet:0.5"
    )
    assert len(check) == len(bet) == 1
    assert check[0]["compatible_opponent_combo_count"] == 1
    assert check[0]["joint_compatible_mass"] == 1.0
    assert check[0]["conditional_ev_chips"] == pytest.approx(2.0)
    assert check[0]["opponent_response_probabilities"] == {
        "check": 0.25, "bet:0.5": 0.75
    }
    assert bet[0]["conditional_ev_chips"] == pytest.approx(3.0)
    assert bet[0]["opponent_response_probabilities"] == {
        "fold": 0.5, "call": 0.5
    }


def test_evaluation_requires_frozen_preregistration_before_reading_artifacts(tmp_path: Path):
    context = {"context_id": "development-1", "split": "development"}
    with pytest.raises(ValueError, match="frozen preregistration"):
        evaluate_development_context(
            context=context,
            manifest_path=tmp_path / "not-read-tree.json",
            target_profile_path=tmp_path / "not-read-profile.json",
            certify=tmp_path / "not-run-certifier",
            ranges=("", ""),
            action_mapping={"check": "check", "bet_50": "bet:0.5"},
            output_dir=tmp_path / "out",
            preregistration_frozen=False,
            preregistration_sha256="",
            fixture_sha256="",
            native_lane_binary_sha256="",
            expected_source_sha256={},
            expected_manifest_sha256="",
            expected_target_profile_sha256="",
        )


def test_evaluation_rejects_non_development_context_before_reading_artifacts(tmp_path: Path):
    context = {"context_id": "validation-1", "split": "validation"}
    with pytest.raises(ValueError, match="only development contexts"):
        evaluate_development_context(
            context=context,
            manifest_path=tmp_path / "not-read-tree.json",
            target_profile_path=tmp_path / "not-read-profile.json",
            certify=tmp_path / "not-run-certifier",
            ranges=("", ""),
            action_mapping={"check": "check", "bet_50": "bet:0.5"},
            output_dir=tmp_path / "out",
            preregistration_frozen=True,
            preregistration_sha256="a" * 64,
            fixture_sha256="b" * 64,
            native_lane_binary_sha256="c" * 64,
            expected_source_sha256={},
            expected_manifest_sha256="c" * 64,
            expected_target_profile_sha256="d" * 64,
        )


def test_batch_preflights_every_split_before_any_evaluation(tmp_path: Path):
    identity = {
        "preregistration_frozen": True,
        "preregistration_sha256": "a" * 64,
        "fixture_sha256": "b" * 64,
        "native_lane_binary_sha256": "c" * 64,
        "action_mapping": {"check": "check", "bet_50": "bet:0.5"},
    }
    contexts = [
        {"context_id": "development-1", "split": "development"},
        {"context_id": "final-1", "split": "final_test"},
    ]
    with pytest.raises(ValueError, match="only development contexts"):
        evaluate_development_contexts(
            contexts=contexts,
            native_artifacts={},
            certify=tmp_path / "not-run-certifier",
            output_dir=tmp_path / "out",
            frozen_identity=identity,
        )


def test_frozen_inputs_bind_exact_protocol_fixture_and_development_context(tmp_path: Path):
    context = {"context_id": "development-1", "split": "development",
               "hero_seat": 0, "opponent_seat": 1,
               "family_id": "development-board", "coverage_expectation": "positive",
               "action_mapping": {"check": "check", "bet_50": "bet:0.5"}}
    validation = dict(context, context_id="validation-1", split="validation",
                      family_id="validation-board")
    final = dict(context, context_id="final-1", split="final_test",
                 family_id="final-board")
    fixture_contexts = [context, validation, final]
    fixture_path = tmp_path / "fixture.json"
    fixture_path.write_text(json.dumps({"contexts": fixture_contexts}, sort_keys=True) + "\n")
    fixture_sha = hashlib.sha256(fixture_path.read_bytes()).hexdigest()
    source_sha = {"certifier_binary": "e" * 64}
    native_lane_sha = "f" * 64
    native_artifacts = {"development-1": {
        "manifest_sha256": "a" * 64,
        "target_profile_sha256": "b" * 64,
    }}
    protocol_path = tmp_path / "protocol.json"
    protocol = {
        "schema": "pe-555-prospective-economic-factorial-protocol/v3",
        "execution_status": "NOT EXECUTED",
        "fixture_sha256": fixture_sha,
        "native_lane_binary_sha256": native_lane_sha,
        "evaluation_source_sha256": source_sha,
        "native_artifacts": native_artifacts,
        "action_mapping": {"check": "check", "bet_50": "bet:0.5"},
        "split_design": {
            split: {
                "context_count": 1,
                "positive_context_count": 1,
                "negative_control_count": 0,
                "independent_board_family_count": 1,
                "context_manifest_sha256": _canonical_json_sha256([row]),
            }
            for split, row in (("development", context), ("validation", validation),
                               ("final_test", final))
        },
    }
    protocol_path.write_text(json.dumps(protocol, sort_keys=True) + "\n")
    protocol_sha = hashlib.sha256(protocol_path.read_bytes()).hexdigest()

    _validate_frozen_contexts(
        contexts=[context], protocol_path=protocol_path, fixture_path=fixture_path,
        expected_protocol_sha256=protocol_sha, expected_fixture_sha256=fixture_sha,
        expected_native_lane_binary_sha256=native_lane_sha,
        expected_source_sha256=source_sha,
        expected_native_artifacts=native_artifacts,
        action_mapping=protocol["action_mapping"],
        require_complete_development_split=False,
    )
    mutated = dict(context, pot=999)
    with pytest.raises(ValueError, match="differs from the frozen development fixture"):
        _validate_frozen_contexts(
            contexts=[mutated], protocol_path=protocol_path, fixture_path=fixture_path,
            expected_protocol_sha256=protocol_sha, expected_fixture_sha256=fixture_sha,
            expected_native_lane_binary_sha256=native_lane_sha,
            expected_source_sha256=source_sha,
            expected_native_artifacts=native_artifacts,
            action_mapping=protocol["action_mapping"],
            require_complete_development_split=False,
        )


def test_context_output_directories_allow_idempotent_retries(tmp_path: Path):
    output = tmp_path / "outputs"
    destinations = _preflight_context_output_dirs(output, ["development-a", "development-b"])
    assert set(destinations) == {"development-a", "development-b"}
    output.mkdir()
    stale = output / "development-b"
    stale.mkdir()
    (stale / "old.json").write_text("{}\n")
    retry_destinations = _preflight_context_output_dirs(
        output, ["development-a", "development-b"]
    )
    assert retry_destinations["development-b"] == stale
    with pytest.raises(ValueError, match="safe filename component"):
        _preflight_context_output_dirs(output, ["../escape"])


def frozen_single_context_call(tmp_path: Path, *, manifest_update=None, context_update=None,
                               ranges=None) -> dict:
    """Build a fully frozen, self-consistent single-context call on tiny artifacts."""
    manifest, profile = tiny_context()
    manifest.update({"stacks": [150, 150], "pot": 100, "invested": [0, 0],
                     "first_to_act": 1, "big_blind": 2})
    manifest.update(manifest_update or {})
    frozen_ranges = ("6c7c8cTc:1", "6d7d8dTd:1")
    context = {"context_id": "development-1", "split": "development",
               "hero_seat": 1, "opponent_seat": 0, "family_id": "development-board",
               "coverage_expectation": "positive", "board": "2c3d4h5s9c",
               "stack": 150, "pot": 100, "invested": [0, 0], "first_to_act": 1,
               "big_blind": 2, "range0": frozen_ranges[0], "range1": frozen_ranges[1]}
    context.update(context_update or {})

    def write(name: str, value: dict) -> tuple[Path, str]:
        path = tmp_path / name
        path.write_text(json.dumps(value, sort_keys=True) + "\n")
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    manifest_path, manifest_sha = write("tree.json", manifest)
    profile_path, profile_sha = write("profile.json", profile)
    certify = tmp_path / "certify"
    certify.write_bytes(b"certifier")
    lane = tmp_path / "lane"
    lane.write_bytes(b"lane")
    lane_sha = hashlib.sha256(lane.read_bytes()).hexdigest()
    source_dir = ROOT / "research" / "strategy_generalization"
    source_sha = {
        key: hashlib.sha256(path.read_bytes()).hexdigest()
        for key, path in (
            ("certifier_binary", certify),
            ("evaluator_source", source_dir / "development_action_profile_eval.py"),
            ("fixed_opponent_oracle_source", source_dir / "fixed_opponent_profile_eval.py"),
            ("solver_profile_rows_source", source_dir / "solver_profile_rows.py"),
            ("solver_profile_contract_source", source_dir / "solver_profiles.py"),
        )
    }
    fixture_path, fixture_sha = write("fixture.json", {"contexts": [context]})
    action_mapping = {"check": "check", "bet_50": "bet:0.5"}
    split_design = {}
    for split, rows in (("development", [context]), ("validation", []), ("final_test", [])):
        split_design[split] = {
            "context_count": len(rows), "positive_context_count": len(rows),
            "negative_control_count": 0, "independent_board_family_count": len(rows),
            "context_manifest_sha256": _canonical_json_sha256(rows),
        }
    protocol_path, protocol_sha = write("protocol.json", {
        "schema": "pe-555-prospective-economic-factorial-protocol/v3",
        "execution_status": "NOT EXECUTED", "fixture_sha256": fixture_sha,
        "native_lane_binary_sha256": lane_sha, "evaluation_source_sha256": source_sha,
        "native_artifacts": {"development-1": {
            "manifest_sha256": manifest_sha, "target_profile_sha256": profile_sha,
        }},
        "action_mapping": action_mapping, "split_design": split_design,
    })
    return {
        "context": context, "manifest_path": manifest_path,
        "target_profile_path": profile_path, "certify": certify,
        "ranges": ranges or frozen_ranges, "action_mapping": action_mapping,
        "output_dir": tmp_path / "out", "preregistration_frozen": True,
        "preregistration_sha256": protocol_sha, "fixture_sha256": fixture_sha,
        "native_lane_binary_sha256": lane_sha, "expected_source_sha256": source_sha,
        "expected_manifest_sha256": manifest_sha,
        "expected_target_profile_sha256": profile_sha,
        "frozen_protocol_path": protocol_path, "frozen_fixture_path": fixture_path,
        "native_lane_binary_path": lane,
    }


def record_certifier_calls(monkeypatch) -> list[str]:
    calls: list[str] = []

    def certificate(**kwargs):
        calls.append(kwargs["label"])
        return {"policy_value_chips": [0.0, 1.0],
                "exhaustive_oracle_max_abs_delta_chips": 0.0,
                "br_gap_chips": [0.0, 0.0], "nashconv_chips": 0.0}

    monkeypatch.setattr(fixed_opponent_profile_eval, "evaluate_candidate", certificate)
    return calls


def test_single_context_entry_point_accepts_a_matching_frozen_game(tmp_path: Path, monkeypatch):
    calls = record_certifier_calls(monkeypatch)
    result = evaluate_development_context(**frozen_single_context_call(tmp_path))
    assert calls == ["development-1-check", "development-1-bet_50"]
    assert set(result["actions"]) == {"check", "bet_50"}


@pytest.mark.parametrize("overrides, message", [
    ({"manifest_update": {"board": ["2c", "3d", "4h", "5s", "Kc"]}}, "manifest board differs"),
    ({"manifest_update": {"stacks": [150, 149]}}, "tree stacks differ"),
    ({"manifest_update": {"pot": 101}}, "tree settings differ"),
    ({"manifest_update": {"invested": [1, 0]}}, "tree settings differ"),
    ({"manifest_update": {"first_to_act": 0}}, "tree settings differ"),
    ({"manifest_update": {"big_blind": 4}}, "tree settings differ"),
    ({"ranges": ("6d7d8dTd:1", "6c7c8cTc:1")}, "seat-ordered ranges differ"),
    ({"ranges": ("6c7c8cTc:0.5", "6d7d8dTd:1")}, "seat-ordered ranges differ"),
    ({"context_update": {"action_mapping": {"check": "check", "bet_50": "bet:0.5",
                                            "bet_100": "bet:1"}}},
     "context action mapping differs"),
])
def test_single_context_entry_point_rejects_a_game_differing_from_the_fixture(
        tmp_path: Path, monkeypatch, overrides: dict, message: str):
    calls = record_certifier_calls(monkeypatch)
    arguments = frozen_single_context_call(tmp_path, **overrides)
    with pytest.raises(ValueError, match=message):
        evaluate_development_context(**arguments)
    assert calls == []
    assert not arguments["output_dir"].exists()
