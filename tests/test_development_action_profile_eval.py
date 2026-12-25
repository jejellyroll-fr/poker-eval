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


def frozen_game(tmp_path: Path, context_ids=("development-1",), *, manifest_update=None,
                context_update=None, profile_update=None, protocol_update=None,
                changed_context: str | None = None, ranges=None) -> tuple[list, dict, dict]:
    """Freeze self-consistent tiny artifacts: contexts, native index and shared inputs.

    Manifest and profile updates apply to ``changed_context`` only (all contexts when
    it is None), before every digest is computed, so just the targeted guard can fail.
    """
    def write(name: str, value: dict) -> tuple[Path, str]:
        path = tmp_path / name
        path.write_text(json.dumps(value, sort_keys=True) + "\n")
        return path, hashlib.sha256(path.read_bytes()).hexdigest()

    frozen_ranges = ("6c7c8cTc:1", "6d7d8dTd:1")
    contexts, artifacts = [], {}
    for context_id in context_ids:
        manifest, profile = tiny_context()
        manifest.update({"stacks": [150, 150], "pot": 100, "invested": [0, 0],
                         "first_to_act": 1, "big_blind": 2})
        context = {"context_id": context_id, "split": "development",
                   "hero_seat": 1, "opponent_seat": 0,
                   "family_id": f"board-{context_id}", "coverage_expectation": "positive",
                   "board": "2c3d4h5s9c", "stack": 150, "pot": 100, "invested": [0, 0],
                   "first_to_act": 1, "big_blind": 2,
                   "range0": frozen_ranges[0], "range1": frozen_ranges[1]}
        if changed_context in (None, context_id):
            manifest.update(manifest_update or {})
            if profile_update:
                profile_update(profile)
        context.update(context_update or {})
        manifest_path, manifest_sha = write(f"{context_id}-tree.json", manifest)
        profile_path, profile_sha = write(f"{context_id}-profile.json", profile)
        contexts.append(context)
        artifacts[context_id] = {
            "manifest_path": manifest_path, "manifest_sha256": manifest_sha,
            "target_profile_path": profile_path, "target_profile_sha256": profile_sha,
            "ranges": ranges or frozen_ranges,
        }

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
    fixture_path, fixture_sha = write("fixture.json", {"contexts": contexts})
    action_mapping = {"check": "check", "bet_50": "bet:0.5"}
    split_design = {}
    for split, rows in (("development", contexts), ("validation", []), ("final_test", [])):
        split_design[split] = {
            "context_count": len(rows), "positive_context_count": len(rows),
            "negative_control_count": 0, "independent_board_family_count": len(rows),
            "context_manifest_sha256": _canonical_json_sha256(rows),
        }
    protocol = {
        "schema": "pe-555-prospective-economic-factorial-protocol/v3",
        "execution_status": "NOT EXECUTED", "fixture_sha256": fixture_sha,
        "native_lane_binary_sha256": lane_sha, "evaluation_source_sha256": source_sha,
        "native_artifacts": {
            context_id: {key: artifact[key]
                         for key in ("manifest_sha256", "target_profile_sha256")}
            for context_id, artifact in artifacts.items()
        },
        "action_mapping": action_mapping, "split_design": split_design,
    }
    if protocol_update:
        protocol_update(protocol)
    protocol_path, protocol_sha = write("protocol.json", protocol)
    return contexts, artifacts, {
        "certify": certify, "action_mapping": action_mapping, "output_dir": tmp_path / "out",
        "preregistration_sha256": protocol_sha, "fixture_sha256": fixture_sha,
        "native_lane_binary_sha256": lane_sha, "source_sha256": source_sha,
        "frozen_protocol_path": protocol_path, "frozen_fixture_path": fixture_path,
        "native_lane_binary_path": lane,
    }


def frozen_single_context_call(tmp_path: Path, **updates) -> dict:
    """Build a fully frozen, self-consistent single-context call on tiny artifacts."""
    contexts, artifacts, shared = frozen_game(tmp_path, **updates)
    artifact = artifacts["development-1"]
    shared["expected_source_sha256"] = shared.pop("source_sha256")
    return {
        "context": contexts[0], "manifest_path": artifact["manifest_path"],
        "target_profile_path": artifact["target_profile_path"], "ranges": artifact["ranges"],
        "expected_manifest_sha256": artifact["manifest_sha256"],
        "expected_target_profile_sha256": artifact["target_profile_sha256"],
        "preregistration_frozen": True, **shared,
    }


