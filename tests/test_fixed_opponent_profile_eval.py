from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import solver_profile_rows as rows_export
from fixed_opponent_profile_eval import (
    build_target_fit_argmax_policy,
    compose_one_seat_policy,
    exhaustive_pair_best_response_details,
    exhaustive_pair_best_response_values,
    exhaustive_pair_policy_values,
    validate_target_row_profile_context,
)
from policy_artifacts import persist_policy_artifacts
from solver_profiles import SolverProfileError, canonical_profile_hash


def profile(prob0: list[list[float]], prob1: list[list[float]]) -> dict:
    result = {
        "schema": "pe-plo4-frozen-strategy/v1",
        "game": "plo4_river_tree",
        "tree_hash": "sha256:" + "a" * 64,
        "range_hashes": ["sha256:" + "b" * 64, "sha256:" + "c" * 64],
        "board": ["2c", "3d", "4h", "5s", "9c"],
        "combo_width": 2,
        "averaging": "declared",
        "quantization": "float64",
        "decisions": [
            {"node": 0, "path": "r", "player": 0,
             "action_ids": ["check", "bet"], "probabilities": prob0},
            {"node": 1, "path": "r/check", "player": 1,
             "action_ids": ["fold", "call"], "probabilities": prob1},
        ],
    }
    result["strategy_hash"] = canonical_profile_hash(result)
    return result


def test_composition_changes_only_target_seat_and_rehashes():
    target = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    composed = compose_one_seat_policy(target, candidate, 0)
    assert composed["decisions"][0]["probabilities"] == candidate["decisions"][0]["probabilities"]
    assert composed["decisions"][1]["probabilities"] == target["decisions"][1]["probabilities"]
    assert composed["strategy_hash"] == canonical_profile_hash(composed)
    assert composed["strategy_hash"] != target["strategy_hash"]


def test_composition_rejects_missing_nodes_and_action_mismatch():
    target = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    candidate["decisions"].pop()
    with pytest.raises(SolverProfileError, match="coverage"):
        compose_one_seat_policy(target, candidate, 0)
    candidate = profile([[0.1, 0.9], [0.9, 0.1]], [[0.2, 0.8], [0.8, 0.2]])
    candidate["decisions"][0]["action_ids"].reverse()
    with pytest.raises(SolverProfileError, match="semantics"):
        compose_one_seat_policy(target, candidate, 0)


def test_artifact_index_hashes_manifest_and_each_profile(tmp_path: Path):
    tree_hash = "sha256:" + "a" * 64
    ranges = ["sha256:" + "b" * 64, "sha256:" + "c" * 64]
    manifest = {"tree_hash": tree_hash, "ranges": [{"hash": value} for value in ranges]}
    source = profile([[0.75, 0.25], [0.25, 0.75]], [[0.6, 0.4], [0.4, 0.6]])
    index = persist_policy_artifacts(tmp_path, "tiny", manifest=manifest,
                                     profiles={"source": source})
    assert index["tree_hash"] == tree_hash
    for entry in index["files"]:
        payload = (tmp_path / entry["path"]).read_bytes()
        assert hashlib.sha256(payload).hexdigest() == entry["sha256"]
    altered = dict(source, tree_hash="sha256:" + "d" * 64)
    with pytest.raises(ValueError, match="provenance"):
        persist_policy_artifacts(tmp_path, "bad", manifest=manifest,
                                 profiles={"source": altered})


