"""Independently verify expanded hybrid minimax primal and dual witnesses.

This module uses only persisted numeric matrices and solution documents. It
does not call the production minimax solver or any policy EV traversal. The
declared binary64 values are recombined in exact rational arithmetic and every
chip comparison is relative to the quantity compared, so a solution is judged
the same way at any chip scale and whatever unrelated payoffs the matrix holds.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import Any

from minimax_json import read_json_snapshot

# Declared criterion for listing a model as binding: its slack is within
# ACTIVE_ABS_CHIPS * min(1, objective) + ACTIVE_REL * objective.
ACTIVE_ABS_CHIPS = Fraction(1, 10**10)
ACTIVE_REL = Fraction(1, 10**12)


class OracleError(ValueError):
    """Raised when a primal/dual witness fails independent checks."""


def _require(ok: bool, message: str) -> None:
    if not ok:
        raise OracleError(message)


def require_matrix_binding(solution: dict[str, Any], matrix_sha: str) -> None:
    artifact = solution.get("matrix_artifact")
    _require(isinstance(artifact, dict), "solution is missing matrix artifact binding")
    source_binding = artifact.get("sha256")
    _require(isinstance(source_binding, str) and bool(source_binding),
             "solution is missing matrix SHA-256 binding")
    _require(source_binding == matrix_sha,
             "solution is bound to a different full matrix generation")


def _exact(value: Any, label: str) -> Fraction:
    _require(isinstance(value, (int, float)) and not isinstance(value, bool),
             f"{label} is not a finite number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as error:
        raise OracleError(f"{label} is not a finite number") from error
    _require(math.isfinite(number), f"{label} is not a finite number")
    _require(not isinstance(value, int) or int(number) == value,
             f"{label} is not exactly representable as binary64")
    return Fraction(number)


def _chips(value: Fraction) -> float:
    try:
        return float(value)
    except OverflowError as error:
        raise OracleError("a value is outside the finite chip range") from error


def _identities(value: Any, label: str) -> set[str]:
    _require(isinstance(value, list) and all(isinstance(item, str) for item in value),
             f"{label} must be a list of identities")
    _require(len(value) == len(set(value)), f"{label} contains duplicate identities")
    return set(value)


def _distribution(values: dict[str, Any], label: str, tolerance: Fraction) -> dict[str, Fraction]:
    """Return the exactly normalized distribution behind rounded probabilities."""
    _require(bool(values), f"{label} is empty")
    exact = {key: _exact(value, label) for key, value in values.items()}
    _require(all(value >= 0 for value in exact.values()), f"{label} is infeasible")
    _require(abs(sum(exact.values()) - 1) <= tolerance, f"{label} does not sum to one")
    clipped = {key: max(value, Fraction(0)) for key, value in exact.items()}
    total = sum(clipped.values())
    _require(total > 0, f"{label} has zero mass")
    return {key: value / total for key, value in clipped.items()}


def verify(
    matrix_report: dict[str, Any],
    solution: dict[str, Any],
    *,
    tolerance: float = 1e-9,
    dual_witness: dict[str, float] | None = None,
) -> dict[str, Any]:
    """Certify a mixture by weak duality; `tolerance` is relative."""
    relative = _exact(tolerance, "tolerance")
    _require(0 <= relative < 1, "tolerance must be in [0, 1)")

    def close(reported: Any, expected: Fraction, label: str) -> bool:
        return abs(_exact(reported, label) - expected) <= relative * abs(expected)

    values = matrix_report.get("candidate_ev_by_model_chips")
    _require(isinstance(values, dict) and bool(values), "EV matrix is missing")
    _require(all(isinstance(row, dict) and bool(row) for row in values.values()),
             "EV matrix rows must be nonempty mappings")
    candidates = sorted(values)
    models = sorted(next(iter(values.values())))
    _require(all(set(row) == set(models) for row in values.values()),
             "EV matrix dimensions differ")
    _require(all(not isinstance(value, float) or math.isfinite(value)
                 for row in values.values() for value in row.values()),
             "EV matrix contains nonfinite values")
    exact = {candidate: {model: _exact(values[candidate][model], f"EV {candidate}/{model}")
                         for model in models} for candidate in candidates}
    _require(_identities(solution.get("candidate_ids"), "candidate identity") == set(candidates),
             "candidate identity set differs")
    _require(_identities(solution.get("opponent_model_ids"), "opponent identity") == set(models),
             "opponent identity set differs")
    for field in ("candidate_ev_by_model_chips", "regret_by_pure_candidate_and_model_chips"):
        table = solution.get(field)
        _require(isinstance(table, dict) and set(table) == set(candidates),
                 f"{field} candidate identity differs")
        _require(all(isinstance(row, dict) and set(row) == set(models) for row in table.values()),
                 f"solution matrix dimensions differ in {field}")
    for candidate in candidates:
        _require(set(solution["candidate_ev_by_model_chips"][candidate]) == set(models),
                 "solution matrix dimensions differ")
        for model in models:
            _require(_exact(solution["candidate_ev_by_model_chips"][candidate][model],
                            f"solution EV {candidate}/{model}") == exact[candidate][model],
                     f"solution EV changed for {candidate}/{model}")
    best = {model: max(exact[candidate][model] for candidate in candidates) for model in models}
    if "per_model_best_candidate_ev_chips" in solution or solution.get("schema") == "pe-mixed-minimax-regret/v2":
        reported_best = solution.get("per_model_best_candidate_ev_chips")
        _require(isinstance(reported_best, dict) and set(reported_best) == set(models),
                 "reported reference envelope identity differs")
        for model in models:
            _require(_exact(reported_best[model], f"reference envelope {model}") == best[model],
                     f"reported reference envelope differs for {model}")
    regret = {candidate: {model: best[model] - exact[candidate][model] for model in models}
              for candidate in candidates}
    groups_by_row: dict[tuple[float, ...], list[str]] = {}
    for candidate in candidates:
        signature = tuple(exact[candidate][model] for model in models)
        groups_by_row.setdefault(signature, []).append(candidate)
    equivalent_candidate_groups = [group for group in groups_by_row.values() if len(group) > 1]
    if solution.get("schema") == "pe-mixed-minimax-regret/v2":
        _require(solution.get("equivalent_candidate_groups") == equivalent_candidate_groups,
                 "equivalent candidate groups differ")
    for candidate in candidates:
        for model in models:
            _require(close(solution["regret_by_pure_candidate_and_model_chips"][candidate][model],
                           regret[candidate][model], f"regret {candidate}/{model}"),
                     f"regret differs for {candidate}/{model}")

    _require(isinstance(solution.get("candidate_weights"), dict)
             and set(solution["candidate_weights"]) == set(candidates),
             "primal candidate support identity differs")
    weights = _distribution(solution["candidate_weights"], "primal mixture", relative)
    primal_by_model = {
        model: sum(weights[candidate] * regret[candidate][model] for candidate in candidates)
        for model in models
    }
    primal_objective = max(primal_by_model.values())
    if solution.get("schema") == "pe-mixed-minimax-regret/v2":
        _require(_identities(solution.get("support"), "primal support") == {c for c, w in weights.items() if w > 0},
                 "reported primal support differs")
        reported_by_model = solution.get("expected_regret_by_model_chips", {})
        _require(set(reported_by_model) == set(models), "reported regret model identity differs")
        for model in models:
            _require(close(reported_by_model[model], primal_by_model[model], f"mixture regret {model}"),
                     f"reported mixture regret differs for {model}")
    try:
        objective = _exact(solution["worst_case_expected_regret_chips"], "reported objective")
    except OracleError as error:
        raise OracleError("reported objective is invalid") from error
    _require(objective >= 0, "reported objective is invalid")
    _require(abs(objective - primal_objective) <= relative * abs(primal_objective),
             "reported objective does not bound the primal mixture")
    slack = ACTIVE_ABS_CHIPS * min(Fraction(1), primal_objective) + ACTIVE_REL * primal_objective
    active = [model for model, value in primal_by_model.items() if primal_objective - value <= slack]
    _require(set(active) == _identities(solution.get("active_worst_case_models"), "active models"),
             "active constraint set differs")

    positive = [candidate for candidate, value in weights.items() if value > 0]
    positive_groups = [group for group in groups_by_row.values()
                       if any(weights[candidate] > 0 for candidate in group)]
    dual_models = sorted(active)
    if dual_witness is not None:
        _require(set(dual_witness) == set(models), "dual witness model identity differs")
        computed_dual = _distribution(dual_witness, "supplied dual witness", relative)
    else:
        _require(len(positive_groups) == 2,
                 "a dual witness is required for primal support sizes other than two distinct EV rows")
        _require(len(dual_models) == 2,
                 "a dual witness is required when other than two opponent constraints bind")
        first, second = positive_groups[0][0], positive_groups[1][0]
        model_a, model_b = dual_models
        slope = ((regret[first][model_a] - regret[second][model_a]) -
                 (regret[first][model_b] - regret[second][model_b]))
        _require(slope != 0, "dual support equations are degenerate")
        y_a = (regret[second][model_b] - regret[first][model_b]) / slope
        _require(0 <= y_a <= 1, "dual witness is infeasible")
        computed_dual = dict.fromkeys(models, Fraction(0))
        computed_dual[model_a], computed_dual[model_b] = y_a, 1 - y_a
    dual_by_candidate = {
        candidate: sum(computed_dual[model] * regret[candidate][model] for model in models)
        for candidate in candidates
    }
    # This minimum is the dual objective by definition. The gap and
    # complementary-slackness checks below are the substantive certificates.
    dual_lower_bound = min(dual_by_candidate.values())
    gap = primal_objective - dual_lower_bound
    _require(gap <= relative * primal_objective, "primal-dual objective gap exceeds tolerance")
    for candidate in positive:
        # Weighted by the primal mass, so a negligible weight on a distant row
        # cannot turn its rounding into a failure.
        _require(weights[candidate] * (dual_by_candidate[candidate] - dual_lower_bound)
                 <= relative * primal_objective,
                 "complementary slackness fails on positive primal support")
    return {
        "schema": "pe-independent-hybrid-minimax-oracle/v1",
        "verdict": "VERIFIED",
        "candidate_count": len(candidates),
        "opponent_count": len(models),
        "candidate_relative_regret": True,
        "primal_weights": {key: float(value) for key, value in weights.items()},
        "primal_expected_regret_by_model_chips": {
            key: _chips(value) for key, value in primal_by_model.items()},
        "active_opponent_models": dual_models,
        "dual_model_weights": {key: float(value) for key, value in computed_dual.items()},
        "dual_expected_regret_by_candidate_chips": {
            key: _chips(value) for key, value in dual_by_candidate.items()},
        "primal_objective_chips": _chips(primal_objective),
        "dual_lower_bound_chips": _chips(dual_lower_bound),
        "primal_dual_gap_chips": _chips(gap),
        "relative_tolerance": tolerance,
        "arithmetic": "exact_rational_over_declared_binary64_evs",
        "limitations": [
            "The oracle verifies the supplied matrix and solution; it does not independently reconstruct native EVs.",
            "It shares the persisted numeric input artifacts but no optimizer or traversal code.",
        ],
    }


def _publish_report(path: Path, content: str) -> None:
    """Replace the output only after the complete report has been written."""
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent,
                                         delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(content)
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--solution", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--dual-witness", type=Path,
                        help="JSON {model: weight}, required for supports other than two")
    args = parser.parse_args()
    for source in (args.matrix, args.solution, args.dual_witness):
        if source is not None and (args.output.resolve() == source.resolve()
                or (args.output.exists() and source.exists() and args.output.samefile(source))):
            raise OracleError("output must differ from input paths")
    matrix, matrix_sha = read_json_snapshot(args.matrix)
    solution, solution_sha = read_json_snapshot(args.solution)
    require_matrix_binding(solution, matrix_sha)
    witness = None
    witness_sha = None
    if args.dual_witness is not None:
        witness, witness_sha = read_json_snapshot(args.dual_witness)
    result = verify(matrix, solution, dual_witness=witness)
    result["matrix_sha256"] = matrix_sha
    result["solution_sha256"] = solution_sha
    if witness_sha is not None:
        result["dual_witness_sha256"] = witness_sha
    result["matrix_revision"] = solution["matrix_revision"]
    report = json.dumps(result, indent=2, sort_keys=True, allow_nan=False)
    _publish_report(args.output, report + "\n")
    print(report)
    return 0


if __name__ == "__main__":
    try:
        status = main()
    except (ValueError, TypeError, KeyError, OSError, OverflowError) as error:
        safe_messages = {
            "duplicate JSON object key", "nonfinite JSON number", "invalid UTF-8 JSON document",
            "JSON document must be an object", "solution is bound to a different full matrix generation",
            "solution is missing matrix artifact binding", "solution is missing matrix SHA-256 binding",
            "output must differ from input paths",
        }
        detail = str(error) if str(error) in safe_messages else type(error).__name__
        print(f"Oracle validation failed ({detail}); no new report published.", file=sys.stderr)
        status = 1
    raise SystemExit(status)
