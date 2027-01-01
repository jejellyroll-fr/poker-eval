"""Wave 3 regressions for the fail-closed economic safety contract."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MODULE = ROOT / "research/strategy_generalization/safety_constrained_economics.py"
sys.path.insert(0, str(MODULE.parent))
from safety_constrained_economics import optimize


def matrix():
    return {
        "candidate_ev_by_model_chips": {
            "reference": {"solver": 0.0, "passive": 0.0},
            "risky": {"solver": 10.0, "passive": -4.0},
        },
        "intervention_count": {"reference": 0, "risky": 5},
        "coverage": {"reference": 1.0, "risky": 0.0},
    }


def run(safety, report=None, prior=None, **kwargs):
    return optimize(
        matrix() if report is None else report,
        nominal_prior={"solver": 1.0, "passive": 0.0} if prior is None else prior,
        reference_candidate="reference", safety=safety, **kwargs,
    )


@pytest.mark.parametrize("safety", [
    {"max_intervention": 0}, {"MAX_INTERVENTIONS": 0},
    {"max_interventions": True}, {"max_interventions": "0"},
    {"max_interventions": -1}, {"max_complexity": float("inf")},
    {"max_regret_chips": float("nan")}, {"max_regret_chips": -1},
    {"minimum_coverage": -0.1}, {"minimum_coverage": 1.1},
    {"minimum_coverage": False}, {"min_frozen_solver_ev_chips": 0},
    {"frozen_solver_model_id": "missing"},
    {"frozen_solver_model_id": None},
    {"frozen_solver_model_id": "solver", "min_frozen_solver_ev_chips": True},
    {"max_downside_vs_reference_by_model_chips": None},
    {"max_downside_vs_reference_by_model_chips": {"solver": -1}},
    {"max_downside_vs_reference_by_model_chips": {"missing": 0}},
    {"minimum_ev_by_model_chips": []},
    {"minimum_ev_by_model_chips": {"solver": float("inf")}},
    {"minimum_ev_by_model_chips": {"missing": 0}},
    {"max_complexity": 0, "max_interventions": 1},
    None, [], "max_interventions",
])
def test_invalid_safety_is_rejected(safety):
    with pytest.raises((TypeError, ValueError)):
        run(safety)


@pytest.mark.parametrize(("safety", "name"), [
    ({"max_interventions": 0}, "max_interventions"),
    ({"max_complexity": 0}, "max_complexity"),
    ({"minimum_coverage": 1}, "minimum_coverage"),
    ({"max_regret_chips": 4}, "max_regret/solver"),
    ({"min_frozen_solver_ev_chips": 0, "frozen_solver_model_id": "solver"},
     "min_frozen_solver_ev"),
    ({"max_downside_vs_reference_by_model_chips": {"passive": 0}}, "max_downside/passive"),
    ({"minimum_ev_by_model_chips": {"passive": 0}}, "minimum_ev/passive"),
])
def test_each_constraint_is_traced_and_honored(safety, name):
    result = run(safety)
    assert result["status"] == "FEASIBLE"
    assert name in result["constraints_applied"]
    rows = {r["constraint"]: r for r in result["constraint_slack"]}
    assert name in rows
    assert all(r["slack"] >= -1e-9 for r in rows.values())


def test_typo_cannot_disable_intervention_cap():
    correct = run({"max_interventions": 0})
    assert correct["candidate_weights"]["risky"] == pytest.approx(0)
    with pytest.raises(ValueError, match="unknown safety keys"):
        run({"max_intervention": 0})


@pytest.mark.parametrize("value", [True, None, "1", float("nan"), float("inf"), -0.1, 1.1, {}, {"complete": 1}])
def test_malformed_coverage_is_rejected(value):
    report = matrix()
    report["coverage"]["risky"] = value
    with pytest.raises((TypeError, ValueError)):
        run({"minimum_coverage": 1}, report)


def test_empty_region_is_infeasible_without_a_policy():
    result = run({"minimum_ev_by_model_chips": {"solver": 11}})
    assert result["status"] == "INFEASIBLE"
    assert "candidate_weights" not in result


@pytest.mark.parametrize("candidate", ["global_safety_optimum", "restricted_two_policy_optimum"])
def test_derived_frontier_ids_cannot_collide_with_pure_candidates(candidate):
    report = matrix()
    report["candidate_ev_by_model_chips"][candidate] = {"solver": 0, "passive": 0}
    with pytest.raises(ValueError, match="reserved"):
        run({}, report)


@pytest.mark.parametrize("prior", [
    {"solver": True, "passive": 0}, {"solver": float("nan"), "passive": 0},
    {"solver": -1, "passive": 2}, {"solver": 0.2, "passive": 0.2},
    {"solver": 1}, [],
])
def test_invalid_prior_is_rejected(prior):
    with pytest.raises((TypeError, ValueError)):
        run({}, prior=prior)


def test_cli_identifies_invalid_input_without_writing_a_report(tmp_path):
    source, prior, safety = (tmp_path / name for name in ("matrix.json", "prior.json", "safety.json"))
    source.write_text(json.dumps(matrix()))
    prior.write_text(json.dumps({"solver": 1, "passive": 0}))
    safety.write_text(json.dumps({"max_intervention": 0}))
    output = tmp_path / "output"
    command = [sys.executable, str(MODULE), "--matrix", str(source), "--prior-json", str(prior),
               "--safety-json", str(safety), "--reference-candidate", "reference",
               "--output-dir", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert json.loads(result.stderr)["status"] == "INVALID_INPUT"
    assert not output.exists()


def test_missing_frozen_model_has_actionable_error():
    with pytest.raises(ValueError, match="frozen solver model is required"):
        run({"min_frozen_solver_ev_chips": 0})


def test_invalid_coverage_is_rejected_even_without_a_coverage_limit():
    report = matrix()
    report["coverage"]["risky"] = "complete"
    with pytest.raises(ValueError, match="invalid coverage metadata"):
        run({}, report)


def test_finite_endpoints_with_overflowing_regret_are_rejected():
    report = matrix()
    report["candidate_ev_by_model_chips"]["reference"]["solver"] = -1e308
    report["candidate_ev_by_model_chips"]["risky"]["solver"] = 1e308
    with pytest.raises(ValueError, match="finite chip range"):
        run({}, report)


@pytest.mark.parametrize("safety_text", [
    '{"max_interventions": 0, "max_interventions": 5}',
    '{"minimum_ev_by_model_chips": {"solver": 10, "solver": 0}}',
])
def test_cli_rejects_duplicate_json_keys(tmp_path, safety_text):
    source, prior, safety = (tmp_path / name for name in ("matrix.json", "prior.json", "safety.json"))
    source.write_text(json.dumps(matrix()))
    prior.write_text(json.dumps({"solver": 1, "passive": 0}))
    safety.write_text(safety_text)
    output = tmp_path / "output"
    command = [sys.executable, str(MODULE), "--matrix", str(source), "--prior-json", str(prior),
               "--safety-json", str(safety), "--reference-candidate", "reference",
               "--output-dir", str(output)]
    result = subprocess.run(command, capture_output=True, text=True, check=False)
    assert result.returncode == 2
    assert "duplicate JSON key" in json.loads(result.stderr)["error"]
    assert not output.exists()


def test_analyze_reports_only_feasible_crossings(tmp_path):
    from safety_constrained_economics import analyze

    report = {
        "candidate_ev_by_model_chips": {
            "a": {"target_solver_seat0": 0, "check_call_passive_seat0": 2},
            "b": {"target_solver_seat0": 2, "check_call_passive_seat0": 3},
            "c": {"target_solver_seat0": 0, "check_call_passive_seat0": 2},
            "d": {"target_solver_seat0": 0, "check_call_passive_seat0": -1},
        },
    }
    source = tmp_path / "matrix.json"
    source.write_text(json.dumps(report))
    result = analyze(source, {"target_solver_seat0": 0.5, "check_call_passive_seat0": 0.5}, "a", {})
    data = result["two_model_break_even"]
    pairs = {(row["left_candidate"], row["right_candidate"]): row
             for row in data["pairwise_candidate_classifications"]}
    assert pairs["a", "b"]["feasible_probability_crossing"] is None
    assert pairs["a", "b"]["algebraic_crossing"] == pytest.approx(2)
    assert pairs["a", "c"]["feasible_probability_crossing"] is None
    assert pairs["a", "d"]["feasible_probability_crossing"] == pytest.approx(0)
    assert all(0 <= row["passive_model_prior"] <= 1 for row in data["pairwise_candidate_crossings"])
