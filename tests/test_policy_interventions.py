from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from policy_interventions import (
    evaluate_intervention,
    intervene_policy,
    two_intervention_interaction,
)
from solver_profiles import SolverProfileError, canonical_profile_hash


def load_fixture():
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target_argmax = json.loads((result_dir / "target-fit-made-category-argmax-profile.json").read_text())
    transfer = json.loads((result_dir / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    return manifest, target_argmax, transfer, ranges


def test_node_interventions_reproduce_root_ev_and_interaction():
    manifest, target_argmax, transfer, ranges = load_fixture()
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    target_solver = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    # Freeze seat 0 at the target solver, then compare seat-1 target argmax vs transfer.
    target = compose_one_seat_policy(target_solver, target_argmax, 1)
    ref = exhaustive_pair_policy_values(manifest, target, ranges)[1]
    node0 = evaluate_intervention(
        manifest, target, transfer, ranges, seat=1, nodes={0}, intervention_id="node-0"
    )
    node3 = evaluate_intervention(
        manifest, target, transfer, ranges, seat=1, nodes={3}, intervention_id="node-3"
    )
    both = evaluate_intervention(
        manifest, target, transfer, ranges, seat=1, nodes={0, 3}, intervention_id="nodes-0-3"
    )
    assert ref == pytest.approx(18.0257373082, abs=1e-10)
    assert node0["intervention_root_ev_chips"] == pytest.approx(17.5925397013, abs=1e-10)
    assert node3["intervention_root_ev_chips"] == pytest.approx(16.3442497284, abs=1e-10)
    assert both["intervention_root_ev_chips"] == pytest.approx(15.9110521215, abs=1e-10)
    assert two_intervention_interaction(ref, node0["intervention_root_ev_chips"],
                                        node3["intervention_root_ev_chips"],
                                        both["intervention_root_ev_chips"]) == pytest.approx(0.0, abs=1e-10)


def test_combo_and_category_interventions_are_selective_and_hashed():
    _, target, transfer, _ = load_fixture()
    changed, record = intervene_policy(
        target, transfer, seat=1, nodes={0}, combos_by_node={0: {0}},
        intervention_id="combo-zero-node-zero"
    )
    assert record["selected_nodes"] == [{"node": 0, "combos": [0]}]
    assert changed["strategy_hash"] == record["result_policy_hash"]
    categories = {0: [1, 3, 5, 7]}
    _, category_record = intervene_policy(
        target, transfer, seat=1, nodes={0}, categories_by_node=categories,
        made_categories_by_node={0: {7}}, intervention_id="category-seven-node-zero"
    )
    assert category_record["selected_nodes"] == [{"node": 0, "combos": [3]}]


def test_combo_only_selector_does_not_replace_other_nodes_and_marks_declared():
    _, target, transfer, _ = load_fixture()
    changed, record = intervene_policy(
        target, transfer, seat=1, combos_by_node={0: {0}},
        intervention_id="combo-only-node-zero"
    )
    assert record["selected_nodes"] == [{"node": 0, "combos": [0]}]
    assert changed["averaging"] == "declared"
    before = {int(row["node"]): row for row in target["decisions"]}
    after = {int(row["node"]): row for row in changed["decisions"]}
    for node in before:
        if node != 0:
            assert after[node]["probabilities"] == before[node]["probabilities"]


def test_intervention_rejects_bad_hash_coverage_and_nonacting_seat():
    _, target, transfer, _ = load_fixture()
    stale = dict(transfer, strategy_hash="sha256:" + "0" * 64)
    with pytest.raises(SolverProfileError, match="stale or invalid"):
        intervene_policy(target, stale, seat=1, nodes={0})
    with pytest.raises(SolverProfileError, match="does not target"):
        intervene_policy(target, transfer, seat=0, nodes={0})
    with pytest.raises(SolverProfileError, match="unknown node"):
        intervene_policy(target, transfer, seat=1, nodes={999})


def test_intervention_rejects_rehashed_invalid_probability_distributions():
    manifest, target, transfer, ranges = load_fixture()

    zero_mass = copy.deepcopy(transfer)
    zero_row = next(row for row in zero_mass["decisions"] if row["node"] == 0)
    zero_row["probabilities"] = [
        [0.0] * zero_mass["combo_width"]
        for _ in zero_row["action_ids"]
    ]
    zero_mass["strategy_hash"] = canonical_profile_hash(zero_mass)
    with pytest.raises(SolverProfileError, match="not normalized"):
        intervene_policy(target, zero_mass, seat=1, nodes={0})
    with pytest.raises(SolverProfileError, match="not normalized"):
        evaluate_intervention(
            manifest, target, zero_mass, ranges, seat=1, nodes={0}
        )

    out_of_bounds = copy.deepcopy(transfer)
    bad_row = next(row for row in out_of_bounds["decisions"] if row["node"] == 0)
    bad_row["probabilities"][0][0] = 1.5
    bad_row["probabilities"][1][0] = -0.5
    out_of_bounds["strategy_hash"] = canonical_profile_hash(out_of_bounds)
    with pytest.raises(SolverProfileError, match="invalid probabilities"):
        intervene_policy(target, out_of_bounds, seat=1, nodes={0})

    wrong_width = copy.deepcopy(transfer)
    width_row = next(row for row in wrong_width["decisions"] if row["node"] == 0)
    width_row["probabilities"][0].pop()
    wrong_width["strategy_hash"] = canonical_profile_hash(wrong_width)
    with pytest.raises(SolverProfileError, match="probability width differs"):
        intervene_policy(target, wrong_width, seat=1, nodes={0})


def test_evaluation_rejects_same_mass_weight_swap_and_unrelated_manifest():
    manifest, target, transfer, ranges = load_fixture()
    swapped = ("AsAhQsQh:0.5,AcAdJcTh:1,KhKc9s9c:2,7c7d5h4c:1", ranges[1])
    with pytest.raises(SolverProfileError, match="ordered weighted ranges"):
        evaluate_intervention(manifest, target, transfer, swapped,
                              seat=1, nodes={0})
    unrelated = dict(manifest, board="3d,Td,Kd,8h,Qs")
    with pytest.raises(SolverProfileError, match="board differs"):
        evaluate_intervention(unrelated, target, transfer, ranges,
                              seat=1, nodes={0})


def test_reverse_direction_labels_actual_reference_and_baseline_values():
    manifest, target, transfer, ranges = load_fixture()
    record = evaluate_intervention(
        manifest, target, transfer, ranges, seat=1, nodes={0, 3},
        direction="donor_to_reference", intervention_id="reverse-all"
    )
    assert record["baseline_policy_hash"] == transfer["strategy_hash"]
    expected_baseline = exhaustive_pair_policy_values(manifest, transfer, ranges)
    expected_reference = exhaustive_pair_policy_values(manifest, target, ranges)
    assert record["baseline_root_ev_chips"] == pytest.approx(expected_baseline[1], abs=1e-12)
    assert record["reference_root_ev_chips"] == pytest.approx(expected_reference[1], abs=1e-12)
    assert record["intervention_root_ev_chips"] == pytest.approx(expected_reference[1], abs=1e-12)


def test_string_node_keys_keep_the_combo_and_category_selection():
    _, target, transfer, _ = load_fixture()
    _, record = intervene_policy(target, transfer, seat=1, combos_by_node={"0": [0]})
    assert record["selected_nodes"] == [{"node": 0, "combos": [0]}]
    categories = {"0": [2, 5, 6, 7]}
    _, record = intervene_policy(
        target, transfer, seat=1, categories_by_node=categories,
        made_categories_by_node={"0": {7}},
    )
    assert record["selected_nodes"] == [{"node": 0, "combos": [3]}]


def test_explicit_selection_of_an_opponent_node_is_rejected():
    _, target, transfer, _ = load_fixture()
    for selection in ({"nodes": [0, 1]}, {"combos_by_node": {0: [0], 1: [0]}}):
        with pytest.raises(SolverProfileError, match="not controlled by the selected seat"):
            intervene_policy(target, transfer, seat=1, **selection)
