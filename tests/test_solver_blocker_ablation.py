from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

from solver_blocker_ablation import (
    evaluate_four_arms,
    load_declared_fixture,
    write_immutable,
)


def test_four_arm_proxy_reproduces_root_values_and_reports_missing_population_model():
    target, rows, manifest, ranges = load_declared_fixture(ROOT)
    report = evaluate_four_arms(
        target, rows, manifest, ranges,
        profile_id="plo4-solver-two-raise-1", seat=1,
    )
    arms = report["arms"]
    assert arms["frozen_solver_reference"]["target_seat_ev_chips"] == pytest.approx(
        9.3138393889777, abs=1e-10
    )
    assert arms["blocker_blind_category_heuristic"]["target_seat_ev_chips"] == pytest.approx(
        18.0257373082094, abs=1e-10
    )
    assert report["scope"]["population_aware_arm_status"] == "UNSUPPORTED_NO_POPULATION_MODEL"
    assert arms["blocker_blind_category_heuristic"]["policy_hash"] == \
        arms["nuts_blocker_only_heuristic"]["policy_hash"] == \
        arms["full_conditional_combo_heuristic"]["policy_hash"]
    assert arms["frozen_solver_reference"]["relative_ev_delta_vs_blocker_blind_chips"] == \
        pytest.approx(-8.7118979192, abs=1e-10)
    assert report["policy_equivalence_groups"] == [[
        "blocker_blind_category_heuristic", "full_conditional_combo_heuristic",
        "nuts_blocker_only_heuristic",
    ]]
    assert all(arms[name]["relative_ev_delta_vs_blocker_blind_chips"] == 0.0
               for name in report["policy_equivalence_groups"][0])


def test_report_publication_is_idempotent_and_refuses_overwrite(tmp_path: Path):
    path = tmp_path / "blocker-report.json"
    write_immutable(path, b"one\n")
    write_immutable(path, b"one\n")
    with pytest.raises(FileExistsError, match="refusing to replace"):
        write_immutable(path, b"two\n")
