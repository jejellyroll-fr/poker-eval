"""Independent vertex-enumeration oracle for finite mixed minimax regret.

This module intentionally does not import the campaign optimizer. It solves
the primal and dual LPs by separate exhaustive active-set enumerations, which
is practical for the small finite-model matrices in this research campaign.
"""

from __future__ import annotations

import itertools
import math
from collections.abc import Mapping, Sequence
from fractions import Fraction
from typing import Any

# Exact enumeration costs about a millisecond per active set: 9x9 (48,620 sets)
# takes under a minute.
MAX_ACTIVE_SETS_PER_SIDE = 50_000


def _solve_square(matrix: Sequence[Sequence[Fraction]],
                  vector: Sequence[Fraction]) -> list[Fraction] | None:
    """Exact Gauss-Jordan elimination; ``None`` only for a singular system."""
    n = len(vector)
    if len(matrix) != n or any(len(row) != n for row in matrix):
        return None
    augmented = [list(row) + [vector[index]] for index, row in enumerate(matrix)]
    for column in range(n):
        pivot = next((row for row in range(column, n) if augmented[row][column]), None)
        if pivot is None:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        inverse = 1 / augmented[column][column]
        augmented[column] = [value * inverse if value else value for value in augmented[column]]
        for row in range(n):
            factor = augmented[row][column]
            if row == column or not factor:
                continue
            augmented[row] = [value - factor * other if other else value
                              for value, other in zip(augmented[row], augmented[column])]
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


def _satisfies(a_ub: Sequence[Sequence[Fraction]], b_ub: Sequence[Fraction],
               point: Sequence[Fraction]) -> bool:
    return all(sum(coefficient * value for coefficient, value in zip(row, point) if coefficient)
               <= rhs for row, rhs in zip(a_ub, b_ub))


def _active_set_vertex(constraints: Sequence[Sequence[int]], size: int,
                       active: Sequence[int]) -> list[Fraction] | None:
    """Solve the vertex of one active set of ``{x >= 0, sum(x) = 1, rows(x, t) <= 0}``.

    ``constraints`` holds the rows over ``(x, t)``; indices past them in
    ``active`` are the bounds ``x[i] = 0``. Those variables are substituted out,
    which only shrinks the system, and the point is returned over all of ``x``.
    """
    pinned = {index - len(constraints) for index in active if index >= len(constraints)}
    free = [index for index in range(size) if index not in pinned]
    equations = [[Fraction(1)] * len(free) + [Fraction(0)]]
    for index in active:
        if index < len(constraints):
            row = constraints[index]
            equations.append([Fraction(row[item]) for item in free] + [Fraction(row[size])])
    solution = _solve_square(equations, [Fraction(1)] + [Fraction(0)] * (len(equations) - 1))
    if solution is None:
        return None
    point = [Fraction(0)] * size + [solution[-1]]
    for position, item in enumerate(free):
        point[item] = solution[position]
    return point


