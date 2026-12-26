"""Independent differential tests for the finite economic games.

The reference optimizers use SciPy HiGHS, independently of the production
simplex and vertex enumeration. Fixed seeds make every counterexample
replayable. No production calculation is used to construct expected values.
"""
import itertools
import os
import random
import sys
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from mixed_minimax_regret import solve_mixed_minimax_regret
from safety_constrained_economics import optimize

SEED = 55573203


def _solve_equalities(rows, rhs):
    """Solve a square system exactly, returning None for singular systems."""
    n = len(rhs)
    augmented = [[Fraction(x) for x in row] + [Fraction(value)]
                 for row, value in zip(rows, rhs)]
    for column in range(n):
        pivot = next((r for r in range(column, n) if augmented[r][column]), None)
        if pivot is None:
            return None
        augmented[column], augmented[pivot] = augmented[pivot], augmented[column]
        scale = augmented[column][column]
        augmented[column] = [value / scale for value in augmented[column]]
        for r in range(n):
            if r != column and augmented[r][column]:
                scale = augmented[r][column]
                augmented[r] = [a - scale * b for a, b in zip(augmented[r], augmented[column])]
    return [row[-1] for row in augmented]


def _vertex_linprog(c, *, A_ub, b_ub, A_eq, b_eq, bounds, method):
    """Independent exact vertex enumeration for these small nonnegative LPs.

    Each game has one normalization equality. Safety is bounded on the
    simplex, and minimax has a nonnegative epigraph variable with a finite
    optimum. Only these test problems are supported.
    """
    n = len(c)
    assert method == "highs" and len(A_eq) == len(b_eq) == 1
    assert bounds == (0, None) or bounds == [(0, None)] * n
    inequalities = [[Fraction(x) for x in row] for row in (A_ub or [])]
    limits = [Fraction(x) for x in (b_ub or [])]
    for i in range(n):
        inequalities.append([Fraction(-int(i == j)) for j in range(n)])
        limits.append(Fraction(0))
    equality = [Fraction(x) for x in A_eq[0]]
    objective = [Fraction(x) for x in c]
    best = None
    for active in itertools.combinations(range(len(inequalities)), n - 1):
        point = _solve_equalities([equality, *(inequalities[i] for i in active)],
                                  [b_eq[0], *(limits[i] for i in active)])
        if point is None or any(sum(a * x for a, x in zip(row, point)) > limit
                                for row, limit in zip(inequalities, limits)):
            continue
        value = sum(a * x for a, x in zip(objective, point))
        if best is None or value < best:
            best = value
    return SimpleNamespace(status=2 if best is None else 0, success=best is not None,
                           fun=None if best is None else float(best),
                           message="infeasible" if best is None else "optimal")


def _linprog():
    if os.environ.get("WAVE3_ORACLE_BACKEND") != "vertex":
        try:
            from scipy.optimize import linprog
        except ImportError:
            pass
        else:
            return linprog
    return _vertex_linprog


