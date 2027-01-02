"""Exact bounded shared continuation policy for fixed upstream scenarios."""
from fractions import Fraction as F
from itertools import combinations, product

from .oracle import Row, evaluate, validate_rows


def solve_linear(matrix, rhs):
    """Solve a square rational system, returning None for singular systems."""
    n = len(rhs)
    a = [list(map(F, row)) + [F(value)] for row, value in zip(matrix, rhs)]
    for col in range(n):
        pivot = next((i for i in range(col, n) if a[i][col]), None)
        if pivot is None:
            return None
        a[col], a[pivot] = a[pivot], a[col]
        divisor = a[col][col]
        a[col] = [v / divisor for v in a[col]]
        for i in range(n):
            if i != col:
                factor = a[i][col]
                a[i] = [v - factor * w for v, w in zip(a[i], a[col])]
    return tuple(row[-1] for row in a)


def solve(scenarios, lower, upper=None, maximize=True, *, objective_index=0):
    """Optimize one scenario's value under every scenario's fold interval.

    Scenarios contain matching information sets and legal actions. Each has
    independently supplied fixed facing weights and action values.
    """
    lower, upper = F(lower), F(lower if upper is None else upper)
    if not 0 <= lower <= upper <= 1 or not 1 <= len(scenarios) <= 3:
        raise ValueError("requires one to three scenarios and a valid interval")
    if type(objective_index) is not int or not 0 <= objective_index < len(scenarios):
        raise ValueError("invalid objective scenario index")
    scenarios = [validate_rows(Row(r.key, F(r.weight), tuple(map(F, r.values)), tuple(r.actions))
                               for r in rows) for rows in scenarios]
    first = scenarios[0]
    if not 1 <= len(first) <= 4:
        raise ValueError("requires one to four rows")
    keys = [(r.key, r.actions) for r in first]
    if any([(r.key, r.actions) for r in rows] != keys for rows in scenarios):
        raise ValueError("scenario information sets and actions must match in order")
    if any(sum(r.weight for r in rows) <= 0 for rows in scenarios):
        return {"status": "abstain", "reason": "zero facing mass in a scenario"}

    # Each inequality is sum(coefficient[row, action] * probability) <= 0.
    constraints = []
    for rows in scenarios:
        for bound, sign in ((lower, -1), (upper, 1)):
            constraints.append([[sign * r.weight * (int(action == "fold") - bound)
                                 for action in r.actions] for r in rows])
    supports = [[s for n in range(1, len(r.actions) + 1)
                 for s in combinations(range(len(r.actions)), n)] for r in first]
    best = None
    feasible_vertices = 0
    for support in product(*supports):
        variables = [(i, a) for i, choices in enumerate(support) for a in choices[1:]]
        n = len(variables)
        if n > len(constraints):
            continue
        # At a vertex, the non-pivot probabilities are determined by n
        # independent active constraints after eliminating row sums.
        offsets = [sum(c[i][choices[0]] for i, choices in enumerate(support)) for c in constraints]
        coefficients = [[c[i][a] - c[i][support[i][0]] for i, a in variables]
                        for c in constraints]
        for active in combinations(range(len(constraints)), n):
            solution = solve_linear([coefficients[k] for k in active], [-offsets[k] for k in active])
            if solution is None or any(x < 0 for x in solution):
                continue
            probs = [[F(0)] * len(r.actions) for r in first]
            for i, choices in enumerate(support):
                probs[i][choices[0]] = F(1)
            for (i, a), probability in zip(variables, solution):
                probs[i][a] = probability
                probs[i][support[i][0]] -= probability
            if any(min(p) < 0 for p in probs):
                continue
            if any(sum(c[i][a] * p for i, row in enumerate(probs) for a, p in enumerate(row)) > 0
                   for c in constraints):
                continue
            feasible_vertices += 1
            policy = {r.key: tuple(p) for r, p in zip(first, probs)}
            evaluations = [evaluate(rows, policy) for rows in scenarios]
            value = evaluations[objective_index][0]
            if best is None or (value > best[0] if maximize else value < best[0]):
                best = value, policy, evaluations
    if best is None:
        return {"status": "infeasible", "reason": "no shared feasible policy"}
    value, policy, evaluations = best
    return {"status": "optimal", "objective_value_bb": value, "policy": policy,
            "scenario_value_and_fold": evaluations, "feasible_vertex_checks": feasible_vertices,
            "feasibility_residual": F(0)}


def fixture_scenarios():
    from . import joint_reach
    prior = joint_reach.joint_prior()
    check = {(b, i): F(1) for b, i, _, _, _ in prior}
    bet = {(b, j): F(1) for b, _, j, _, _ in prior}
    shifted_check = {k: F(1, 4) if k[0] == joint_reach.BOARDS[0] else v for k, v in check.items()}
    shifted_bet = {k: F(1, 3) if k[1] == 0 else v for k, v in bet.items()}
    upstream = [(check, bet), (shifted_check, shifted_bet)]
    rows = [joint_reach.facing_rows(prior, c, b) for c, b in upstream]
    return prior, upstream, rows


def report():
    import hashlib
    import json
    from . import joint_reach
    from .oracle import solve_group
    from .weighted import specification

    prior, upstream, rows = fixture_scenarios()
    target = F(4, 5)
    shared = solve(rows, target)
    if shared["status"] != "optimal":
        raise ArithmeticError("expected a feasible shared policy")
    forward = [joint_reach.forward(prior, c, b, shared["policy"]) for c, b in upstream]
    if any(r["fold_rate"] != target for r in forward):
        raise ArithmeticError("direct tree replay violates target")
    all_fold = {r.key: (F(1), F(0), F(0)) for r in rows[0]}
    for (c, b), direct, (utility, _) in zip(upstream, forward, shared["scenario_value_and_fold"]):
        reference = joint_reach.forward(prior, c, b, all_fold)
        if direct["root_value_bb"] - reference["root_value_bb"] != direct["facing_mass"] * (utility + 5):
            raise ArithmeticError("direct tree utility differs from conditional objective")
    separate = [solve_group(r, target) for r in rows]
    spec = specification()
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "conditional-fold-shared-policy/v1", "target": target,
            "specification": spec, "specification_sha256": digest,
            "upstream": [{"check": c, "bet": b} for c, b in upstream],
            "rows": [[dict(key=r.key, weight=r.weight, values=r.values) for r in scenario]
                     for scenario in rows], "shared": shared, "direct_forward": forward,
            "separate_optima": separate,
            "scope": "one shared continuation; fixed upstream scenarios; first-scenario conditional utility objective; no joint equilibrium"}


if __name__ == "__main__":
    import json
    from .profile_comparison import serial
    print(json.dumps(serial(report()), indent=2))
