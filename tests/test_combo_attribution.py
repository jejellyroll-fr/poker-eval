from __future__ import annotations

import copy
import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from combo_attribution import (
    exact_subset_values,
    interaction_delta,
    intervene_combos,
    shapley_values,
)
from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_policy_values,
)
from solver_profiles import SolverProfileError, canonical_profile_hash


def fixture_inputs():
    result_dir = ROOT / "research" / "strategy_generalization" / "results" / "fixed-opponent-plo4-v1"
    manifest = json.loads((result_dir / "plo4-solver-two-raise-1-tree-manifest.json").read_text())
    target = json.loads((result_dir / "plo4-solver-two-raise-1-source-profile.json").read_text())
    argmax = json.loads((result_dir / "target-fit-made-category-argmax-profile.json").read_text())
    transfer = json.loads((result_dir / "v4-profile0-to-v3-profile1-certified_transfer-profile.json").read_text())
    ranges = (
        "AsAhQsQh:1,AcAdJcTh:0.5,KhKc9s9c:2,7c7d5h4c:1",
        "AcAhKcKh:1,QcQdJdJh:2,9h9d7s7h:1,5c5d4h2c:0.5",
    )
    return manifest, target, argmax, transfer, ranges


def test_target_seat_one_node_combo_economic_attribution():
    manifest, target, argmax, transfer, ranges = fixture_inputs()
    baseline = compose_one_seat_policy(target, argmax, 1)
    candidate = compose_one_seat_policy(target, transfer, 1)
    values = exact_subset_values(
        manifest, baseline, candidate, 1,
        {"node0": [0], "node3": [3]}, ranges,
    )
    assert values[frozenset()][1] == pytest.approx(18.0257373082, abs=1e-10)
    assert values[frozenset({"node0"})][1] == pytest.approx(17.5925397013, abs=1e-10)
    assert values[frozenset({"node3"})][1] == pytest.approx(16.3442497284, abs=1e-10)
    assert values[frozenset({"node0", "node3"})][1] == pytest.approx(15.9110521215, abs=1e-10)
    assert interaction_delta(values, "node0", "node3", seat=1) == pytest.approx(0.0, abs=1e-10)
    shapley = shapley_values(values, seat=1)
    assert sum(shapley.values()) == pytest.approx(
        values[frozenset({"node0", "node3"})][1] - values[frozenset()][1], abs=1e-10
    )
    assert shapley == pytest.approx({"node0": -0.4331976069, "node3": -1.6814875798}, abs=1e-10)
    artifact = json.loads((ROOT / "research" / "strategy_generalization" / "results" /
                           "fixed-opponent-plo4-v1" / "combo-attribution-v1.json").read_text())
    assert artifact["tree_hash"] == manifest["tree_hash"]
    assert artifact["target_policy_hash"] == baseline["strategy_hash"]
    assert artifact["transferred_policy_hash"] == candidate["strategy_hash"]
    assert artifact["root_ev_by_subset_seat1"]["both"] == pytest.approx(
        values[frozenset({"node0", "node3"})][1], abs=1e-12
    )
    assert artifact["shapley_economic_loss_chips"] == pytest.approx(
        {"node0": 0.4331976069, "node3": 1.6814875798}, abs=1e-10
    )
    decision_changes = {row["combo"]: row for row in artifact["observed_decision_changes"]}
    assert decision_changes["AcAhKcKh"]["target_fit_action"] == "check"
    assert decision_changes["AcAhKcKh"]["transfer_action"] == "bet:0.5"
    assert decision_changes["5c5d4h2c"]["target_fit_action"] == "fold"
    assert decision_changes["5c5d4h2c"]["transfer_action"] == "call"
    assert decision_changes["9h9d7s7h"]["target_fit_action"] == "fold"
    assert decision_changes["9h9d7s7h"]["transfer_action"] == "call"
    assert "does not separate blocker removal" in artifact["causal_limit"]

    nodes = {row["node"]: row for row in baseline["decisions"]}
    source = {row["node"]: row for row in candidate["decisions"]}
    assert nodes[0]["path"] == "r" and nodes[0]["player"] == 1
    assert nodes[3]["path"] == "r/check/bet:0.5" and nodes[3]["player"] == 1
    # Export combo columns are canonicalized as 5c5d4h2c, QcQdJdJh,
    # AcAhKcKh, 9h9d7s7h after weighted-range parsing.
    assert nodes[0]["action_ids"][max(range(3), key=lambda a: nodes[0]["probabilities"][a][2])] == "check"
    assert source[0]["action_ids"][max(range(3), key=lambda a: source[0]["probabilities"][a][2])] == "bet:0.5"
    assert nodes[3]["action_ids"][max(range(4), key=lambda a: nodes[3]["probabilities"][a][0])] == "fold"
    assert source[3]["action_ids"][max(range(4), key=lambda a: source[3]["probabilities"][a][0])] == "call"
    assert nodes[3]["action_ids"][max(range(4), key=lambda a: nodes[3]["probabilities"][a][3])] == "fold"
    assert source[3]["action_ids"][max(range(4), key=lambda a: source[3]["probabilities"][a][3])] == "call"
    assert nodes[3]["action_ids"][max(range(4), key=lambda a: nodes[3]["probabilities"][a][2])] == "raise:0.5"
    assert source[3]["action_ids"][max(range(4), key=lambda a: source[3]["probabilities"][a][2])] == "raise:0.5"

    combo_interventions = {
        "AcAhKcKh": {0: [2]},
        "5c5d4h2c": {3: [0]},
        "9h9d7s7h": {3: [3]},
    }
    expected_losses = {
        "AcAhKcKh": 0.4331976069,
        "5c5d4h2c": 0.9283462773,
        "9h9d7s7h": 0.7531413024,
    }
    base_value = values[frozenset()][1]
    for name, selections in combo_interventions.items():
        changed = intervene_combos(baseline, candidate, 1, selections)
        value = exhaustive_pair_policy_values(manifest, changed, ranges)[1]
        assert base_value - value == pytest.approx(expected_losses[name], abs=1e-10)


