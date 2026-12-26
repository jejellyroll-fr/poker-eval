"""Finite-model nominal-EV selection under explicit linear safety limits.

Mixtures select a complete policy before the hand. The primary optimizer checks
the full finite candidate simplex; a two-policy restricted search is also
reported as a comparison.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import html
import json
import math
import sys
from pathlib import Path
from typing import Any

if __package__:
    from .economic_break_even import pairwise_threshold
else:
    from economic_break_even import pairwise_threshold


def _json_loads(raw: str | bytes) -> Any:
    """Reject duplicate keys instead of silently overriding safety limits."""
    def unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    return json.loads(raw, object_pairs_hook=unique_object)


def _read(path: Path) -> tuple[dict[str, Any], bytes]:
    raw = path.read_bytes()
    value = _json_loads(raw)
    if not isinstance(value, dict):
        raise TypeError(f"expected JSON object: {path}")
    return value, raw


def _finite(value: Any, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a finite number")
    try:
        result = float(value)
    except OverflowError as error:
        raise ValueError(f"{label} must be finite") from error
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def _distribution(values: dict[str, float], names: list[str], label: str) -> dict[str, float]:
    if not isinstance(values, dict):
        raise TypeError(f"{label} must be an object")
    if set(values) != set(names):
        raise ValueError(f"{label} must specify every model exactly once")
    result = {name: _finite(values[name], f"{label}/{name}") for name in names}
    if any(v < 0 for v in result.values()) or not math.isclose(sum(result.values()), 1.0, abs_tol=1e-12):
        raise ValueError(f"{label} must be a nonnegative distribution")
    return result


def _interval_for_linear_limit(
    interval: tuple[float, float], left: float, right: float, limit: float
) -> tuple[float, float] | None:
    """Intersect w∈[lo,hi] with w*left+(1-w)*right <= limit."""
    lo, hi = interval
    slope = left - right
    if abs(slope) <= 1e-15:
        return interval if right <= limit + 1e-12 else None
    crossing = (limit - right) / slope
    if slope > 0:
        hi = min(hi, crossing)
    else:
        lo = max(lo, crossing)
    if lo > hi + 1e-12:
        return None
    return max(0.0, lo), min(1.0, hi)


def _rank(rows: list[list[float]], tolerance: float = 1e-10) -> int:
    if not rows:
        return 0
    work = [row[:] for row in rows]
    row_count, columns = len(work), len(work[0])
    pivot_row = 0
    scale = max((abs(value) for row in work for value in row), default=1.0)
    threshold = max(scale, 1.0) * tolerance
    for column in range(columns):
        pivot = max(range(pivot_row, row_count),
                    key=lambda index: abs(work[index][column]), default=pivot_row)
        if pivot_row >= row_count or abs(work[pivot][column]) <= threshold:
            continue
        work[pivot_row], work[pivot] = work[pivot], work[pivot_row]
        divisor = work[pivot_row][column]
        for j in range(column, columns):
            work[pivot_row][j] /= divisor
        for i in range(row_count):
            if i == pivot_row:
                continue
            factor = work[i][column]
            for j in range(column, columns):
                work[i][j] -= factor * work[pivot_row][j]
        pivot_row += 1
        if pivot_row == row_count:
            break
    return pivot_row


def _same_point(left: list[float], right: list[float], tolerance: float = 1e-10) -> bool:
    return all(abs(a - b) <= tolerance for a, b in zip(left, right, strict=True))


def _clip_simplex(
    candidate_count: int,
    inequalities: list[tuple[list[float], float]],
    *,
    tolerance: float = 1e-9,
) -> list[list[float]]:
    """Enumerate all vertices of a simplex clipped by linear half-spaces.

    At each cut, new vertices occur where the cut intersects an existing edge.
    In simplex coordinates, two vertices share an edge when their common active
    constraint normals have rank at least n-2 (the simplex is n-1 dimensional).
    """
    if candidate_count < 1:
        raise ValueError("simplex needs at least one candidate")
    vertices = [[float(i == j) for i in range(candidate_count)]
                for j in range(candidate_count)]
    processed: list[tuple[list[float], float]] = []

    def active_rows(point: list[float]) -> list[list[float]]:
        rows = [coefficients for coefficients, limit in processed
                if abs(sum(a * x for a, x in zip(coefficients, point, strict=True)) - limit)
                <= tolerance * max(1.0, abs(limit))]
        rows.extend([[float(i == j) for i in range(candidate_count)]
                     for j, weight in enumerate(point) if abs(weight) <= tolerance])
        return rows

    def adjacent(left: list[float], right: list[float]) -> bool:
        shared = active_rows(left)
        right_rows = active_rows(right)
        for row in right_rows:
            if not any(_same_point(row, known) for known in shared):
                shared.append(row)
        return _rank(shared) >= candidate_count - 2

    for coefficients, limit in inequalities:
        values = [sum(a * x for a, x in zip(coefficients, point, strict=True)) - limit
                  for point in vertices]
        inside = [index for index, value in enumerate(values) if value <= tolerance]
        outside = [index for index, value in enumerate(values) if value > tolerance]
        new_vertices = [vertices[index] for index in inside]
        for left_index in inside:
            for right_index in outside:
                if not adjacent(vertices[left_index], vertices[right_index]):
                    continue
                left_value, right_value = values[left_index], values[right_index]
                fraction = left_value / (left_value - right_value)
                point = [a + fraction * (b - a)
                         for a, b in zip(vertices[left_index], vertices[right_index], strict=True)]
                if not any(_same_point(point, known, tolerance * 10) for known in new_vertices):
                    new_vertices.append(point)
        processed.append((coefficients, limit))
        vertices = new_vertices
        if not vertices:
            return []
    return vertices


def _simplex_maximize(
    objective: list[float], inequalities: list[tuple[list[float], float]],
    *, tolerance: float = 1e-10,
) -> tuple[list[float] | None, int]:
    """Two-phase primal simplex for max c·x, Ax<=b, x>=0."""
    n = len(objective)
    normalized: list[tuple[list[float], float, str]] = []
    for coefficients, bound in inequalities:
        if bound >= 0:
            normalized.append((coefficients[:], bound, "le"))
        else:
            normalized.append(([-value for value in coefficients], -bound, "ge"))
    row_count = len(normalized)
    slack_count = row_count
    artificial_count = sum(kind == "ge" for _, _, kind in normalized)
    total_columns = n + slack_count + artificial_count
    rows: list[list[float]] = []
    rhs: list[float] = []
    basis: list[int] = []
    slack_index, artificial_index = n, n + slack_count
    artificial_columns: set[int] = set()
    for coefficients, bound, kind in normalized:
        row = coefficients + [0.0] * (total_columns - n)
        if kind == "le":
            row[slack_index] = 1.0
            basis.append(slack_index)
            slack_index += 1
        else:
            row[slack_index] = -1.0
            slack_index += 1
            row[artificial_index] = 1.0
            basis.append(artificial_index)
            artificial_columns.add(artificial_index)
            artificial_index += 1
        rows.append(row)
        rhs.append(bound)

    iterations = 0

    def pivot(row_index: int, column: int) -> None:
        divisor = rows[row_index][column]
        rows[row_index] = [value / divisor for value in rows[row_index]]
        rhs[row_index] /= divisor
        for index in range(len(rows)):
            if index == row_index:
                continue
            factor = rows[index][column]
            if abs(factor) <= tolerance:
                continue
            rows[index] = [a - factor * b for a, b in zip(rows[index], rows[row_index], strict=True)]
            rhs[index] -= factor * rhs[row_index]
        basis[row_index] = column

    def phase(cost: list[float], allowed: set[int]) -> None:
        nonlocal iterations
        limit = max(1000, 100 * (len(rows) + len(cost)))
        while iterations < limit:
            reduced = []
            for column in range(len(cost)):
                reduced.append(cost[column] - sum(
                    cost[basis[index]] * rows[index][column]
                    for index in range(len(rows))
                ))
            entering = next((column for column in sorted(allowed - set(basis))
                             if reduced[column] > tolerance), None)
            if entering is None:
                return
            choices = [(rhs[index] / rows[index][entering], basis[index], index)
                       for index in range(len(rows))
                       if rows[index][entering] > tolerance and rhs[index] >= -tolerance]
            if not choices:
                raise RuntimeError("bounded policy-mixture LP was unexpectedly unbounded")
            _, _, leaving = min(choices)
            pivot(leaving, entering)
            iterations += 1
        raise RuntimeError("simplex iteration limit reached")

    phase_one_cost = [0.0] * total_columns
    for column in artificial_columns:
        phase_one_cost[column] = -1.0
    phase_one_allowed = set(range(total_columns)) - artificial_columns
    phase(phase_one_cost, phase_one_allowed)
    phase_one_value = sum(phase_one_cost[basis[index]] * rhs[index]
                          for index in range(len(rows)))
    if phase_one_value < -1e-8:
        return None, iterations
    # Pivot zero-valued artificial basics out; a row with no legal pivot is redundant.
    row_index = 0
    while row_index < len(rows):
        if basis[row_index] not in artificial_columns:
            row_index += 1
            continue
        entering = next((column for column in range(total_columns)
                         if column not in artificial_columns and column not in basis and
                         abs(rows[row_index][column]) > tolerance), None)
        if entering is None:
            if abs(rhs[row_index]) > 1e-8:
                return None, iterations
            rows.pop(row_index)
            rhs.pop(row_index)
            basis.pop(row_index)
        else:
            pivot(row_index, entering)
            row_index += 1
    kept = [column for column in range(total_columns) if column not in artificial_columns]
    remap = {old: new for new, old in enumerate(kept)}
    rows = [[row[column] for column in kept] for row in rows]
    basis = [remap[column] for column in basis]
    phase_two_cost = objective + [0.0] * (len(kept) - n)
    phase(phase_two_cost, set(range(len(kept))))
    solution = [0.0] * n
    for index, column in enumerate(basis):
        if column < n:
            solution[column] = rhs[index]
    return solution, iterations


_SAFETY_KEYS = frozenset({
    "max_regret_chips", "frozen_solver_model_id", "min_frozen_solver_ev_chips",
    "max_downside_vs_reference_by_model_chips", "minimum_ev_by_model_chips",
    "minimum_coverage", "max_complexity", "max_interventions",
})
_RESERVED_FRONTIER_IDS = frozenset({"global_safety_optimum", "restricted_two_policy_optimum"})


def _validate_safety(safety: dict[str, Any], models: list[str]) -> None:
    """Reject unrecognized or malformed constraints before constructing the LP.

    Invalid inputs raise TypeError or ValueError. Valid constraints whose
    intersection is empty return INFEASIBLE from optimize.
    """
    if not isinstance(safety, dict):
        raise TypeError("safety must be an object")
    unknown = set(safety) - _SAFETY_KEYS
    if unknown:
        raise ValueError(f"unknown safety keys: {sorted(map(str, unknown))}")
    if "frozen_solver_model_id" in safety:
        model = safety["frozen_solver_model_id"]
        if not isinstance(model, str) or model not in models:
            raise ValueError("frozen solver model is absent or invalid")
    if "min_frozen_solver_ev_chips" in safety and "frozen_solver_model_id" not in safety:
        raise ValueError("frozen solver model is required for minimum frozen solver EV")
    for key in ("max_downside_vs_reference_by_model_chips", "minimum_ev_by_model_chips"):
        if key not in safety:
            continue
        limits = safety[key]
        if not isinstance(limits, dict):
            raise TypeError(f"{key} must be an object keyed by model")
        for model in limits:
            if not isinstance(model, str) or model not in models:
                raise ValueError(f"{key} model is absent: {model}")
    if ("max_complexity" in safety and "max_interventions" in safety
            and _finite(safety["max_complexity"], "max_complexity")
            != _finite(safety["max_interventions"], "max_interventions")):
        raise ValueError("max_complexity and max_interventions specify conflicting aliases")


def _coverage(matrix_report: dict[str, Any], candidate: str) -> float | None:
    coverage_map = matrix_report.get("coverage", {})
    if not isinstance(coverage_map, dict):
        raise TypeError("coverage metadata must be an object keyed by candidate")
    if candidate not in coverage_map:
        return None
    coverage = coverage_map[candidate]
    if isinstance(coverage, (float, int)) and not isinstance(coverage, bool):
        value = _finite(coverage, f"coverage/{candidate}")
        if not 0.0 <= value <= 1.0:
            raise ValueError(f"coverage must be in [0,1]: {candidate}")
        return value
    if isinstance(coverage, dict) and isinstance(coverage.get("complete"), bool):
        return 1.0 if coverage["complete"] else 0.0
    raise ValueError(f"invalid coverage metadata: {candidate}")


def optimize(
    matrix_report: dict[str, Any],
    *,
    nominal_prior: dict[str, float],
    reference_candidate: str,
    safety: dict[str, Any],
    complexities: dict[str, float] | None = None,
) -> dict[str, Any]:
    if not isinstance(matrix_report, dict):
        raise TypeError("matrix report must be an object")
    matrix = matrix_report.get("candidate_ev_by_model_chips")
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("missing candidate EV matrix")
    if any(not isinstance(c, str) or not c for c in matrix):
        raise ValueError("candidate identifiers must be nonempty strings")
    candidates = sorted(matrix)
    collisions = _RESERVED_FRONTIER_IDS.intersection(candidates)
    if collisions:
        raise ValueError(f"reserved safety frontier candidate identifiers: {sorted(collisions)}")
    first_row = next(iter(matrix.values()))
    if not isinstance(first_row, dict) or not first_row:
        raise ValueError("candidate rows must be nonempty model objects")
    if any(not isinstance(m, str) or not m for m in first_row):
        raise ValueError("model identifiers must be nonempty strings")
    models = sorted(first_row)
    if reference_candidate not in candidates:
        raise ValueError("reference candidate is absent")
    if any(not isinstance(matrix[c], dict) or set(matrix[c]) != set(models)
           for c in candidates):
        raise ValueError("candidate rows have inconsistent model dimensions")
    _validate_safety(safety, models)
    values = {candidate: {model: _finite(matrix[candidate][model], f"{candidate}/{model}")
                          for model in models} for candidate in candidates}
    prior = _distribution(nominal_prior, models, "nominal opponent prior")
    if complexities is not None:
        if not isinstance(complexities, dict):
            raise TypeError("complexity must be an object")
        if set(complexities) != set(candidates):
            raise ValueError("complexity must specify every candidate")
        declared = complexities
    else:
        declared = matrix_report.get("intervention_count", {})
        if not isinstance(declared, dict):
            raise TypeError("intervention_count complexity metadata must be an object")
        if set(declared) - set(candidates):
            raise ValueError("intervention_count contains unknown candidates")
    # A candidate without a declared cost is unknown, never zero.
    complexity = {candidate: _finite(declared[candidate], f"complexity/{candidate}")
                  for candidate in candidates if candidate in declared}
    if any(value < 0 for value in complexity.values()):
        raise ValueError("complexity must be nonnegative")
    unknown_complexity = [candidate for candidate in candidates if candidate not in complexity]

    def mixture_complexity(weights: dict[str, float]) -> float | None:
        if any(weights[c] > 1e-9 for c in unknown_complexity):
            return None
        return sum(weights[c] * cost for c, cost in complexity.items())

    best_by_model = {model: max(values[candidate][model] for candidate in candidates)
                     for model in models}
    regret = {candidate: {model: best_by_model[model] - values[candidate][model]
                          for model in models} for candidate in candidates}
    if any(not math.isfinite(value) for row in regret.values() for value in row.values()):
        raise ValueError("candidate EV differences exceed the finite chip range")
    constraints = []
    if "max_regret_chips" in safety:
        cap = _finite(safety["max_regret_chips"], "max_regret_chips")
        if cap < 0:
            raise ValueError("max regret must be nonnegative")
        for model in models:
            constraints.append((f"max_regret/{model}",
                                {c: regret[c][model] for c in candidates}, cap))
    frozen_model = safety.get("frozen_solver_model_id")
    if "min_frozen_solver_ev_chips" in safety:
        if frozen_model not in models:
            raise ValueError("frozen solver model is absent")
        minimum = _finite(safety["min_frozen_solver_ev_chips"], "minimum frozen solver EV")
        constraints.append(("min_frozen_solver_ev", {c: -values[c][frozen_model] for c in candidates}, -minimum))
    for model, downside in safety.get("max_downside_vs_reference_by_model_chips", {}).items():
        if model not in models:
            raise ValueError(f"downside model is absent: {model}")
        amount = _finite(downside, f"downside/{model}")
        if amount < 0:
            raise ValueError("downside limits must be nonnegative")
        floor = values[reference_candidate][model] - amount
        constraints.append((f"max_downside/{model}", {c: -values[c][model] for c in candidates}, -floor))
    for model, floor_raw in safety.get("minimum_ev_by_model_chips", {}).items():
        if model not in models:
            raise ValueError(f"minimum EV model is absent: {model}")
        floor = _finite(floor_raw, f"minimum_ev/{model}")
        constraints.append((f"minimum_ev/{model}", {c: -values[c][model] for c in candidates}, -floor))
    if "minimum_coverage" in safety:
        floor = _finite(safety["minimum_coverage"], "minimum coverage")
        if not 0 <= floor <= 1:
            raise ValueError("minimum coverage must be in [0,1]")
        coverage_by_candidate = {c: _coverage(matrix_report, c) for c in candidates}
        if any(value is None for value in coverage_by_candidate.values()):
            missing = sorted(c for c, value in coverage_by_candidate.items() if value is None)
            raise ValueError(f"minimum_coverage requires explicit coverage metadata for every candidate; missing: {missing}")
        constraints.append(("minimum_coverage", {c: -coverage_by_candidate[c]
                                                   for c in candidates}, -floor))
    for cap_key in ("max_complexity", "max_interventions"):
        if cap_key in safety:
            cap = _finite(safety[cap_key], cap_key)
            if cap < 0:
                raise ValueError(f"{cap_key} must be nonnegative")
            # Unknown costs contribute nothing here because the constraint
            # below already forces their weight to zero.
            constraints.append((cap_key, {c: complexity.get(c, 0.0) for c in candidates}, cap))
    if unknown_complexity and any(key in safety for key in ("max_complexity", "max_interventions")):
        constraints.append(("unknown_complexity_ineligible",
                            {c: float(c in unknown_complexity) for c in candidates}, 0.0))

    if any(not math.isfinite(limit) or any(not math.isfinite(v) for v in coefficients.values())
           for _, coefficients, limit in constraints):
        raise ValueError("safety constraints exceed the finite chip range")

    def nominal(candidate: str) -> float:
        return _finite(sum(prior[model] * values[candidate][model] for model in models),
                       f"nominal EV/{candidate}")

    def score_pair(left: str, right: str, weight_left: float) -> tuple[float, dict[str, float]]:
        weights = {c: 0.0 for c in candidates}
        weights[left] += weight_left
        weights[right] += 1.0 - weight_left
        return sum(weights[c] * nominal(c) for c in candidates), weights

    best: tuple[float, dict[str, float], tuple[float, float], tuple[str, str]] | None = None
    rejected = 0
    for i, left in enumerate(candidates):
        for right in candidates[i:]:
            interval: tuple[float, float] | None = (0.0, 1.0)
            if left == right:
                interval = (1.0, 1.0)
            for name, coefficients, limit in constraints:
                if interval is None:
                    break
                interval = _interval_for_linear_limit(
                    interval, coefficients[left], coefficients[right], limit
                )
            if interval is None:
                rejected += 1
                continue
            lo, hi = interval
            weight = lo if nominal(left) < nominal(right) else hi
            ev, weights = score_pair(left, right, weight)
            if best is None or ev > best[0] + 1e-12:
                best = (ev, weights, interval, (left, right))
    inequalities = [([coefficients[c] for c in candidates], limit)
                    for _name, coefficients, limit in constraints]
    inequalities.extend([
        ([1.0] * len(candidates), 1.0),
        ([-1.0] * len(candidates), -1.0),
    ])
    global_point, simplex_iterations = _simplex_maximize(
        [nominal(candidate) for candidate in candidates], inequalities
    )
    if global_point is None:
        return {
            "schema": "pe-safety-constrained-economic-selection/v1",
            "status": "INFEASIBLE",
            "candidate_ids": candidates,
            "opponent_model_ids": models,
            "constraints": [name for name, _, _ in constraints],
            "unknown_complexity_candidates": unknown_complexity,
            "global_solver_iterations": simplex_iterations,
            "rejected_support_pairs": rejected,
            "limitations": ["The full simplex intersection is empty under the declared constraints."],
        }
    global_weights = {candidate: global_point[index]
                      for index, candidate in enumerate(candidates)}
    # Independent post-solve checks recompute normalization, nonnegativity and
    # every original safety inequality from the selected weights.
    if any(not math.isfinite(weight) for weight in global_weights.values()):
        raise RuntimeError("global LP vertex contains a nonfinite policy weight")
    if not math.isclose(sum(global_weights.values()), 1.0, rel_tol=0.0, abs_tol=1e-8):
        raise RuntimeError("global LP vertex failed normalization verification")
    if any(weight < -1e-9 for weight in global_weights.values()):
        raise RuntimeError("global LP vertex contains a negative policy weight")
    for name, coefficients, limit in constraints:
        independently_observed = sum(global_weights[c] * coefficients[c] for c in candidates)
        if not math.isfinite(independently_observed) or independently_observed > limit + 1e-8:
            raise RuntimeError(f"global LP vertex failed independent feasibility check: {name}")
    restricted_weights = best[1] if best is not None else None
    # Remove rounding residue so an ineligible candidate has exactly zero weight.
    if any(name == "unknown_complexity_ineligible" for name, _, _ in constraints):
        for point in (global_weights, restricted_weights or {}):
            for c in unknown_complexity:
                if c in point:
                    point[c] = 0.0
    restricted_objective = best[0] if best is not None else None
    support_pair = best[3] if best is not None else None
    weights = global_weights
    per_model = {model: sum(weights[c] * values[c][model] for c in candidates) for model in models}
    expected = sum(prior[model] * per_model[model] for model in models)
    worst_regret = max(sum(weights[c] * regret[c][model] for c in candidates) for model in models)
    frontier_points = []
    for candidate in candidates:
        candidate_ev = nominal(candidate)
        candidate_regret = max(regret[candidate].values())
        frontier_points.append({"id": candidate, "expected_ev_chips": candidate_ev,
                                "worst_case_regret_chips": candidate_regret,
                                "complexity": complexity.get(candidate)})
    frontier_points.extend([
        {"id": "global_safety_optimum", "expected_ev_chips": expected,
         "worst_case_regret_chips": worst_regret,
         "complexity": mixture_complexity(weights)},
    ])
    if best is not None:
        restricted_weights = best[1]
        frontier_points.append({
            "id": "restricted_two_policy_optimum",
            "expected_ev_chips": best[0],
            "worst_case_regret_chips": max(
                sum(restricted_weights[c] * regret[c][model] for c in candidates)
                for model in models
            ),
            "complexity": mixture_complexity(restricted_weights),
        })
    pareto_frontier = []
    for point in frontier_points:
        # Dominance on the complexity axis is only demonstrable between two
        # points whose costs are both known.
        dominated = any(
            other["id"] != point["id"] and
            other["complexity"] is not None and point["complexity"] is not None and
            other["expected_ev_chips"] >= point["expected_ev_chips"] - 1e-10 and
            other["worst_case_regret_chips"] <= point["worst_case_regret_chips"] + 1e-10 and
            other["complexity"] <= point["complexity"] + 1e-10 and
            (other["expected_ev_chips"] > point["expected_ev_chips"] + 1e-10 or
             other["worst_case_regret_chips"] < point["worst_case_regret_chips"] - 1e-10 or
             other["complexity"] < point["complexity"] - 1e-10)
            for other in frontier_points
        )
        if not dominated:
            pareto_frontier.append(point)
    satisfied = []
    for name, coefficients, limit in constraints:
        observed = sum(weights[c] * coefficients[c] for c in candidates)
        if observed > limit + 1e-9:
            raise RuntimeError(f"selected mixture violates {name}")
        satisfied.append({"constraint": name, "observed_lhs": observed, "limit": limit,
                          "slack": limit - observed})
    coverage_by_candidate = {c: _coverage(matrix_report, c) for c in candidates}
    observed_coverage = (sum(weights[c] * coverage_by_candidate[c] for c in candidates)
                         if all(value is not None for value in coverage_by_candidate.values())
                         else None)
    return {
        "schema": "pe-safety-constrained-economic-selection/v1",
        "status": "FEASIBLE",
        "objective": "maximize_nominal_expected_ev",
        "mixture_semantics": "select_complete_policy_once_before_hand",
        "optimization_status": "GLOBAL_OPTIMUM_OVER_FULL_FINITE_SIMPLEX",
        "global_solver_iterations": simplex_iterations,
        "global_optimum_independent_feasibility_check": "PASSED",
        "global_candidate_weights": weights,
        "restricted_two_policy_comparison": {
            "support_cap": 2,
            "candidate_weights": restricted_weights,
            "expected_ev_chips": restricted_objective,
            "selected_support_pair": list(support_pair) if support_pair else None,
        },
        "candidate_weights": weights,
        "nominal_opponent_prior": prior,
        "expected_ev_chips": expected,
        "ev_by_model_chips": per_model,
        "worst_case_regret_chips_against_full_candidate_envelope": worst_regret,
        "frozen_solver_ev_chips": per_model.get(frozen_model) if frozen_model else None,
        "maximum_downside_vs_reference_by_model_chips": {
            model: values[reference_candidate][model] - per_model[model] for model in models
        },
        "reference_candidate": reference_candidate,
        "complexity": mixture_complexity(weights),
        "complexity_status": "KNOWN" if mixture_complexity(weights) is not None else "UNKNOWN",
        "complexity_by_candidate": {c: complexity.get(c) for c in candidates},
        "unknown_complexity_candidates": unknown_complexity,
        "constraints_applied": [name for name, _, _ in constraints],
        "coverage": observed_coverage,
        "coverage_by_candidate": coverage_by_candidate,
        "coverage_status": "KNOWN" if observed_coverage is not None else "UNKNOWN",
        "constraint_slack": satisfied,
        "pareto_frontier_expected_ev_regret_complexity": pareto_frontier,
        "candidate_ev_by_model_chips": values,
        "pure_policy_nominal_ev_chips": {candidate: nominal(candidate) for candidate in candidates},
        "limitations": ["Vertex enumeration uses floating-point tolerances; all selected constraints are independently recomputed.",
                        "Opponent models are constructed finite scenarios, not real-world frequencies.",
                        "Nominal EV is conditional on the supplied prior and matrix revision."]
                        + (["Policies with unknown complexity stay on the frontier: dominance on that axis cannot be established."]
                           if unknown_complexity else []),
    }


def analyze(matrix_path: Path, prior: dict[str, float], reference: str,
            safety: dict[str, Any]) -> dict[str, Any]:
    matrix, raw = _read(matrix_path)
    result = optimize(matrix, nominal_prior=prior, reference_candidate=reference, safety=safety)
    values = matrix["candidate_ev_by_model_chips"]
    solver_id, passive_id = "target_solver_seat0", "check_call_passive_seat0"
    crossings = []
    classifications = []
    if solver_id in next(iter(values.values())) and passive_id in next(iter(values.values())):
        for i, left in enumerate(sorted(values)):
            for right in sorted(values)[i + 1:]:
                # p samples the opponent model once before the hand.
                left0, left1 = values[left][solver_id], values[left][passive_id]
                right0, right1 = values[right][solver_id], values[right][passive_id]
                outcome = pairwise_threshold(left0, left1, right0, right1)
                classifications.append({"left_candidate": left, "right_candidate": right, **outcome})
                p = outcome["feasible_probability_crossing"]
                if p is not None:
                    ev = (1.0 - p) * left0 + p * left1
                    crossings.append({"left_candidate": left, "right_candidate": right,
                                      "passive_model_prior": p, "crossing_ev_chips": ev})
    result["two_model_break_even"] = {
        "solver_model_id": solver_id, "passive_model_id": passive_id,
        "semantics": "opponent model sampled once before hand",
        "pairwise_candidate_crossings": crossings,
        "pairwise_candidate_classifications": classifications,
        "historical_transfer_vs_argmax_crossing": next((row["passive_model_prior"]
            for row in crossings if {row["left_candidate"], row["right_candidate"]} ==
            {"certified_transfer", "target_category_argmax"}), None),
        "interpretation": "Crossings describe opponent-model prior changes; they are not hero policy mixture weights.",
    }
    repository_root = Path(__file__).resolve().parents[2]
    resolved_matrix_path = matrix_path.resolve()
    try:
        source_path = resolved_matrix_path.relative_to(repository_root).as_posix()
        path_scope = "repository_relative"
    except ValueError:
        source_path = resolved_matrix_path.name
        path_scope = "external_filename_only"
    result["source_matrix"] = {"path": source_path, "path_scope": path_scope,
                               "sha256": hashlib.sha256(raw).hexdigest(),
                               "schema": matrix.get("schema"),
                               "registry_revision": matrix.get("registry_revision", "historical-v1")}
    return result


def write_report(result: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    stem = "safety-constrained-economics-v1"
    (output_dir / f"{stem}.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    with (output_dir / f"{stem}.csv").open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["candidate", "complete_policy_mixture_weight", "nominal_ev_chips"])
        for candidate, weight in result.get("candidate_weights", {}).items():
            writer.writerow([candidate, weight, result["pure_policy_nominal_ev_chips"].get(candidate)])
    lines = ["# Safety-constrained finite-model selection", "",
             f"Status: **{result['status']}**.",
             f"Source matrix SHA-256: `{result.get('source_matrix', {}).get('sha256', 'not supplied')}`.",
             "Mixture weights select a complete policy before a hand. They are not opponent-model prior weights.", ""]
    if result.get("coverage_status") == "UNKNOWN":
        lines.append("Coverage: **UNKNOWN**; the source matrix does not provide explicit coverage metadata, so no coverage constraint was evaluated.")
        lines.append("")
    if result.get("unknown_complexity_candidates"):
        ineligible = "unknown_complexity_ineligible" in result.get(
            "constraints_applied", result.get("constraints", []))
        names = ", ".join(_markdown_label(c) for c in result["unknown_complexity_candidates"])
        consequence = (" They are ineligible under the declared cap." if ineligible
                       else " No intervention cap was applied.")
        lines += [f"No declared intervention cost: {names}.{consequence}", ""]
    if result.get("correction_note"):
        lines += [f"Correction: {result['correction_note']}", ""]
    if result["status"] == "FEASIBLE":
        lines += [f"Nominal expected EV: {result['expected_ev_chips']:.12f} chips.",
                  f"Worst-case candidate-relative regret: {result['worst_case_regret_chips_against_full_candidate_envelope']:.12f} chips.",
                  ("Expected changed-decision count: **UNKNOWN**." if result["complexity"] is None
                   else f"Expected changed-decision count: {result['complexity']:.12f}."), "",
                  "| Complete policy | Mixture weight |", "|---|---:|"]
        lines.extend(
            f"| {_markdown_label(candidate)} | {weight:.12f} |"
            for candidate, weight in result["candidate_weights"].items() if weight > 1e-12
        )
        lines += ["", "## Constraint slack", "", "| Constraint | Observed | Limit | Slack |", "|---|---:|---:|---:|"]
        lines.extend(f"| {row['constraint']} | {row['observed_lhs']:.12g} | {row['limit']:.12g} | {row['slack']:.12g} |"
                     for row in result["constraint_slack"])
    else:
        lines.append("The full finite-policy simplex is infeasible under the declared constraints.")
    lines += [""]
    if result["status"] == "FEASIBLE":
        lines += ["The primary result is globally optimal over the full finite candidate simplex, and every safety constraint is recomputed after optimization.",
                  "The two-policy-only result remains in JSON as a restricted comparison."]
    else:
        lines += ["No feasible policy mixture was found; no optimality or selected-policy claim is made."]
    lines += ["Opponent models are constructed finite scenarios and do not estimate real-world frequencies or profitability.", ""]
    (output_dir / f"{stem}.md").write_text("\n".join(lines))
    _write_frontier_svg(result, output_dir / f"{stem}.svg")


def _markdown_label(value: Any) -> str:
    label = html.escape(str(value), quote=False)
    return label.replace("|", "\\|").replace("`", "\\`")


def _write_frontier_svg(result: dict[str, Any], path: Path) -> None:
    points = result.get("pareto_frontier_expected_ev_regret_complexity", [])
    width, height, margin = 900, 520, 70
    xs = [p["expected_ev_chips"] for p in points] or [0.0, 1.0]
    ys = [p["worst_case_regret_chips"] for p in points] or [0.0, 1.0]
    xlo, xhi = min(xs), max(xs)
    ylo, yhi = min(ys), max(ys)
    xpad = max(0.1, (xhi - xlo) * 0.1)
    ypad = max(0.1, (yhi - ylo) * 0.1)
    xlo, xhi, ylo, yhi = xlo - xpad, xhi + xpad, ylo - ypad, yhi + ypad
    def px(value: float) -> float:
        return margin + (value - xlo) / (xhi - xlo) * (width - 2 * margin)
    def py(value: float) -> float:
        return height - margin - (value - ylo) / (yhi - ylo) * (height - 2 * margin)
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">',
             '<rect width="100%" height="100%" fill="white"/>',
             '<text x="450" y="28" text-anchor="middle" font-family="sans-serif" font-size="17">Finite-policy economic frontier</text>',
             f'<path d="M {margin} 50 V {height-margin} H {width-margin}" fill="none" stroke="#333"/>',
             f'<text x="450" y="{height-18}" text-anchor="middle" font-family="sans-serif" font-size="12">Nominal expected EV (chips)</text>',
             '<text x="18" y="260" transform="rotate(-90 18 260)" text-anchor="middle" font-family="sans-serif" font-size="12">Worst-case regret (chips)</text>']
    for point in points:
        x, y = px(point["expected_ev_chips"]), py(point["worst_case_regret_chips"])
        cost = "unknown" if point["complexity"] is None else f"{point['complexity']:.3g}"
        label = html.escape(f"{point['id']} c={cost}", quote=True)
        parts.append(f'<circle cx="{x:.2f}" cy="{y:.2f}" r="5" fill="#1769aa"/>')
        parts.append(f'<text x="{x+7:.2f}" y="{y-6:.2f}" font-family="sans-serif" font-size="9">{label}</text>')
    parts.append('</svg>')
    path.write_text("\n".join(parts) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--prior-json", type=Path, required=True)
    parser.add_argument("--reference-candidate", required=True)
    parser.add_argument("--safety-json", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = analyze(args.matrix, _json_loads(args.prior_json.read_text()),
                         args.reference_candidate, _json_loads(args.safety_json.read_text()))
    except (TypeError, ValueError, OSError) as error:
        print(json.dumps({"status": "INVALID_INPUT", "error": str(error)}), file=sys.stderr)
        return 2
    write_report(result, args.output_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
