import csv
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

from certify_hybrid_policy_discovery import _write_summary_files
from hybrid_policy_discovery import (
    INTERVENTIONS,
    build_hybrid_candidates,
    build_report,
    evaluate_hybrid_matrix,
)
from opponent_robustness import load_fixture
from solver_profile_rows import parse_weighted_range
from solver_profiles import SolverProfileError


def test_hybrid_candidates_are_complete_hash_bound_and_cover_all_subsets():
    _manifest, target, _mixed, argmax, transfer, ranges = load_fixture(ROOT)
    hands = parse_weighted_range(ranges[1], "range1")
    candidates, provenance = build_hybrid_candidates(
        target, argmax, transfer, ["".join(row["cards"]) for row in hands]
    )

    assert set(candidates) == {"none", "A", "B", "C", "AB", "AC", "BC", "ABC"}
    assert set(provenance) == set(candidates)
    assert len({profile["strategy_hash"] for profile in candidates.values()}) == len(candidates)
    for subset, profile in candidates.items():
        assert profile["strategy_hash"] == provenance[subset]["result_policy_hash"]
        for row in profile["decisions"]:
            assert len(row["probabilities"]) == len(row["action_ids"])
            for combo in range(profile["combo_width"]):
                values = [action[combo] for action in row["probabilities"]]
                assert all(0 <= value <= 1 for value in values)
                assert sum(values) == pytest.approx(1.0, abs=1e-9)


def test_hybrid_cells_match_declared_order_and_reject_swapped_ranges():
    manifest, target, _mixed, argmax, transfer, ranges = load_fixture(ROOT)
    hands = parse_weighted_range(ranges[1], "range1")
    ordered = ["".join(row["cards"]) for row in hands]
    build_hybrid_candidates(target, argmax, transfer, ordered)
    swapped = ordered.copy()
    swapped[2], swapped[3] = swapped[3], swapped[2]
    with pytest.raises(SolverProfileError, match="ordered combo identity"):
        build_hybrid_candidates(target, argmax, transfer, swapped)
    candidates, _ = build_hybrid_candidates(target, argmax, transfer, ordered)
    report = json.loads(
        (ROOT / "research/strategy_generalization/results/opponent-robustness-v1.json")
        .read_text()
    )
    with pytest.raises(SolverProfileError, match="frozen ordered fixture ranges"):
        evaluate_hybrid_matrix(
            manifest, candidates, report["opponent_model_policy_documents"],
            (ranges[1], ranges[0]),
        )


def test_historical_eight_model_matrix_and_original_controls_recompute():
    report = build_report(ROOT)
    matrix = report["candidate_ev_by_model_chips"]
    assert len(report["model_set"]) == 8
    assert set(matrix) == {
        "none", "A", "B", "C", "AB", "AC", "BC", "ABC",
        "target_solver", "target_category_argmax", "certified_transfer",
    }
    assert all(len(matrix[candidate]) == 8 for candidate in matrix)
    deltas = report["delta_vs_argmax_chips"]
    assert deltas == report["absolute_delta_vs_argmax_chips"]
    for candidate, models in matrix.items():
        for model, ev in models.items():
            assert deltas[candidate][model] == pytest.approx(
                ev - matrix["target_category_argmax"][model], abs=1e-12
            )
    assert deltas["target_solver"]["target_solver_seat0"] == pytest.approx(
        -8.711897919231683, abs=1e-12
    )
    assert deltas["certified_transfer"]["target_solver_seat0"] == pytest.approx(
        -2.114685186667371, abs=1e-12
    )
    candidate_ids = tuple(matrix)
    expected_dominance = set()
    for left in candidate_ids:
        for right in candidate_ids:
            if left == right:
                continue
            differences = {model: matrix[left][model] - matrix[right][model]
                           for model in report["model_set"]}
            if all(value >= -1e-10 for value in differences.values()):
                expected_dominance.add((
                    left, right,
                    tuple(model for model, value in differences.items() if value > 1e-10),
                ))
    actual_dominance = {
        (row["dominant"], row["dominated"], tuple(row["strict_models"]))
        for row in report["weak_dominance"]
    }
    assert len(candidate_ids) == 11
    assert actual_dominance == expected_dominance
    assert report["weak_dominance"]
    assert all(row["result_policy_hash"] == row["full_policy_document"]["strategy_hash"]
               for row in report["intervention_provenance"].values())


def test_summary_outputs_use_recomputed_signed_deltas(tmp_path):
    report = build_report(ROOT)
    report["native_certificates"] = {"certificates": [],
                                     "native_certificate_count": 0,
                                     "max_abs_python_vs_native_root_delta_chips": 0.0}
    _write_summary_files(report, tmp_path)
    with (tmp_path / "hybrid-policy-ev-matrix.csv").open(encoding="utf-8") as handle:
        rows = {(row["candidate"], row["opponent_model"]): row
                for row in csv.DictReader(handle)}
    assert float(rows[("target_solver", "target_solver_seat0")]
                 ["delta_vs_argmax_chips"]) == pytest.approx(-8.711897919231683)
    assert "target_solver" in (tmp_path / "hybrid-policy-ev-matrix.md").read_text()
    svg = (tmp_path / "hybrid-policy-ev-delta.svg").read_text()
    assert "target_solver" in svg
    assert "-8.7119" in svg


def test_intervention_coordinates_are_unique_and_retain_ordered_hand_ids():
    assert {row["hand"] for row in INTERVENTIONS.values()} == {
        "AcAhKcKh", "5c5d4h2c", "9h9d7s7h"
    }
    assert {(row["node"], row["combo"]) for row in INTERVENTIONS.values()} == {
        (0, 2), (3, 0), (3, 3)
    }
    assert {key: (row["from_action"], row["to_action"])
            for key, row in INTERVENTIONS.items()} == {
        "A": ("check", "bet:0.5"),
        "B": ("fold", "call"),
        "C": ("fold", "call"),
    }
