"""Certify shared fold intervals under fixed upstream reach scenarios."""
import argparse
import hashlib
import json
from fractions import Fraction as F
from itertools import combinations
from pathlib import Path

from . import joint_reach
from .oracle import Row, evaluate, validate_rows
from .profile_comparison import serial
from .shared_policy import fixture_scenarios, solve, solve_linear
from .weighted import specification


def _problem(scenarios, lower, upper, index):
    lower, upper = F(lower), F(upper)
    if not 0 <= lower <= upper <= 1 or not 1 <= len(scenarios) <= 3:
        raise ValueError("invalid interval or scenario count")
    if type(index) is not int or not 0 <= index < len(scenarios):
        raise ValueError("invalid objective index")
    scenarios = [validate_rows(Row(r.key, F(r.weight), tuple(map(F, r.values)), tuple(r.actions))
                               for r in rows) for rows in scenarios]
    keys = [(r.key, r.actions) for r in scenarios[0]]
    if not 1 <= len(keys) <= 4 or any([(r.key, r.actions) for r in rows] != keys for rows in scenarios):
        raise ValueError("requires matching scenarios of one to four rows")
    if any(sum(r.weight for r in rows) <= 0 for rows in scenarios):
        raise ValueError("zero facing mass; abstain")
    return scenarios, lower, upper


def _coefficients(rows, side, lower, upper):
    return [[F(r.weight) * (int(a == "fold") - lower if side == "equality" else
                            lower - int(a == "fold") if side == "lower" else
                            int(a == "fold") - upper) for a in r.actions] for r in rows]


def _values(rows, sign):
    total = sum(r.weight for r in rows)
    return [[sign * F(r.weight) * F(v) / total for v in r.values] for r in rows]


def verify(scenarios, lower, upper, policy, index, maximize, certificate):
    """Check feasibility and a dual bound without enumerating primal vertices."""
    scenarios, lower, upper = _problem(scenarios, lower, upper, index)
    if set(policy) != {r.key for r in scenarios[0]}:
        raise ValueError("incomplete policy")
    evaluations = [evaluate(rows, policy) for rows in scenarios]
    if any(not lower <= fold <= upper for _, fold in evaluations):
        raise ValueError("infeasible witness")
    sign = 1 if maximize else -1
    values = _values(scenarios[index], sign)
    seen = set()
    for term in certificate["multipliers"]:
        j, side, multiplier = term["scenario"], term["side"], F(term["value"])
        if (type(j) is not int or not 0 <= j < len(scenarios) or (j, side) in seen or
                side not in (("equality",) if lower == upper else ("lower", "upper")) or
                (side != "equality" and multiplier < 0)):
            raise ValueError("invalid dual multiplier")
        seen.add((j, side))
        coefficients = _coefficients(scenarios[j], side, lower, upper)
        values = [[v - multiplier * c for v, c in zip(vrow, crow)]
                  for vrow, crow in zip(values, coefficients)]
    bound = sign * sum(max(row) for row in values)
    if bound != evaluations[index][0] or F(certificate["bound_bb"]) != bound:
        raise ValueError("dual bound does not certify witness")
    return bound


def certify(scenarios, lower, upper, policy, index=0, maximize=True):
    """Find a dual certificate from action ties and active interval boundaries."""
    scenarios, lower, upper = _problem(scenarios, lower, upper, index)
    if set(policy) != {r.key for r in scenarios[0]}:
        raise ValueError("incomplete policy")
    evaluations = [evaluate(rows, policy) for rows in scenarios]
    if any(not lower <= fold <= upper for _, fold in evaluations):
        raise ValueError("infeasible witness")
    active = []
    for j, (_, fold) in enumerate(evaluations):
        if lower == upper:
            active.append((j, "equality"))
        elif fold == lower:
            active.append((j, "lower"))
        elif fold == upper:
            active.append((j, "upper"))
    sign = 1 if maximize else -1
    values = _values(scenarios[index], sign)
    coefficients = [_coefficients(scenarios[j], side, lower, upper) for j, side in active]
    dimension = len(active)
    planes = []
    for i, row in enumerate(values):
        for a, b in combinations(range(len(row)), 2):
            planes.append(([c[i][a] - c[i][b] for c in coefficients], row[a] - row[b]))
    planes.extend(([F(i == j) for j in range(dimension)], F(0)) for i in range(dimension))
    for selected in combinations(planes, dimension):
        multipliers = solve_linear([p[0] for p in selected], [p[1] for p in selected])
        if multipliers is None or any(v < 0 and side != "equality"
                                      for v, (_, side) in zip(multipliers, active)):
            continue
        certificate = {"multipliers": [{"scenario": j, "side": side, "value": v}
                                        for v, (j, side) in zip(multipliers, active)],
                       "bound_bb": evaluations[index][0]}
        try:
            verify(scenarios, lower, upper, policy, index, maximize, certificate)
        except ValueError:
            continue
        return certificate
    raise ArithmeticError("no matching dual bound found")


def report(lower=F(1, 4), upper=F(3, 4)):
    lower, upper = F(lower), F(upper)
    prior, upstream, rows = fixture_scenarios()
    ranges = []
    for index in range(len(rows)):
        endpoints = {}
        for name, maximize in (("minimum", False), ("maximum", True)):
            result = solve(rows, lower, upper, maximize, objective_index=index)
            if result["status"] != "optimal":
                raise ValueError("shared interval unavailable: " + result["status"])
            policy = result["policy"]
            certificate = certify(rows, lower, upper, policy, index, maximize)
            direct = [joint_reach.forward(prior, c, b, policy) for c, b in upstream]
            if any(not lower <= r["fold_rate"] <= upper for r in direct):
                raise ArithmeticError("direct replay violates interval")
            c, b = upstream[index]
            all_fold = {r.key: (F(1), F(0), F(0)) for r in rows[index]}
            baseline = joint_reach.forward(prior, c, b, all_fold)
            if direct[index]["root_value_bb"] != baseline["root_value_bb"] + direct[index]["facing_mass"] * (
                    result["objective_value_bb"] + 5):
                raise ArithmeticError("root and conditional values disagree")
            endpoints[name] = {"policy": policy, "direct_scenarios": direct,
                               "conditional_value_bb": result["objective_value_bb"],
                               "root_value_bb": direct[index]["root_value_bb"], "certificate": certificate}
        ranges.append({"objective_scenario": index, **endpoints})
    spec = specification()
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "conditional-fold-shared-interval/v1", "lower": lower, "upper": upper,
            "specification": spec, "specification_sha256": digest,
            "rows": [[dict(key=r.key, weight=r.weight, actions=r.actions, values=r.values)
                      for r in scenario] for scenario in rows],
            "upstream": [{"check": c, "bet": b} for c, b in upstream], "ranges": ranges,
            "scope": "Fixed upstream scenarios, shared continuation, conditional BB and root BB per opportunity."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--lower", type=F, default=F(1, 4))
    parser.add_argument("--upper", type=F, default=F(3, 4))
    args = parser.parse_args()
    text = json.dumps(serial(report(args.lower, args.upper)), indent=2, sort_keys=True) + "\n"
    if args.output:
        with args.output.open("x", encoding="utf-8") as file:
            file.write(text)
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