def test_reach_dependent_intervention_can_have_nonzero_interaction():
    manifest, target, _, _, ranges = fixture_inputs()
    baseline = compose_one_seat_policy(target, target, 1)
    candidate = copy.deepcopy(baseline)
    for row in candidate["decisions"]:
        if row["node"] == 0:
            row["probabilities"] = [[0.0] * 4, [1.0] * 4, [0.0] * 4]
        elif row["node"] == 3:
            row["probabilities"] = [[1.0] * 4, [0.0] * 4, [0.0] * 4, [0.0] * 4]
    candidate["strategy_hash"] = canonical_profile_hash(candidate)
    values = exact_subset_values(
        manifest, baseline, candidate, 1,
        {"root": [0], "downstream": [3]}, ranges,
    )
    interaction = interaction_delta(values, "root", "downstream", seat=1)
    assert abs(interaction) > 0.1
    # The root intervention bypasses node 3, so adding its intervention changes nothing.
    assert values[frozenset({"root"})] == pytest.approx(values[frozenset({"root", "downstream"})])


def test_intervention_rejects_stale_hash_and_nonfinite_probability():
    _, target, argmax, _, _ = fixture_inputs()
    baseline = compose_one_seat_policy(target, argmax, 1)
    stale = copy.deepcopy(baseline)
    stale["strategy_hash"] = "sha256:" + "0" * 64
    with pytest.raises(SolverProfileError, match="strategy hash is stale"):
        intervene_combos(baseline, stale, 1, {0: [0]})
    invalid = copy.deepcopy(baseline)
    invalid["decisions"][0]["probabilities"][0][0] = math.nan
    with pytest.raises(SolverProfileError, match="non-finite"):
        intervene_combos(baseline, invalid, 1, {0: [0]})


def test_subset_values_require_the_policy_context():
    manifest, target, argmax, _, ranges = fixture_inputs()
    baseline = compose_one_seat_policy(target, argmax, 1)
    groups = {"node0": [0]}
    heavier = (ranges[0], ranges[1].replace("AcAhKcKh:1", "AcAhKcKh:100"))
    with pytest.raises(SolverProfileError, match="weighted ranges differ"):
        exact_subset_values(manifest, baseline, baseline, 1, groups, heavier)
    foreign = {**manifest, "tree_hash": "sha256:" + "0" * 64}
    with pytest.raises(SolverProfileError, match="manifest tree differs"):
        exact_subset_values(foreign, baseline, baseline, 1, groups, ranges)


def test_duplicate_decision_rows_and_non_finite_subsets_are_rejected():
    _, target, argmax, _, _ = fixture_inputs()
    baseline = compose_one_seat_policy(target, argmax, 1)
    repeated = copy.deepcopy(baseline)
    repeated["decisions"].append(copy.deepcopy(repeated["decisions"][0]))
    repeated["strategy_hash"] = canonical_profile_hash(repeated)
    with pytest.raises(SolverProfileError, match="repeats a decision node"):
        intervene_combos(baseline, repeated, 1, {0: [0]})
    with pytest.raises(SolverProfileError, match="non-finite"):
        shapley_values({frozenset(): (0.0, 0.0), frozenset({"a"}): (0.0, math.nan)}, seat=1)