def _game(rng, index):
    count = 1 + index % 4
    model_count = 1 + (index // 4) % 3
    policies = [f"p{i}" for i in range(count)]
    models = [f"m{i}" for i in range(model_count)]
    values = {p: {m: rng.randrange(-8, 13) for m in models} for p in policies}
    raw_prior = [rng.randrange(0, 5) for _ in models]
    if not any(raw_prior):
        raw_prior[0] = 1
    prior = {m: Fraction(n, sum(raw_prior)) for m, n in zip(models, raw_prior)}
    cost = {p: rng.randrange(0, 5) for p in policies}
    coverage = {p: Fraction(rng.randrange(0, 5), 4) for p in policies}
    return policies, models, values, prior, cost, coverage


def test_safety_against_independent_lp_1000_games():
    linprog = _linprog()
    rng = random.Random(SEED)
    for index in range(1000):
        policies, models, values, prior, cost, coverage = _game(rng, index)
        ref = policies[0]
        safety = {}
        # Build independent inequalities in the form sum_i(w_i*a_i) <= b.
        rows = []
        bounds = []
        if index % 2:
            cap = rng.randrange(0, 18)
            safety["max_regret_chips"] = cap
            for m in models:
                oracle = max(values[p][m] for p in policies)
                rows.append([oracle - values[p][m] for p in policies])
                bounds.append(cap)
        if index % 3:
            m = models[index % len(models)]
            floor = rng.randrange(-9, 14)
            safety["minimum_ev_by_model_chips"] = {m: floor}
            rows.append([-values[p][m] for p in policies])
            bounds.append(-floor)
        if index % 5:
            m = models[(index + 1) % len(models)]
            downside = rng.randrange(0, 10)
            safety["max_downside_vs_reference_by_model_chips"] = {m: downside}
            rows.append([-values[p][m] for p in policies])
            bounds.append(downside - values[ref][m])
        if index % 7:
            cap = rng.randrange(0, 5)
            safety["max_interventions"] = cap
            rows.append([cost[p] for p in policies])
            bounds.append(cap)
        if index % 4:
            floor = Fraction(rng.randrange(0, 5), 4)
            safety["minimum_coverage"] = float(floor)
            rows.append([-float(coverage[p]) for p in policies])
            bounds.append(-float(floor))
        if index % 11:
            m = models[0]
            floor = rng.randrange(-9, 14)
            safety["frozen_solver_model_id"] = m
            safety["min_frozen_solver_ev_chips"] = floor
            rows.append([-values[p][m] for p in policies])
            bounds.append(-floor)
        expected = [sum(prior[m] * values[p][m] for m in models) for p in policies]
        oracle = linprog([-float(x) for x in expected], A_ub=rows or None,
                         b_ub=bounds or None, A_eq=[[1] * len(policies)],
                         b_eq=[1], bounds=(0, None), method="highs")
        report = optimize(
            {"candidate_ev_by_model_chips": values, "intervention_count": cost,
             "coverage": {p: float(coverage[p]) for p in policies}},
            nominal_prior={m: float(prior[m]) for m in models},
            reference_candidate=ref, safety=safety)
        case = f"seed={SEED} case={index} values={values} safety={safety}"
        if oracle.status == 2:
            assert report["status"] == "INFEASIBLE", case
            assert "candidate_weights" not in report, case
            continue
        assert oracle.success, (case, oracle.message)
        assert report["status"] == "FEASIBLE", case
        weights = [report["candidate_weights"][p] for p in policies]
        assert sum(weights) == pytest.approx(1, abs=1e-8), case
        assert min(weights) >= -1e-8, case
        assert all(sum(a * w for a, w in zip(row, weights)) <= b + 1e-8
                   for row, b in zip(rows, bounds)), case
        observed = sum(w * float(v) for w, v in zip(weights, expected))
        assert observed == pytest.approx(-oracle.fun, abs=1e-7), case
        assert report["expected_ev_chips"] == pytest.approx(observed, abs=1e-8), case
        per_model = {m: sum(w * values[p][m] for p, w in zip(policies, weights))
                     for m in models}
        for m in models:
            assert report["ev_by_model_chips"][m] == pytest.approx(per_model[m], abs=1e-8), case
        regret = max(max(values[p][m] for p in policies) - per_model[m] for m in models)
        assert report["worst_case_regret_chips_against_full_candidate_envelope"] == pytest.approx(regret, abs=1e-8), case


def test_minimax_against_independent_lp_350_games():
    linprog = _linprog()
    rng = random.Random(SEED + 1)
    for index in range(350):
        policies, models, values, _, _, _ = _game(rng, index)
        # LP variables are policy probabilities followed by the worst regret.
        oracle_values = {m: max(values[p][m] for p in policies) for m in models}
        rows = [[oracle_values[m] - values[p][m] for p in policies] + [-1]
                for m in models]
        oracle = linprog([0] * len(policies) + [1], A_ub=rows,
                         b_ub=[0] * len(models), A_eq=[[1] * len(policies) + [0]],
                         b_eq=[1], bounds=[(0, None)] * (len(policies) + 1),
                         method="highs")
        case = f"seed={SEED + 1} case={index} values={values}"
        assert oracle.success, (case, oracle.message)
        report = solve_mixed_minimax_regret(values)
        weights = report["candidate_weights"]
        assert sum(weights.values()) == pytest.approx(1, abs=1e-10), case
        assert min(weights.values()) >= 0, case
        regrets = {m: oracle_values[m] - sum(weights[p] * values[p][m] for p in policies)
                   for m in models}
        assert max(regrets.values()) == pytest.approx(oracle.fun, abs=1e-8), case
        assert report["worst_case_expected_regret_chips"] == pytest.approx(oracle.fun, abs=1e-8), case
        for m in models:
            assert report["expected_regret_by_model_chips"][m] == pytest.approx(regrets[m], abs=1e-8), case
        reversed_values = {p: dict(reversed(list(values[p].items()))) for p in reversed(policies)}
        assert solve_mixed_minimax_regret(reversed_values)["candidate_weights"] == weights, case


def test_probability_crossings_against_exact_rationals_1000_games():
    from economic_break_even import pairwise_threshold

    rng = random.Random(SEED + 2)
    for index in range(1000):
        a0, a1, b0, b1 = [rng.randrange(-20, 21) for _ in range(4)]
        d0, d1 = Fraction(a0 - b0), Fraction(a1 - b1)
        result = pairwise_threshold(a0, a1, b0, b1)
        case = f"seed={SEED + 2} case={index} endpoints={(a0, a1, b0, b1)}"
        if d0 == d1:
            assert result["crossing_status"] == ("IDENTICAL" if d0 == 0 else "PARALLEL"), case
            assert result["feasible_probability_crossing"] is None, case
            continue
        root = d0 / (d0 - d1)
        if 0 <= root <= 1:
            assert result["feasible_probability_crossing"] == pytest.approx(float(root), abs=1e-14), case
        else:
            assert result["crossing_status"] == "OUTSIDE_PROBABILITY_DOMAIN", case
            assert result["feasible_probability_crossing"] is None, case
        swapped = pairwise_threshold(b0, b1, a0, a1)
        assert swapped["crossing_status"] == result["crossing_status"], case
        assert swapped["feasible_probability_crossing"] == result["feasible_probability_crossing"], case
        reversed_models = pairwise_threshold(a1, a0, b1, b0)
        if 0 <= root <= 1:
            assert reversed_models["feasible_probability_crossing"] == pytest.approx(float(1 - root), abs=1e-14), case