def frozen_batch_call(tmp_path: Path, **updates) -> dict:
    contexts, artifacts, shared = frozen_game(tmp_path, **updates)
    identity = {key: shared.pop(key) for key in (
        "action_mapping", "preregistration_sha256", "fixture_sha256",
        "native_lane_binary_sha256", "source_sha256")}
    identity["preregistration_frozen"] = True
    return {"contexts": contexts, "native_artifacts": artifacts,
            "frozen_identity": identity, **shared}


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


def assert_refused(monkeypatch, entry_point, arguments: dict, message: str) -> None:
    """The guard fires with its own message, before any certificate or output file."""
    calls = record_certifier_calls(monkeypatch)
    with pytest.raises(ValueError, match=message):
        entry_point(**arguments)
    assert calls == []
    assert not arguments["output_dir"].exists()


def _protocol(**values):
    return {"protocol_update": lambda protocol: protocol.update(values)}


def _split(split: str, key: str, value):
    return {"protocol_update": lambda protocol: protocol["split_design"][split].update(
        {key: value})}


@pytest.mark.parametrize("updates, message", [
    (_protocol(schema="pe-555-prospective-economic-factorial-protocol/v2"),
     "unsupported prospective factorial protocol schema"),
    (_protocol(execution_status="EXECUTED"), "require an unexecuted frozen protocol"),
    (_protocol(fixture_sha256="0" * 64), "does not bind the supplied fixture bytes"),
    (_protocol(native_lane_binary_sha256="0" * 64), "does not bind the native lane binary"),
    (_protocol(evaluation_source_sha256={}), "does not bind the evaluation source"),
    (_protocol(native_artifacts=None), "does not bind native tree/profile artifacts"),
    (_protocol(native_artifacts={}), "tree/profile hashes differ"),
    (_protocol(action_mapping={}), "action mapping differs from the frozen protocol"),
    (_protocol(split_design=None), "split manifests"),
    (_split("development", "context_count", 2), "development manifest differs"),
    (_split("validation", "positive_context_count", 1), "validation manifest differs"),
    (_split("validation", "negative_control_count", 1), "validation manifest differs"),
    (_split("final_test", "independent_board_family_count", 1), "final_test manifest differs"),
    (_split("final_test", "context_manifest_sha256", "0" * 64), "final_test manifest differs"),
])
@pytest.mark.parametrize("entry_point, build", [
    (evaluate_development_context, frozen_single_context_call),
    (evaluate_development_contexts, frozen_batch_call),
], ids=["single", "batch"])
def test_freeze_gate_refuses_a_protocol_that_does_not_bind_the_run(
        tmp_path: Path, monkeypatch, entry_point, build, updates, message):
    assert_refused(monkeypatch, entry_point, build(tmp_path, **updates), message)


def _rewrite(path: Path) -> None:
    path.write_bytes(path.read_bytes() + b" ")


def _set(**values):
    return lambda arguments: arguments.update(values)


@pytest.mark.parametrize("tamper, message", [
    (_set(frozen_protocol_path=None), "protocol and fixture paths are required"),
    (_set(frozen_fixture_path=None), "protocol and fixture paths are required"),
    (lambda a: _rewrite(a["frozen_protocol_path"]), "protocol bytes differ"),
    (lambda a: _rewrite(a["frozen_fixture_path"]), "fixture bytes differ"),
    (_set(preregistration_frozen=1), "requires a frozen preregistration"),
    (_set(preregistration_sha256="x"), "preregistration and fixture hashes must be SHA-256"),
    (_set(fixture_sha256="g" * 64), "preregistration and fixture hashes must be SHA-256"),
    (_set(native_lane_binary_sha256="x"), "native lane binary identity must be"),
    (_set(expected_manifest_sha256="x"), "tree and target profile identities"),
    (_set(expected_target_profile_sha256="x"), "tree and target profile identities"),
    (lambda a: _rewrite(a["manifest_path"]), "tree manifest byte hash differs"),
    (lambda a: _rewrite(a["target_profile_path"]), "target profile byte hash differs"),
    (_set(native_lane_binary_path=None), "native lane binary path is required"),
    (lambda a: _rewrite(a["native_lane_binary_path"]), "native lane binary differs"),
    (lambda a: _rewrite(a["certify"]), "source hash differs from frozen identity"),
    (lambda a: a["context"].update(seed=1), "differs from the frozen development fixture"),
    (lambda a: a["context"].update(hero_seat=2), "context hero seat is invalid"),
    (lambda a: a["context"].update(opponent_seat=1), "opponent seat is inconsistent"),
])
def test_single_context_entry_point_refuses_tampered_inputs(
        tmp_path: Path, monkeypatch, tamper, message):
    arguments = frozen_single_context_call(tmp_path)
    tamper(arguments)
    assert_refused(monkeypatch, evaluate_development_context, arguments, message)


