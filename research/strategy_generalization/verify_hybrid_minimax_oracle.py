"""Independently verify expanded hybrid minimax primal and dual witnesses.

This module uses only persisted numeric matrices and solution documents. It
does not call the production minimax solver or any policy EV traversal.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
from typing import Any


class OracleError(ValueError):
    """Raised when a primal/dual witness fails independent checks."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise OracleError(message)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def require_matrix_binding(solution: dict[str, Any], matrix_sha: str) -> None:
    artifact = solution.get("matrix_artifact")
    _require(isinstance(artifact, dict), "solution is missing matrix artifact binding")
    source_binding = artifact.get("sha256")
    _require(isinstance(source_binding, str) and bool(source_binding),
             "solution is missing matrix SHA-256 binding")
    _require(source_binding == matrix_sha,
             "solution is bound to a different full matrix generation")


def _distribution(values: dict[str, float], label: str, tolerance: float) -> None:
    _require(bool(values), f"{label} is empty")
    _require(all(math.isfinite(value) and value >= -tolerance
                 for value in values.values()), f"{label} is infeasible")
    _require(abs(sum(values.values()) - 1.0) <= tolerance,
             f"{label} does not sum to one")


def verify(
    matrix_report: dict[str, Any],
    solution: dict[str, Any],
    *,
    tolerance: float = 1e-9,
    dual_witness: dict[str, float] | None = None,
) -> dict[str, Any]:
    values = matrix_report.get("candidate_ev_by_model_chips")
    _require(isinstance(values, dict) and bool(values), "EV matrix is missing")
    candidates = sorted(values)
    models = sorted(next(iter(values.values())))
    _require(all(set(row) == set(models) for row in values.values()),
             "EV matrix dimensions differ")
    _require(all(math.isfinite(float(value)) for row in values.values()
                 for value in row.values()), "EV matrix contains nonfinite values")
    _require(set(solution.get("candidate_ids", [])) == set(candidates),
             "candidate identity set differs")
    _require(set(solution.get("opponent_model_ids", [])) == set(models),
             "opponent identity set differs")
    for candidate in candidates:
        _require(set(solution["candidate_ev_by_model_chips"][candidate]) == set(models),
                 "solution matrix dimensions differ")
        for model in models:
            _require(math.isclose(float(solution["candidate_ev_by_model_chips"][candidate][model]),
                                  float(values[candidate][model]), rel_tol=0.0,
                                  abs_tol=tolerance),
                     f"solution EV changed for {candidate}/{model}")
    best = {model: max(float(values[candidate][model]) for candidate in candidates)
            for model in models}
    regret = {candidate: {model: best[model] - float(values[candidate][model])
                          for model in models} for candidate in candidates}
    groups_by_row: dict[tuple[float, ...], list[str]] = {}
    for candidate in candidates:
        signature = tuple(float(values[candidate][model]) for model in models)
        groups_by_row.setdefault(signature, []).append(candidate)
    equivalent_candidate_groups = [group for group in groups_by_row.values() if len(group) > 1]
    if solution.get("schema") == "pe-mixed-minimax-regret/v2":
        _require(solution.get("equivalent_candidate_groups") == equivalent_candidate_groups,
                 "equivalent candidate groups differ")
    for candidate in candidates:
        for model in models:
            _require(math.isclose(regret[candidate][model],
                                  float(solution["regret_by_pure_candidate_and_model_chips"][candidate][model]),
                                  rel_tol=0.0, abs_tol=tolerance),
                     f"regret differs for {candidate}/{model}")

    weights = {key: float(value) for key, value in solution["candidate_weights"].items()}
    _require(set(weights) == set(candidates), "primal candidate support identity differs")
    _distribution(weights, "primal mixture", tolerance)
    primal_by_model = {
        model: sum(weights[candidate] * regret[candidate][model]
                   for candidate in candidates)
        for model in models
    }
    objective = float(solution["worst_case_expected_regret_chips"])
    primal_objective = max(primal_by_model.values())
    _require(math.isfinite(objective) and objective >= -tolerance,
             "reported objective is invalid")
    _require(abs(primal_objective - objective) <= tolerance,
             "reported objective does not bound the primal mixture")
    active = [model for model, value in primal_by_model.items()
              if abs(value - primal_objective) <= tolerance]
    reported_active = set(solution.get("active_worst_case_models", []))
    _require(set(active) == reported_active, "active constraint set differs")

    positive = [candidate for candidate, value in weights.items() if value > tolerance]
    positive_groups = [group for group in groups_by_row.values()
                       if any(weights[candidate] > tolerance for candidate in group)]
    dual_models = sorted(active)
    computed_dual = {model: 0.0 for model in models}
    if dual_witness is not None:
        _require(set(dual_witness) == set(models), "dual witness model identity differs")
        supplied = {key: float(value) for key, value in dual_witness.items()}
        _distribution(supplied, "supplied dual witness", tolerance)
        computed_dual = supplied
    else:
        _require(len(positive_groups) == 2,
                 "a dual witness is required for primal support sizes other than two distinct EV rows")
        _require(len(dual_models) == 2,
                 "a dual witness is required when other than two opponent constraints bind")
        first, second = positive_groups[0][0], positive_groups[1][0]
        model_a, model_b = dual_models
        slope = ((regret[first][model_a] - regret[second][model_a]) -
                 (regret[first][model_b] - regret[second][model_b]))
        _require(abs(slope) > 1e-14, "dual support equations are degenerate")
        y_a = (regret[second][model_b] - regret[first][model_b]) / slope
        y_b = 1.0 - y_a
        computed_dual[model_a], computed_dual[model_b] = y_a, y_b
    _distribution(computed_dual, "dual witness", tolerance)
    dual_by_candidate = {
        candidate: sum(computed_dual[model] * regret[candidate][model]
                       for model in models)
        for candidate in candidates
    }
    dual_lower_bound = min(dual_by_candidate.values())
    _require(all(value >= dual_lower_bound - tolerance
                 for value in dual_by_candidate.values()),
             "dual lower bound is not feasible for every candidate")
    _require(abs(primal_objective - dual_lower_bound) <= tolerance,
             "primal-dual objective gap exceeds tolerance")
    for candidate in positive:
        _require(abs(dual_by_candidate[candidate] - dual_lower_bound) <= tolerance,
                 "complementary slackness fails on positive primal support")
    return {
        "schema": "pe-independent-hybrid-minimax-oracle/v1",
        "verdict": "VERIFIED",
        "candidate_count": len(candidates),
        "opponent_count": len(models),
        "candidate_relative_regret": True,
        "primal_weights": weights,
        "primal_expected_regret_by_model_chips": primal_by_model,
        "active_opponent_models": dual_models,
        "dual_model_weights": computed_dual,
        "dual_expected_regret_by_candidate_chips": dual_by_candidate,
        "primal_objective_chips": primal_objective,
        "dual_lower_bound_chips": dual_lower_bound,
        "primal_dual_gap_chips": primal_objective - dual_lower_bound,
        "tolerance_chips": tolerance,
        "limitations": [
            "The oracle verifies the supplied matrix and solution; it does not independently reconstruct native EVs.",
            "It shares the persisted numeric input artifacts but no optimizer or traversal code.",
        ],
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--solution", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    matrix = json.loads(args.matrix.read_text(encoding="utf-8"))
    solution = json.loads(args.solution.read_text(encoding="utf-8"))
    matrix_sha = _sha(args.matrix)
    require_matrix_binding(solution, matrix_sha)
    result = verify(matrix, solution)
    result["matrix_sha256"] = matrix_sha
    result["solution_sha256"] = _sha(args.solution)
    result["matrix_revision"] = solution["matrix_revision"]
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2, sort_keys=True,
                                      allow_nan=False) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2, sort_keys=True, allow_nan=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
