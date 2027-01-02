#!/usr/bin/env python3
"""Exact bounded selection over complete policies under finite-model EV floors."""

import argparse
import itertools
import json
import math
import sys
from fractions import Fraction
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from expanded_minimax_analysis import load_matrix
from minimax_json import decode_json_object, publish_new_json

LIMIT = 200_000


def number(value):
    if isinstance(value, Fraction):
        return value
    if type(value) not in (int, float):
        raise ValueError("expected a finite number")
    try:
        if not math.isfinite(value):
            raise ValueError("expected a finite number")
    except OverflowError as error:
        raise ValueError("expected a finite number") from error
    return Fraction(value)


def solve_square(rows, rhs):
    n = len(rhs)
    if len(rows) != n or any(len(row) != n for row in rows):
        return None
    a = [list(map(Fraction, row)) + [Fraction(value)] for row, value in zip(rows, rhs)]
    for col in range(n):
        pivot = next((i for i in range(col, n) if a[i][col]), None)
        if pivot is None:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        scale = a[col][col]
        a[col] = [v / scale for v in a[col]]
        for i in range(n):
            if i != col and a[i][col]:
                factor = a[i][col]
                a[i] = [v - factor * w for v, w in zip(a[i], a[col])]
    return [row[-1] for row in a]


def prepare(matrix, prior, constraints):
    if not isinstance(matrix, dict) or not matrix:
        raise ValueError("candidate matrix must be nonempty")
    if any(not isinstance(c, str) or not c or not isinstance(row, dict) for c, row in matrix.items()):
        raise ValueError("invalid candidate")
    candidates = sorted(matrix)
    if not matrix[candidates[0]] or any(not isinstance(m, str) or not m for m in matrix[candidates[0]]):
        raise ValueError("invalid models")
    models = sorted(matrix[candidates[0]])
    if len(candidates) > 12 or len(models) > 12:
        raise ValueError("selection is bounded to twelve candidates and models")
    if any(set(matrix[c]) != set(models) for c in candidates):
        raise ValueError("incomplete matrix")
    ev = {c: {m: number(matrix[c][m]) for m in models} for c in candidates}
    if not isinstance(prior, dict) or set(prior) != set(models):
        raise ValueError("prior must cover exactly the model IDs")
    weights = {m: number(prior[m]) for m in models}
    total = sum(weights.values())
    if min(weights.values()) < 0 or abs(total - 1) > Fraction(1, 10**12):
        raise ValueError("prior must be a probability distribution")
    weights = {m: w / total for m, w in weights.items()}
    if not isinstance(constraints, list):
        raise ValueError("constraints must be a list")
    floors = {}
    best = {m: max(ev[c][m] for c in candidates) for m in models}

    def floor(model, value):
        if not isinstance(model, str) or model not in ev[candidates[0]]:
            raise ValueError("unknown constraint model")
        floors[model] = max(floors.get(model, value), value)

    for spec in constraints:
        if not isinstance(spec, dict):
            raise ValueError("invalid constraint")
        kind = spec.get("type")
        if kind == "max_regret" and set(spec) == {"type", "value"}:
            value = number(spec["value"])
            if value < 0:
                raise ValueError("negative regret limit")
            for m in models:
                floor(m, best[m] - value)
        elif kind == "min_ev" and set(spec) == {"type", "model", "value"}:
            floor(spec["model"], number(spec["value"]))
        elif kind == "max_downside" and set(spec) == {"type", "model", "reference", "value"}:
            model, reference, value = spec["model"], spec["reference"], number(spec["value"])
            if (not isinstance(model, str) or not isinstance(reference, str)
                    or model not in models or reference not in ev or value < 0):
                raise ValueError("invalid downside constraint")
            floor(model, ev[reference][model] - value)
        else:
            raise ValueError("unknown or malformed constraint")
    nominal = {c: sum(weights[m] * ev[c][m] for m in models) for c in candidates}
    # A weakly dominated row cannot improve any floor or the nonnegative-prior objective.
    active = [c for c in candidates if not any(
        all(ev[d][m] >= ev[c][m] for m in models)
        and (any(ev[d][m] > ev[c][m] for m in models)
             or (d < c and all(ev[d][m] == ev[c][m] for m in models)))
        for d in candidates if d != c)]
    return candidates, models, ev, weights, dict(sorted(floors.items())), nominal, active


