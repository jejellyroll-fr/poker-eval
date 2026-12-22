"""Independent vertex-enumeration oracle for finite mixed minimax regret.

This module intentionally does not import the campaign optimizer. It solves
the primal and dual LPs by separate exhaustive active-set enumerations, which
is practical for the small finite-model matrices in this research campaign.
"""

from __future__ import annotations

import decimal
import itertools
import math
from collections.abc import Mapping, Sequence
from typing import Any

MAX_ACTIVE_SETS_PER_SIDE = 250_000


def _solve_square(matrix: Sequence[Sequence[float]], vector: Sequence[float],
                  tol: float | None = None) -> list[float] | None:
    n = len(vector)
    if len(matrix) != n or any(len(row) != n for row in matrix):
        return None
    augmented = [[float(value) for value in row] + [float(vector[index])]
                 for index, row in enumerate(matrix)]
    for row in augmented:
        row_scale = max((abs(value) for value in row[:-1]), default=0.0)
        if row_scale == 0.0 or not math.isfinite(row_scale):
            return None
        for index in range(n + 1):
            row[index] /= row_scale
    threshold = tol if tol is not None else math.ulp(1.0) * max(1, n) * 32
    for column in range(n):
        pivot = max(range(column, n), key=lambda row: abs(augmented[row][column]))
        if abs(augmented[pivot][column]) <= threshold:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        scale = augmented[column][column]
        for item in range(column, n + 1):
            augmented[column][item] /= scale
        for row in range(n):
            if row == column:
                continue
            factor = augmented[row][column]
            if factor == 0:
                continue
            for item in range(column, n + 1):
                augmented[row][item] -= factor * augmented[column][item]
    return [augmented[row][n] for row in range(n)]


def _validate_matrix(candidate_evs: Mapping[str, Mapping[str, float]],
                     models: Sequence[str] | None = None) -> tuple[list[str], list[str], list[list[float]]]:
    if not isinstance(candidate_evs, Mapping) or not candidate_evs:
        raise ValueError("candidate EV matrix must be a nonempty mapping")
    candidates = sorted(candidate_evs)
    if any(not isinstance(candidate, str) or not candidate for candidate in candidates):
        raise ValueError("candidate IDs must be nonempty strings")
    if models is None:
        first = candidate_evs[candidates[0]]
        if not isinstance(first, Mapping) or not first:
            raise ValueError("each candidate must map models to finite EVs")
        model_ids = sorted(first)
    else:
        if not isinstance(models, Sequence) or isinstance(models, (str, bytes)):
            raise ValueError("model order must be a sequence")
        model_ids = list(models)
        if not model_ids or len(set(model_ids)) != len(model_ids):
            raise ValueError("model IDs must be nonempty and unique")
    if len(candidates) < 1 or len(model_ids) < 1:
        raise ValueError("at least one candidate and model are required")
    rows: list[list[float]] = []
    for candidate in candidates:
        values = candidate_evs[candidate]
        if not isinstance(values, Mapping) or set(values) != set(model_ids):
            raise ValueError("every candidate must have exactly the declared model columns")
        row: list[float] = []
        for model in model_ids:
            value = values[model]
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise TypeError("all candidate/model EVs must be finite real numbers")
            try:
                converted = float(value)
            except OverflowError as error:
                raise ValueError("all candidate/model EVs must be finite real numbers") from error
            if not math.isfinite(converted):
                raise ValueError("all candidate/model EVs must be finite real numbers")
            row.append(converted)
        rows.append(row)
    return candidates, model_ids, rows


def _satisfies(a_ub: Sequence[Sequence[float]], b_ub: Sequence[float],
               point: Sequence[float], tol: float) -> bool:
    return all(math.fsum(coefficient * value for coefficient, value in zip(row, point))
               <= rhs + tol for row, rhs in zip(a_ub, b_ub))