def test_checked_in_fixed_opponent_values_match_pair_oracle():
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    report = json.loads((result_dir / "fixed-opponent-root-ev-plo4-v2.json").read_text())
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    fitted = json.loads((result_dir / "plo4-solver-two-raise-1-fitted-profile.json").read_text())
    target_argmax = json.loads((result_dir / "target-fit-made-category-argmax-profile.json").read_text())
    identity = json.loads((result_dir / "v4-profile0-to-v3-profile1-identity-identity_source_row_argmax-profile.json").read_text())
    certified = json.loads((result_dir / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    ranges = tuple(report["ranges"])
    assert len(report["results"]) == 10
    assert report["tree_hash"] == manifest["tree_hash"]
    candidates = {
        "target_solver": target,
        "target_fit": fitted,
        "target_fit_made_category_argmax": target_argmax,
        "identity_source_row_argmax": identity,
        "certified_source_row_argmax": certified,
    }
    for result in report["results"]:
        label = result["label"].rsplit("-seat", 1)[0].replace("-", "_")
        composed = compose_one_seat_policy(target, candidates[label], result["target_seat"])
        oracle = exhaustive_pair_policy_values(manifest, composed, ranges)
        assert oracle == pytest.approx(result["policy_value_chips"], abs=1e-10)
        assert result["exhaustive_oracle_max_abs_delta_chips"] <= 1e-10
    for index_path in result_dir.glob("*artifact-index.json"):
        index = json.loads(index_path.read_text())
        assert index["tree_hash"] == manifest["tree_hash"]
        for entry in index["files"]:
            payload = (result_dir / entry["path"]).read_bytes()
            assert hashlib.sha256(payload).hexdigest() == entry["sha256"]


def test_target_fit_argmax_is_a_matched_complete_policy_control():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    report = json.loads((strategy_dir / "results" / "solver-profile-rows-plo4-v3.json").read_text())
    target_rows = next(profile for profile in report["profiles"]
                       if profile["profile_id"] == "plo4-solver-two-raise-1")
    validate_target_row_profile_context(
        target, target_rows, manifest, expected_profile_id="plo4-solver-two-raise-1"
    )
    candidate = build_target_fit_argmax_policy(target, target_rows)
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    values = []
    for seat in (0, 1):
        composed = compose_one_seat_policy(target, candidate, seat)
        values.append(exhaustive_pair_policy_values(manifest, composed, ranges)[seat])
        assert composed["strategy_hash"] == canonical_profile_hash(composed)
        assert all(len(vector) == target["combo_width"]
                   for decision in candidate["decisions"]
                   for vector in decision["probabilities"])
    assert values == pytest.approx([45.95307910992665, 18.025737308209386], abs=1e-10)


def test_five_complete_policy_br_values_match_independent_oracle():
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    report = json.loads((result_dir / "five-complete-profile-certificates-v1.json").read_text())
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    paths = {
        "target_solver": "plo4-solver-two-raise-1-source-profile.json",
        "target_fit_mixed": "plo4-solver-two-raise-1-fitted-profile.json",
        "target_fit_category_argmax": "target-fit-made-category-argmax-profile.json",
        "identity_transfer": "v4-profile0-to-v3-profile1-identity-identity_source_row_argmax-profile.json",
        "certified_transfer": "v4-profile0-to-v3-profile1-certified_transfer-profile.json",
    }
    expected_nashconv = {
        "target_solver": 11.978816418136029,
        "target_fit_mixed": 14.220117177994425,
        "target_fit_category_argmax": 25.611940298507463,
        "identity_transfer": 33.373134328358205,
        "certified_transfer": 33.373134328358205,
    }
    for label, filename in paths.items():
        profile = json.loads((result_dir / filename).read_text())
        values = exhaustive_pair_policy_values(manifest, profile, ranges)
        br = exhaustive_pair_best_response_values(manifest, profile, ranges)
        recorded = report["results"][label]
        assert values == pytest.approx(recorded["policy_value_chips"], abs=1e-10)
        assert br == pytest.approx(recorded["best_response_value_chips"], abs=1e-10)
        assert sum(br[i] - values[i] for i in (0, 1)) == pytest.approx(
            recorded["nashconv_chips"], abs=1e-10
        )
        assert recorded["nashconv_chips"] == pytest.approx(expected_nashconv[label], abs=1e-10)


def test_canonical_transfer_regeneration_matches_five_profile_certificate():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    transfer = json.loads((strategy_dir / "results" /
                           "solver-complete-policy-transfer-canonical-v2.json").read_text())
    certificates = json.loads((result_dir / "five-complete-profile-certificates-v1.json").read_text())
    regenerated = next(
        experiment for experiment in transfer["experiments"]
        if experiment["experiment_id"] == "v4-profile0-to-v3-profile1"
    )
    expected = certificates["results"]["certified_transfer"]
    profile = regenerated["transferred_profile"]
    assert regenerated["status"] == "supported"
    assert profile["strategy_hash"] == expected["policy_hash"]
    assert profile["certificate"]["nashconv_chips"] == pytest.approx(
        expected["nashconv_chips"], abs=1e-12
    )
    assert profile["certificate"]["verdict"] == "certified"


def test_fixed_opponent_markdown_tracks_checked_in_artifacts():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    root_report = json.loads((result_dir / "fixed-opponent-root-ev-plo4-v2.json").read_text())
    certificates = json.loads((result_dir / "five-complete-profile-certificates-v1.json").read_text())
    canonical = json.loads((strategy_dir / "results" /
                            "solver-complete-policy-transfer-canonical-v2.json").read_text())
    markdown = (strategy_dir / "fixed-opponent-root-ev.md").read_text()
    assert len(root_report["results"]) == 10
    for result in root_report["results"]:
        value = result["policy_value_chips"][result["target_seat"]]
        assert f"{value:.8f}" in markdown
    for result in certificates["results"].values():
        assert f"{result['nashconv_chips']:.8f}" in markdown
    certified = certificates["results"]["certified_transfer"]
    transfer = next(
        experiment for experiment in canonical["experiments"]
        if experiment["experiment_id"] == "v4-profile0-to-v3-profile1"
    )
    assert transfer["transferred_profile"]["strategy_hash"] == certified["policy_hash"]
    assert certified["policy_hash"] in markdown


def test_target_argmax_matches_fixed_opponent_br_on_reachable_decisions():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    candidate = json.loads((result_dir / "target-fit-made-category-argmax-profile.json").read_text())
    ranges_text = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    ranges = [rows_export.parse_weighted_range(ranges_text[seat], f"range{seat}")
              for seat in (0, 1)]
    joint_mass = sum(
        hand0["weight"] * hand1["weight"]
        for hand0 in ranges[0] for hand1 in ranges[1]
        if not (hand0["mask"] & hand1["mask"])
    )
    mismatch_summary = []
    for hero in (0, 1):
        composed = compose_one_seat_policy(target, candidate, hero)
        _, response_actions = exhaustive_pair_best_response_details(
            manifest, composed, ranges_text
        )
        reach = rows_export._forward_reach(manifest, composed, ranges)
        mismatches = []
        for decision in composed["decisions"]:
            if decision["player"] != hero:
                continue
            node_id = decision["node"]
            for hero_combo in range(target["combo_width"]):
                action = max(
                    range(len(decision["action_ids"])),
                    key=lambda index: (decision["probabilities"][index][hero_combo], -index),
                )
                best_action = response_actions[hero][node_id][hero_combo]
                if action == best_action:
                    continue
                joint_reach = 0.0
                for opponent_combo, opponent_hand in enumerate(ranges[1 - hero]):
                    hero_hand = ranges[hero][hero_combo]
                    if hero_hand["mask"] & opponent_hand["mask"]:
                        continue
                    combo0, combo1 = ((hero_combo, opponent_combo) if hero == 0
                                      else (opponent_combo, hero_combo))
                    joint_reach += (
                        ranges[0][combo0]["weight"] * reach[node_id][0][combo0] *
                        ranges[1][combo1]["weight"] * reach[node_id][1][combo1] /
                        joint_mass
                    )
                mismatches.append((node_id, hero_combo, joint_reach))
        mismatch_summary.append(mismatches)
    assert [(node, combo) for node, combo, _ in mismatch_summary[0]] == [
        (6, 1), (6, 3), (21, 1), (21, 3)
    ]
    assert all(mass == pytest.approx(0.0, abs=1e-15)
               for _, _, mass in mismatch_summary[0])
    assert mismatch_summary[1] == []


def test_target_rows_from_other_board_and_ranges_are_rejected():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    wrong_report = json.loads((strategy_dir / "results" / "solver-profile-rows-plo4-v4.json").read_text())
    wrong_rows = next(profile for profile in wrong_report["profiles"]
                      if profile["profile_id"] == "plo4-solver-flush-quads-0")
    with pytest.raises(SolverProfileError, match="tree hashes differ"):
        validate_target_row_profile_context(
            target, wrong_rows, manifest, expected_profile_id="plo4-solver-flush-quads-0"
        )


def test_target_fit_argmax_rejects_incomplete_category_ev_rows():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    result_dir = strategy_dir / "results" / "fixed-opponent-plo4-v1"
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    report = json.loads((strategy_dir / "results" / "solver-profile-rows-plo4-v3.json").read_text())
    target_rows = next(profile for profile in report["profiles"]
                       if profile["profile_id"] == "plo4-solver-two-raise-1")
    corrupted = json.loads(json.dumps(target_rows))
    corrupted["nodes"][0]["rows"][0]["conditional_action_ev"][0] = None
    with pytest.raises(SolverProfileError, match="invalid conditional EVs"):
        build_target_fit_argmax_policy(target, corrupted)
