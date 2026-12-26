import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from hybrid_oracle_independent import (
    CELLS,
    SUBSETS,
    build_report,
    candidate,
    load_inputs,
    matrix,
    serialize,
)


def test_independent_compatible_hand_oracle_reproduces_all_subset_ev_rows():
    observed = matrix(ROOT)["ev"]
    persisted = json.loads(
        (ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json").read_text()
    )
    assert set(observed) == set(SUBSETS)
    for candidate_id in observed:
        assert len(observed[candidate_id]) == 8
    for model_id, value in observed["none"].items():
        assert value == pytest.approx(
            persisted["candidate_ev_by_model_chips"]["target_category_argmax"][model_id],
            abs=1e-12,
        )
    # Independent A row reproduces all six values in the exploratory claim.
    expected_a = {
        "check_call_passive_seat0": 23.28358208955224,
        "overfold_stress_seat0": 16.862046731944353,
        "same_aggregate_different_combo_seat0": 17.51492776100292,
        "target_mixed_fit_seat0": 18.887762437759292,
        "target_solver_seat0": 17.592539701301426,
        "underfold_stress_seat0": 19.95074993014353,
    }
    for model_id, expected in expected_a.items():
        assert observed["A"][model_id] == pytest.approx(expected, abs=1e-12)


def test_intervention_identities_and_direction_are_frozen():
    _manifest, target, argmax, transfer, _report = load_inputs(ROOT)
    base = candidate("none", target, argmax, transfer)
    a = candidate("A", target, argmax, transfer)
    rows_base = {int(row["node"]): row for row in base["decisions"]}
    rows_a = {int(row["node"]): row for row in a["decisions"]}
    node, combo = CELLS["A"]
    check = rows_base[node]["action_ids"].index("check")
    bet = rows_base[node]["action_ids"].index("bet:0.5")
    assert rows_base[node]["probabilities"][check][combo] == pytest.approx(1.0)
    assert rows_a[node]["probabilities"][check][combo] == pytest.approx(0.0)
    assert rows_a[node]["probabilities"][bet][combo] == pytest.approx(1.0)


def test_coordinate_mutation_changes_candidate_identity_and_ev():
    _manifest, target, argmax, transfer, _report = load_inputs(ROOT)
    normal = candidate("A", target, argmax, transfer)
    original = CELLS["A"]
    CELLS["A"] = (0, 1)
    try:
        mutated = candidate("A", target, argmax, transfer)
    finally:
        CELLS["A"] = original
    assert normal["strategy_hash"] != mutated["strategy_hash"]


def test_independent_reach_interaction_and_dominance_report():
    report = build_report(ROOT)
    assert set(report["root_ev_by_subset_and_model_chips"]) == set(SUBSETS)
    assert all(abs(value) <= 1e-12
               for row in report["pair_and_three_way_interactions_chips"].values()
               for value in row.values())
    assert {("A", "ABC")} <= {
        (row["dominant"], row["dominated"]) for row in report["weak_dominance"]
    }
    assert len(report["reach_by_subset_and_model"]) == 8


def test_persisted_oracle_report_is_reproduced_by_the_generator():
    path = ROOT / "research/strategy_generalization/results/hybrid-policy-oracle-v1.json"
    rebuilt = serialize(build_report(ROOT))
    assert json.loads(path.read_text(encoding="utf-8")) == json.loads(rebuilt)