def solve(matrix, prior, constraints):
    candidates, models, ev, weights, floors, nominal, active = prepare(matrix, prior, constraints)
    limits = list(floors)
    work = sum(math.comb(len(active), k) * math.comb(len(limits), k - 1)
               for k in range(1, min(len(active), len(limits) + 1) + 1))
    if work > LIMIT:
        raise ValueError(f"primal vertex budget exceeded: {work} > {LIMIT}")
    best = None
    checked = 0
    for size in range(1, min(len(active), len(limits) + 1) + 1):
        for support in itertools.combinations(active, size):
            for tight in itertools.combinations(limits, size - 1):
                checked += 1
                q = solve_square([[Fraction(1)] * size] + [[ev[c][m] for c in support] for m in tight],
                                 [Fraction(1)] + [floors[m] for m in tight])
                if q is None or min(q) < 0 or any(
                        sum(w * ev[c][m] for c, w in zip(support, q)) < floor
                        for m, floor in floors.items()):
                    continue
                full = tuple(dict(zip(support, q)).get(c, Fraction(0)) for c in candidates)
                objective = sum(w * nominal[c] for c, w in zip(candidates, full))
                if best is None or objective > best[0] or (objective == best[0] and full < best[1]):
                    best = objective, full
    common = {"schema": "pe-safety-constrained-selection/v1",
              "semantics": "sample_complete_policy_once_before_hand_then_keep_fixed",
              "prior": {m: str(w) for m, w in weights.items()},
              "ev_floors_chips": {m: str(v) for m, v in floors.items()},
              "primal_vertices_checked": checked, "nondominated_candidates": active}
    if best is None:
        return {**common, "status": "infeasible",
                "certificate": "exhaustive_exact_vertex_enumeration_on_compact_simplex"}
    objective, full = best
    q = dict(zip(candidates, full))
    tight_models = [m for m in limits if sum(q[c] * ev[c][m] for c in candidates) == floors[m]]
    dual_work = sum(math.comb(len(tight_models), k) * math.comb(len(active), k + 1)
                    for k in range(min(len(tight_models), len(active) - 1) + 1))
    if dual_work > LIMIT:
        raise ValueError(f"dual certificate budget exceeded: {dual_work} > {LIMIT}")
    dual = None
    for size in range(min(len(tight_models), len(active) - 1) + 1):
        for support in itertools.combinations(tight_models, size):
            for tight in itertools.combinations(active, size + 1):
                solution = solve_square([[-ev[c][m] for m in support] + [Fraction(1)] for c in tight],
                                        [nominal[c] for c in tight])
                if solution is None or min(solution[:-1], default=Fraction(0)) < 0:
                    continue
                y, z = dict(zip(support, solution[:-1])), solution[-1]
                if any(z < nominal[c] + sum(y[m] * ev[c][m] for m in support) for c in candidates):
                    continue
                bound = z - sum(y[m] * floors[m] for m in support)
                if bound == objective:
                    dual = y, z, bound
                    break
            if dual is not None:
                break
        if dual is not None:
            break
    if dual is None:
        raise ValueError("could not construct an exact dual certificate within budget")
    y, z, bound = dual
    model_ev = {m: sum(q[c] * ev[c][m] for c in candidates) for m in models}
    result = {**common, "status": "optimal", "weights": {c: str(v) for c, v in q.items()},
              "active_constraint_models": tight_models,
              "nominal_ev_chips": str(objective), "ev_by_model_chips": {m: str(v) for m, v in model_ev.items()},
              "regret_by_model_chips": {m: str(max(ev[c][m] for c in candidates) - model_ev[m]) for m in models},
              "constraint_slack_chips": {m: str(model_ev[m] - floors[m]) for m in limits},
              "dual": {"multipliers": {m: str(v) for m, v in y.items()}, "simplex_offset": str(z),
                       "upper_bound_chips": str(bound), "gap_chips": "0"}}
    verify_certificate(matrix, prior, constraints, result)
    return result