def independent_minimax_regret(candidate_evs: Mapping[str, Mapping[str, float]],
                               models: Sequence[str] | None = None, *,
                               exact_certificate: bool = False) -> dict[str, Any]:
    """Solve finite pure-candidate minimax regret and its distribution dual.

    Primal: minimize R over candidate mixture q, with
      best_m - sum_s q_s EV[s,m] <= R for every model m.
    Dual: maximize sum_m w_m best_m - t over model mixture w, with
      sum_m w_m EV[s,m] <= t for every candidate s.

    Both sides use exact rational arithmetic over the declared binary64 EVs, so
    there is no feasibility tolerance that an outlier payoff could distort, no
    candidate is pruned, and the duality gap must be exactly zero.
    """
    candidates, model_ids, ev = _validate_matrix(candidate_evs, models)
    n, k = len(candidates), len(model_ids)
    active_set_count = math.comb(n + k, n)
    if active_set_count > MAX_ACTIVE_SETS_PER_SIDE:
        raise ValueError(
            "matrix is too large for exhaustive independent oracle: "
            f"{n} candidates x {k} models requires {active_set_count} active sets "
            f"per side (limit {MAX_ACTIVE_SETS_PER_SIDE})"
        )

    raw_ev = [[Fraction(value) for value in row] for row in ev]
    best_raw = [max(raw_ev[candidate][model] for candidate in range(n)) for model in range(k)]
    regret = [[best_raw[model] - raw_ev[candidate][model] for model in range(k)]
              for candidate in range(n)]

    def chips(value: Fraction, label: str) -> float:
        try:
            return float(value)
        except OverflowError as error:
            raise ValueError(f"{label} is outside the finite chip range") from error

    pure_regret = [chips(max(row), "pure-candidate regret") for row in regret]
    # One common denominator makes every constraint integral; t scales with it.
    unit = math.lcm(*(value.denominator for row in regret for value in row))
    scaled = [[value.numerator * (unit // value.denominator) for value in row] for row in regret]

    def best_vertex(constraints: list[list[int]], size: int) -> list[Fraction] | None:
        """Feasible vertex with minimal t over every active set of this side."""
        best: list[Fraction] | None = None
        for active in itertools.combinations(range(len(constraints) + size), size):
            point = _active_set_vertex(constraints, size, active)
            if point is None or (best is not None and point[size] >= best[size]):
                continue
            if (all(value >= 0 for value in point[:size])
                    and all(sum(coefficient * value for coefficient, value in zip(row, point)) <= 0
                            for row in constraints)):
                best = point
        return best

    # Primal: regret of the candidate mixture in every model is at most t.
    primal_best = best_vertex(
        [[scaled[candidate][model] for candidate in range(n)] + [-1] for model in range(k)], n)
    if primal_best is None:
        raise ValueError("primal active-set enumeration found no feasible vertex")

    # Dual: against the model mixture every candidate has regret at least -t.
    dual_best = best_vertex(
        [[-value for value in scaled[candidate]] + [-1] for candidate in range(n)], k)
    if dual_best is None:
        raise ValueError("dual active-set enumeration found no feasible vertex")

    weights = primal_best[:n]
    model_weights = dual_best[:k]
    expected_regret = [sum(weights[c] * regret[c][model] for c in range(n)) for model in range(k)]
    dual_candidate_payoffs = [sum(model_weights[model] * raw_ev[candidate][model]
                                  for model in range(k)) for candidate in range(n)]
    dual_value = (sum(model_weights[model] * best_raw[model] for model in range(k))
                  - max(dual_candidate_payoffs))
    primal_value = max(expected_regret)
    if primal_value != dual_value:
        raise ValueError("strong duality failed: primal and dual optima differ")
    result = {
        "candidates": candidates,
        "models": model_ids,
        "candidate_weights": {name: float(value) for name, value in zip(candidates, weights)},
        "worst_case_expected_regret": chips(primal_value, "worst-case regret"),
        "per_model_expected_regret": {
            name: chips(value, "per-model regret")
            for name, value in zip(model_ids, expected_regret)
        },
        "pure_candidate_worst_case_regret": dict(zip(candidates, pure_regret)),
        "dual_model_weights": {name: float(value) for name, value in zip(model_ids, model_weights)},
        "dual_candidate_payoffs": {
            name: chips(value, "dual candidate payoff")
            for name, value in zip(candidates, dual_candidate_payoffs)
        },
        "dual_upper_bound": chips(dual_value, "dual bound"),
        "strong_duality_gap": chips(primal_value - dual_value, "duality gap"),
        "simplex_residual": {"candidate": float(sum(weights) - 1),
                             "model": float(sum(model_weights) - 1)},
    }
    if exact_certificate:
        result["exact_certificate"] = {
            "dual_model_weights": {name: str(value) for name, value in zip(model_ids, model_weights)},
            "regret_chips": str(primal_value),
        }
    return result