def independent_minimax_regret(candidate_evs: Mapping[str, Mapping[str, float]],
                               models: Sequence[str] | None = None,
                               feasibility_tol: float = 1e-9) -> dict[str, Any]:
    """Solve finite pure-candidate minimax regret and its distribution dual.

    Primal: minimize R over candidate mixture q, with
      best_m - sum_s q_s EV[s,m] <= R for every model m.
    Dual: maximize sum_m w_m best_m - t over model mixture w, with
      sum_m w_m EV[s,m] <= t for every candidate s.
    """
    candidates, model_ids, ev = _validate_matrix(candidate_evs, models)
    raw_ev = [row[:] for row in ev]
    n, k = len(candidates), len(model_ids)
    active_set_count = math.comb(n + k, n)
    if active_set_count > MAX_ACTIVE_SETS_PER_SIDE:
        raise ValueError(
            "matrix is too large for exhaustive independent oracle: "
            f"{n} candidates x {k} models requires {active_set_count} active sets "
            f"per side (limit {MAX_ACTIVE_SETS_PER_SIDE})"
        )

    # Subtract each model's best candidate and normalize the remaining regret
    # scale. Column shifts cancel from regret, while normalization makes
    # feasibility residuals independent of the units used by callers.
    best_decimal = [max(decimal.Decimal.from_float(ev[candidate][model])
                        for candidate in range(n)) for model in range(k)]
    regret_decimal = [[best_decimal[model] - decimal.Decimal.from_float(ev[candidate][model])
                       for model in range(k)] for candidate in range(n)]
    objective_scale = max((value for row in regret_decimal for value in row),
                          default=decimal.Decimal(0))
    if objective_scale > 0:
        regret = [[float(value / objective_scale) for value in row]
                  for row in regret_decimal]
    else:
        regret = [[0.0] * k for _ in range(n)]
    # Work in normalized regret units. The primal and dual enumerations below
    # remain independent of the production optimizer.
    ev = [[-value for value in row] for row in regret]
    best = [0.0] * k

    def chips(value: float, label: str) -> float:
        try:
            result = float(decimal.Decimal.from_float(value) * objective_scale)
        except (OverflowError, decimal.InvalidOperation) as error:
            raise ValueError(f"{label} is outside the finite chip range") from error
        if not math.isfinite(result):
            raise ValueError(f"{label} is outside the finite chip range")
        return result

    def finite_decimal(value: decimal.Decimal, label: str) -> float:
        try:
            result = float(value)
        except OverflowError as error:
            raise ValueError(f"{label} is outside the finite chip range") from error
        if not math.isfinite(result):
            raise ValueError(f"{label} is outside the finite chip range")
        return result

    # Primal vertices: equality sum(q)=1, and choose n active constraints from
    # the k regret bounds plus n nonnegativity bounds.
    primal_constraints: list[tuple[list[float], float]] = []
    for model in range(k):
        primal_constraints.append(([-ev[candidate][model] for candidate in range(n)] + [-1.0],
                                   -best[model]))
    for candidate in range(n):
        row = [0.0] * (n + 1)
        row[candidate] = -1.0
        primal_constraints.append((row, 0.0))
    primal_best: tuple[float, list[float]] | None = None
    equality = [1.0] * n + [0.0]
    for active in itertools.combinations(range(k + n), n):
        equations = [equality] + [primal_constraints[index][0] for index in active]
        rhs = [1.0] + [primal_constraints[index][1] for index in active]
        point = _solve_square(equations, rhs)
        if point is None or not _satisfies([row for row, _ in primal_constraints],
                                           [rhs for _, rhs in primal_constraints], point,
                                           feasibility_tol):
            continue
        q = point[:n]
        if min(q) < -feasibility_tol:
            continue
        if primal_best is None or point[-1] < primal_best[0]:
            primal_best = (point[-1], point)
    if primal_best is None:
        raise ValueError("primal active-set enumeration found no feasible vertex")

    # Dual vertices: equality sum(w)=1, and choose k active constraints from
    # n candidate payoff bounds plus k nonnegative bounds.
    dual_constraints: list[tuple[list[float], float]] = []
    for candidate in range(n):
        dual_constraints.append((ev[candidate] + [-1.0], 0.0))
    for model in range(k):
        row = [0.0] * (k + 1)
        row[model] = -1.0
        dual_constraints.append((row, 0.0))
    dual_best: tuple[float, list[float]] | None = None
    dual_equality = [1.0] * k + [0.0]
    for active in itertools.combinations(range(n + k), k):
        equations = [dual_equality] + [dual_constraints[index][0] for index in active]
        rhs = [1.0] + [dual_constraints[index][1] for index in active]
        point = _solve_square(equations, rhs)
        if point is None or not _satisfies([row for row, _ in dual_constraints],
                                           [rhs for _, rhs in dual_constraints], point,
                                           feasibility_tol):
            continue
        w = point[:k]
        if min(w) < -feasibility_tol:
            continue
        value = math.fsum(w[model] * best[model] for model in range(k)) - point[-1]
        if dual_best is None or value > dual_best[0]:
            dual_best = (value, point)
    if dual_best is None:
        raise ValueError("dual active-set enumeration found no feasible vertex")

    primal_value, primal_point = primal_best
    _, dual_point = dual_best
    weights = [max(0.0, value) for value in primal_point[:n]]
    model_weights = [max(0.0, value) for value in dual_point[:k]]
    p_sum = math.fsum(weights)
    d_sum = math.fsum(model_weights)
    if p_sum <= 0 or d_sum <= 0:
        raise ValueError("active-set solution has invalid simplex mass")
    weights = [value / p_sum for value in weights]
    model_weights = [value / d_sum for value in model_weights]
    expected_regret_normalized = [math.fsum(
        weights[c] * regret[c][model] for c in range(n)
    ) for model in range(k)]
    pure_regret_normalized = [max(regret[candidate]) for candidate in range(n)]
    dual_candidate_payoffs_decimal = [sum(
        (decimal.Decimal.from_float(model_weights[model])
         * decimal.Decimal.from_float(raw_ev[candidate][model]) for model in range(k)),
        decimal.Decimal(0),
    ) for candidate in range(n)]
    dual_candidate_payoffs = [finite_decimal(value, "dual candidate payoff")
                              for value in dual_candidate_payoffs_decimal]
    dual_t = max(dual_candidate_payoffs_decimal)
    dual_reference = sum((decimal.Decimal.from_float(model_weights[model])
                          * best_decimal[model] for model in range(k)),
                         decimal.Decimal(0))
    dual_value_check = finite_decimal(dual_reference - dual_t, "dual bound")
    primal_value_chips = chips(primal_value, "primal objective")
    return {
        "candidates": candidates,
        "models": model_ids,
        "candidate_weights": dict(zip(candidates, weights)),
        "worst_case_expected_regret": chips(max(expected_regret_normalized), "worst-case regret"),
        "per_model_expected_regret": dict(zip(
            model_ids, (chips(value, "per-model regret") for value in expected_regret_normalized)
        )),
        "pure_candidate_worst_case_regret": dict(zip(
            candidates, (chips(value, "pure-candidate regret") for value in pure_regret_normalized)
        )),
        "dual_model_weights": dict(zip(model_ids, model_weights)),
        "dual_candidate_payoffs": dict(zip(candidates, dual_candidate_payoffs)),
        "dual_upper_bound": dual_value_check,
        "strong_duality_gap": primal_value_chips - dual_value_check,
        "simplex_residual": {"candidate": p_sum - 1.0, "model": d_sum - 1.0},
    }