def verify_certificate(matrix, prior, constraints, result):
    candidates, models, ev, _, floors, nominal, _ = prepare(matrix, prior, constraints)
    if result.get("status") != "optimal" or set(result["weights"]) != set(candidates):
        raise ValueError("invalid primal certificate")
    q = {c: Fraction(v) for c, v in result["weights"].items()}
    if min(q.values()) < 0 or sum(q.values()) != 1:
        raise ValueError("invalid simplex weights")
    if any(sum(q[c] * ev[c][m] for c in candidates) < floor for m, floor in floors.items()):
        raise ValueError("primal constraint violation")
    y = {m: Fraction(v) for m, v in result["dual"]["multipliers"].items()}
    z = Fraction(result["dual"]["simplex_offset"])
    if not set(y) <= set(floors) or any(v < 0 for v in y.values()):
        raise ValueError("invalid dual multipliers")
    if any(z < nominal[c] + sum(y[m] * ev[c][m] for m in y) for c in candidates):
        raise ValueError("dual constraint violation")
    primal = sum(q[c] * nominal[c] for c in candidates)
    dual = z - sum(y[m] * floors[m] for m in y)
    if primal != dual or Fraction(result["nominal_ev_chips"]) != primal or Fraction(
            result["dual"]["upper_bound_chips"]) != dual:
        raise ValueError("nonzero or inconsistent duality gap")
    values = {m: sum(q[c] * ev[c][m] for c in candidates) for m in models}
    if (result["ev_by_model_chips"] != {m: str(v) for m, v in values.items()}
            or result["regret_by_model_chips"] != {
                m: str(max(ev[c][m] for c in candidates) - values[m]) for m in models}
            or result["constraint_slack_chips"] != {m: str(values[m] - f) for m, f in floors.items()}
            or result["active_constraint_models"] != [m for m, f in floors.items() if values[m] == f]
            or Fraction(result["dual"]["gap_chips"]) != 0):
        raise ValueError("inconsistent reported values")
    return True


def frontier(matrix, prior, reference, adverse):
    """Generate the complete three-objective upper image by bounded enumeration.

    Coordinates are nominal EV (maximize), worst regret and reference downside
    (minimize). The convex hull plus the two positive risk rays and negative
    EV ray gives the attainable upper image. Some generators are redundant.
    """
    candidates, models, ev, _, _, nominal, active = prepare(matrix, prior, [])
    if (reference not in candidates or not isinstance(adverse, list) or not adverse
            or any(not isinstance(m, str) or m not in models for m in adverse)
            or len(set(adverse)) != len(adverse)):
        raise ValueError("invalid frontier reference or adverse models")
    best = {m: max(ev[c][m] for c in candidates) for m in models}
    rows = [([best[m] - ev[c][m] for c in active], -1, 0, "regret") for m in models]
    rows += [([ev[reference][m] - ev[c][m] for c in active], 0, -1, "downside")
             for m in sorted(adverse)]
    rows.append(([Fraction(0)] * len(active), 0, -1, "downside"))
    work = sum(math.comb(len(active), k) * math.comb(len(rows), k + 1)
               for k in range(1, min(len(active), len(rows) - 1) + 1))
    if work > LIMIT:
        raise ValueError(f"frontier vertex budget exceeded: {work} > {LIMIT}")
    points = {}
    for size in range(1, min(len(active), len(rows) - 1) + 1):
        for support in itertools.combinations(range(len(active)), size):
            for selected in itertools.combinations(rows, size + 1):
                equations = [[Fraction(1)] * size + [0, 0]]
                equations += [[row[i] for i in support] + [r, d] for row, r, d, _ in selected]
                solution = solve_square(equations, [1] + [0] * (size + 1))
                if solution is None or min(solution[:size]) < 0:
                    continue
                q, regret, downside = solution[:size], solution[-2], solution[-1]
                if any(sum(w * row[i] for i, w in zip(support, q)) + r * regret + d * downside > 0
                       for row, r, d, _ in rows):
                    continue
                value = sum(w * nominal[active[i]] for i, w in zip(support, q))
                key = (regret, downside, value)
                mix = {active[i]: str(w) for i, w in zip(support, q) if w}
                if key not in points or sorted(mix.items()) < sorted(points[key].items()):
                    points[key] = mix
    raw_count = len(points)
    points = {p: mix for p, mix in points.items() if not any(
        r <= p[0] and d <= p[1] and n >= p[2] and (r, d, n) != p
        for r, d, n in points)}
    return {"semantics": "convex_hull_plus_positive_risk_and_negative_ev_rays",
            "reference": reference, "adverse_models": sorted(adverse),
            "enumerated_systems": work, "distinct_vertices_before_dominance_filter": raw_count,
            "generators": [{"max_regret_chips": str(r), "max_downside_chips": str(d),
                            "nominal_ev_chips": str(n), "weights": points[(r, d, n)]}
                           for r, d, n in sorted(points)]}


