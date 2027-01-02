"""Attainable root EV ranges for one continuation across fixed upstream scenarios."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations, permutations
from pathlib import Path

from . import joint_reach
from .profile_comparison import serial
from .shared_policy import fixture_scenarios, solve
from .weighted import specification
from .oracle import evaluate


def determinant(matrix):
    n = len(matrix)
    return sum(((-1) ** sum(p[i] > p[j] for i in range(n) for j in range(i + 1, n)))
               * product(matrix[i][p[i]] for i in range(n)) for p in permutations(range(n)))


def product(values):
    result = F(1)
    for value in values:
        result *= value
    return result


def certify(rows, target, policy, objective_index, maximize):
    """Find a dual bound independently of the primal vertex enumeration."""
    d = len(rows)
    if not 1 <= d <= 3:
        raise ValueError("requires one to three scenarios")
    if type(objective_index) is not int or not 0 <= objective_index < d:
        raise ValueError("invalid objective scenario index")
    keys = [(r.key, r.actions) for r in rows[0]]
    if any([(r.key, r.actions) for r in scenario] != keys for scenario in rows):
        raise ValueError("scenario rows differ")
    if any(evaluate(scenario, policy)[1] != target for scenario in rows):
        raise ValueError("infeasible witness")
    objective = rows[objective_index]
    total = sum(r.weight for r in objective)
    sign = 1 if maximize else -1
    # Each equality has right-hand side zero after subtracting the target.
    values, constraints = [], []
    for i, row in enumerate(objective):
        values.append([sign * row.weight * v / total for v in row.values])
        constraints.append([[scenario[i].weight * (int(a == "fold") - target)
                             for scenario in rows] for a in row.actions])
    planes = []
    for v, c in zip(values, constraints):
        for a, b in combinations(range(len(v)), 2):
            planes.append(([c[a][j] - c[b][j] for j in range(d)], v[a] - v[b]))
    # Coordinate planes also cover lower-dimensional dual optima.
    planes.extend(([F(i == j) for j in range(d)], F(0)) for i in range(d))
    achieved = sign * evaluate(objective, policy)[0]
    for selected in combinations(planes, d):
        matrix = [p[0] for p in selected]
        det = determinant(matrix)
        if not det:
            continue
        rhs = [p[1] for p in selected]
        multipliers = [determinant([[rhs[i] if j == col else matrix[i][j]
                                    for j in range(d)] for i in range(d)]) / det for col in range(d)]
        bound = sum(max(v[a] - sum(x*y for x, y in zip(multipliers, c[a]))
                        for a in range(len(v))) for v, c in zip(values, constraints))
        if bound == achieved:
            return {"multipliers": multipliers, "bound_bb": sign * bound, "residual_bb": F(0)}
    raise ArithmeticError("no matching dual bound found")


def report():
    prior, upstream, rows = fixture_scenarios()
    target = F(4, 5)
    ranges = []
    for index in range(len(rows)):
        endpoints = {}
        for name, maximize in (("minimum", False), ("maximum", True)):
            result = solve(rows, target, maximize=maximize, objective_index=index)
            if result["status"] != "optimal":
                raise ValueError("shared range unavailable: " + result["status"])
            policy = result["policy"]
            direct = [joint_reach.forward(prior, c, b, policy) for c, b in upstream]
            if any(r["fold_rate"] != target for r in direct):
                raise ArithmeticError("shared witness violates a fold target")
            c, b = upstream[index]
            all_fold = {r.key: (F(1), F(0), F(0)) for r in rows[index]}
            baseline = joint_reach.forward(prior, c, b, all_fold)
            expected = baseline["root_value_bb"] + direct[index]["facing_mass"] * (
                result["objective_value_bb"] + 5)
            if direct[index]["root_value_bb"] != expected:
                raise ArithmeticError("conditional objective and root replay disagree")
            endpoints[name] = {"root_value_bb": direct[index]["root_value_bb"],
                               "policy": policy, "direct_scenarios": direct,
                               "conditional_value_bb": result["objective_value_bb"],
                               "dual_certificate": certify(rows, target, policy, index, maximize)}
        if endpoints["minimum"]["root_value_bb"] > endpoints["maximum"]["root_value_bb"]:
            raise ArithmeticError("inverted range")
        ranges.append({"objective_scenario": index, **endpoints})
    spec = specification()
    return {"schema": "conditional-fold-shared-ranges/v1",
            "specification": spec,
            "specification_sha256": hashlib.sha256(json.dumps(spec, sort_keys=True,
                separators=(",", ":")).encode()).hexdigest(),
            "upstream": [{"check": c, "bet": b} for c, b in upstream],
            "target": target, "ranges": ranges,
            "scope": "Each endpoint has its own shared feasible witness. Fixed upstream scenarios; "
                     "root EV per initial opportunity in BB. No joint equilibrium claim."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    text = json.dumps(serial(report()), indent=2, sort_keys=True) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