def _identity(**values):
    return lambda arguments: arguments["frozen_identity"].update(values)


def _artifact(key: str):
    return lambda arguments: _rewrite(arguments["native_artifacts"]["development-2"][key])


@pytest.mark.parametrize("tamper, message", [
    (_identity(preregistration_frozen=False), "requires a frozen preregistration"),
    (_identity(preregistration_sha256="x"), "fixture SHA-256 identities are required"),
    (_identity(native_lane_binary_sha256="x"), "native lane binary SHA-256 identity"),
    (_set(contexts=[]), "at least one frozen development context"),
    (lambda a: a["contexts"].append(a["contexts"][0]), "unique nonempty strings"),
    (lambda a: a["contexts"][0].update(context_id=""), "unique nonempty strings"),
    (lambda a: a["native_artifacts"].pop("development-2"), "exactly cover"),
    (lambda a: a["contexts"].pop(), "exactly cover"),
    (lambda a: (a["contexts"].pop(), a["native_artifacts"].pop("development-2")),
     "differ from the frozen development fixture"),
    (lambda a: a["contexts"][1].update(seed=1), "differ from the frozen development fixture"),
    (_set(native_lane_binary_path=None), "native lane binary path is required"),
    (lambda a: _rewrite(a["native_lane_binary_path"]), "native lane binary differs"),
    (lambda a: _rewrite(a["certify"]), "source hash differs from frozen identity"),
    (_artifact("manifest_path"), "manifest hash differs for development-2"),
    (_artifact("target_profile_path"), "profile hash differs for development-2"),
])
def test_batch_entry_point_refuses_before_certifying_any_context(
        tmp_path: Path, monkeypatch, tamper, message):
    arguments = frozen_batch_call(tmp_path, context_ids=("development-1", "development-2"))
    tamper(arguments)
    assert_refused(monkeypatch, evaluate_development_contexts, arguments, message)


def _profile(**values):
    return {"profile_update": lambda profile: profile.update(values)}


@pytest.mark.parametrize("updates, message", [
    ({"manifest_update": {"tree_hash": "sha256:" + "d" * 64}}, "tree/profile identity differs"),
    (_profile(strategy_hash="sha256:" + "0" * 64), "tree/profile identity differs"),
    ({"manifest_update": {"pot": 101}}, "tree settings differ"),
])
def test_batch_preflight_checks_the_last_context_before_certifying_the_first(
        tmp_path: Path, monkeypatch, updates, message):
    arguments = frozen_batch_call(
        tmp_path, context_ids=("development-1", "development-2"),
        changed_context="development-2", **updates)
    assert_refused(monkeypatch, evaluate_development_contexts, arguments, message)


def test_batch_preflight_checks_seats_and_accepts_the_matching_game(
        tmp_path: Path, monkeypatch):
    calls = record_certifier_calls(monkeypatch)
    results = evaluate_development_contexts(**frozen_batch_call(tmp_path))
    assert [row["context_id"] for row in results] == ["development-1"]
    assert len(calls) == 2
    refused = tmp_path / "refused"
    refused.mkdir()
    assert_refused(monkeypatch, evaluate_development_contexts,
                   frozen_batch_call(refused, context_update={"opponent_seat": 1}),
                   "development context has inconsistent hero/opponent seats")


@pytest.mark.parametrize("updates, message", [
    ({"manifest_update": {"tree_hash": "sha256:" + "d" * 64}}, "bound to another tree"),
    (_profile(strategy_hash="sha256:" + "0" * 64), "target profile canonical hash differs"),
    ({"manifest_update": {"board": ["2c", "3d", "4h", "5s"]}}, "exactly five cards"),
    ({"manifest_update": {"board": ["2c", "3d", "4h", "5s", "5s"]}}, "duplicate cards"),
    ({"ranges": ("6c7c8cTc:1",)}, "seat-ordered weighted ranges are missing"),
])
def test_single_context_entry_point_refuses_inconsistent_frozen_artifacts(
        tmp_path: Path, monkeypatch, updates, message):
    assert_refused(monkeypatch, evaluate_development_context,
                   frozen_single_context_call(tmp_path, **updates), message)


def test_single_context_entry_point_requires_a_positive_certificate_budget(
        tmp_path: Path, monkeypatch):
    calls = record_certifier_calls(monkeypatch)
    arguments = frozen_single_context_call(
        tmp_path, context_update={"solver": {"certify_max_iterations": 0}})
    with pytest.raises(ValueError, match="iteration limit must be positive"):
        evaluate_development_context(**arguments)
    assert calls == []