def evaluate(matrix, prior, weights, reference=None, adverse=None):
    candidates, models, ev, _, _, nominal, _ = prepare(matrix, prior, [])
    if not isinstance(weights, dict) or not weights or not set(weights) <= set(candidates):
        raise ValueError("invalid mixture")
    try:
        if any(isinstance(v, bool) or not isinstance(v, (int, float, str, Fraction))
               for v in weights.values()):
            raise ValueError("invalid mixture")
        q = {c: Fraction(weights.get(c, 0)) for c in candidates}
    except (ValueError, OverflowError, ZeroDivisionError) as error:
        raise ValueError("invalid mixture") from error
    total = sum(q.values())
    if abs(total - 1) > Fraction(1, 10**12) or min(q.values()) < 0:
        raise ValueError("mixture weights must form a probability distribution")
    q = {c: w / total for c, w in q.items()}
    if reference is None:
        if adverse is not None:
            raise ValueError("adverse models require a reference")
    elif (not isinstance(reference, str) or reference not in candidates
          or not isinstance(adverse, list) or not adverse
          or any(not isinstance(m, str) or m not in models for m in adverse)
          or len(set(adverse)) != len(adverse)):
        raise ValueError("invalid reference or adverse models")
    values = {m: sum(q[c] * ev[c][m] for c in candidates) for m in models}
    result = {"weights": {c: str(v) for c, v in q.items()},
            "nominal_ev_chips": str(sum(q[c] * nominal[c] for c in candidates)),
            "max_regret_chips": str(max(max(ev[c][m] for c in candidates) - values[m] for m in models))}
    if reference is not None:
        result["max_downside_chips"] = str(max(Fraction(0), *(ev[reference][m] - values[m] for m in adverse)))
    return result


def build_report(matrix_path, config_path):
    import hashlib
    from mixed_minimax_regret import solve_mixed_minimax_regret

    raw_config = config_path.read_bytes()
    config = decode_json_object(raw_config)
    if set(config) != {"schema", "matrix_sha256", "priors", "scenarios", "frontier"} or config["schema"] != "pe-safety-selection-config/v1":
        raise ValueError("unsupported selection configuration")
    matrix, provenance = load_matrix(matrix_path)
    if provenance["sha256"] != config["matrix_sha256"]:
        raise ValueError("matrix digest differs from the frozen configuration")
    if not isinstance(config["priors"], dict) or not config["priors"] or not isinstance(config["scenarios"], dict) or not config["scenarios"]:
        raise ValueError("missing priors or scenarios")
    if not isinstance(config["frontier"], dict) or set(config["frontier"]) != {"reference", "adverse_models"}:
        raise ValueError("invalid frontier configuration")
    pure = min(matrix, key=lambda c: (max(max(Fraction(row[m]) for row in matrix.values()) - Fraction(matrix[c][m])
                                           for m in matrix[c]), c))
    mixed = solve_mixed_minimax_regret(matrix)
    reports = {}
    for name, prior in sorted(config["priors"].items()):
        candidates, models, ev, weights, _, nominal, _ = prepare(matrix, prior, [])
        best = min(candidates, key=lambda c: (-nominal[c], c))
        selections = {scenario: solve(matrix, prior, constraints)
                      for scenario, constraints in sorted(config["scenarios"].items())}
        surface = frontier(matrix, prior, config["frontier"]["reference"], config["frontier"]["adverse_models"])
        def comparison(q):
            return evaluate(matrix, prior, q, config["frontier"]["reference"], config["frontier"]["adverse_models"])

        generator = min(surface["generators"], key=lambda g: (
            Fraction(g["max_regret_chips"]), -Fraction(g["nominal_ev_chips"]), sorted(g["weights"].items())))
        exact_mixed = comparison(generator["weights"])
        if not math.isclose(float(Fraction(exact_mixed["max_regret_chips"])),
                            mixed["worst_case_expected_regret_chips"], rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError("independent minimax check differs")
        reports[name] = {
            "nominal": comparison({best: 1}),
            "pure_minimax": comparison({pure: 1}),
            "mixed_minimax": exact_mixed,
            "independent_minimax_check_chips": mixed["worst_case_expected_regret_chips"],
            "safety_selections": selections,
            "frontier": surface,
        }
    if hashlib.sha256(matrix_path.read_bytes()).hexdigest() != provenance["sha256"]:
        raise ValueError("matrix changed during analysis")
    return {"schema": "pe-safety-selection-report/v1", "units": "chips",
            "source": provenance, "config_sha256": hashlib.sha256(raw_config).hexdigest(),
            "configuration": config, "results": reports,
            "limitations": ["Finite frozen candidate and opponent sets only.",
                            "Randomization chooses one complete policy before each hand.",
                            "No held-out context is evaluated by this retrospective matrix.",
                            "Frontier generators may be redundant; the upper boundary is the Pareto frontier.",
                            "No production default or equilibrium guarantee."]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--matrix", type=Path, required=True)
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = build_report(args.matrix, args.config)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    try:
        publish_new_json(args.output, report)
    except (OSError, ValueError) as error:
        parser.error(f"cannot publish report to a fresh path: {error}")


if __name__ == "__main__":
    main()