def test_single_context_entry_point_requires_every_frozen_source_hash(
        tmp_path: Path, monkeypatch):
    arguments = frozen_single_context_call(
        tmp_path, **_protocol(evaluation_source_sha256={}))
    arguments["expected_source_sha256"] = {}
    assert_refused(monkeypatch, evaluate_development_context, arguments,
                   "all frozen source and certifier hashes are required")


@pytest.mark.parametrize("field, value, message", [
    ("tree_hash", "sha256:" + "d" * 64, "tree hash differs"),
    ("range_hashes", [], "range hashes differ"),
    ("strategy_hash", "sha256:" + "0" * 64, "canonical hash differs"),
])
def test_action_ledger_refuses_a_profile_bound_to_other_artifacts(field, value, message):
    manifest, profile = tiny_context()
    profile[field] = value
    with pytest.raises(ValueError, match=message):
        root_action_combo_ledger(manifest, profile, ("6c7c8cTc:1", "6d7d8dTd:1"),
                                 hero_seat=1, action_id="check")


def test_forced_root_profile_refuses_an_unbound_or_illegal_request():
    _, profile = tiny_context()
    with pytest.raises(ValueError, match="hero seat must be"):
        force_root_action_profile(profile, hero_seat=2, action_id="check")
    with pytest.raises(ValueError, match="root actor does not match"):
        force_root_action_profile(profile, hero_seat=0, action_id="check")
    with pytest.raises(ValueError, match="root action is not legal"):
        force_root_action_profile(profile, hero_seat=1, action_id="bet:1")
    profile["combo_width"] = 2
    with pytest.raises(ValueError, match="canonical hash differs"):
        force_root_action_profile(profile, hero_seat=1, action_id="check")


@pytest.mark.parametrize("extra, message", [
    (None, "must be an object"),
    ({"bet_50": "bet:1"}, "must include check and 0.5-pot bet"),
    ({"": "bet:1"}, "unique nonempty strings"),
    ({"again": "bet:0.5"}, "unique nonempty strings"),
    ({"raise": "raise:1"}, "must be a bet size"),
    ({"big": "bet:abc"}, "invalid fraction"),
    ({"negative": "bet:-1"}, "invalid fraction"),
])
def test_frozen_action_mapping_refuses_ambiguous_or_unknown_actions(extra, message):
    mapping = None if extra is None else {"check": "check", "bet_50": "bet:0.5", **extra}
    with pytest.raises(ValueError, match=message):
        _validate_action_mapping(mapping)


@pytest.mark.parametrize("mutate, message", [
    (lambda m, p, a: a.update(hero_seat=2), "hero seat must be"),
    (lambda m, p, a: m.update(nodes=[]), "manifest has no root node"),
    (lambda m, p, a: m["nodes"][0]["actions"].reverse(), "root action ids differ"),
    (lambda m, p, a: a.update(action_id="bet:1"), "root action is not legal"),
    (lambda m, p, a: m["nodes"][0].update(player=0), "root actor differs"),
    (lambda m, p, a: p["decisions"].pop(0), "exactly one root decision row"),
    (lambda m, p, a: p["decisions"].append(dict(p["decisions"][1])), "duplicate decision node"),
    (lambda m, p, a: p["decisions"].pop(1), "lacks opponent response node"),
    (lambda m, p, a: m["nodes"][1].update(player=1), "directly to an opponent response"),
    (lambda m, p, a: m["nodes"][1]["actions"].reverse(), "response action ids differ"),
    (lambda m, p, a: m["nodes"][4].update(terminal=False, player=1, actions=[]),
     "lacks decision node 4"),
])
def test_action_ledger_refuses_a_tree_and_profile_that_disagree(mutate, message):
    manifest, profile = tiny_context()
    arguments = {"hero_seat": 1, "action_id": "check"}
    mutate(manifest, profile, arguments)
    profile["strategy_hash"] = canonical_profile_hash(profile)
    with pytest.raises(ValueError, match=message):
        root_action_combo_ledger(manifest, profile, ("6c7c8cTc:1", "6d7d8dTd:1"), **arguments)


def test_context_output_destination_must_be_an_ordinary_directory(tmp_path: Path):
    (tmp_path / "development-a").write_text("occupied")
    with pytest.raises(ValueError, match="ordinary directories"):
        _preflight_context_output_dirs(tmp_path, ["development-a"])
