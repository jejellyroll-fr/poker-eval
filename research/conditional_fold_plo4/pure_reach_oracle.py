"""Independent pure-policy envelope for the bounded one-actor reach game."""
from fractions import Fraction as F
from itertools import product

from . import reach


def outcomes():
    """Enumerate pure policies by private hand, returning (value, mass, folds)."""
    rows = reach.fixture()
    prior_mass = sum((row.weight for row in rows), F(0))
    if prior_mass <= 0:
        raise ValueError("positive joint prior required")
    per_hand = []
    for hand in range(2):
        group = [row for row in rows if row.key[1] == hand]
        choices = set()
        for go, *decisions in product(range(2), range(2), range(2), range(3), range(3)):
            value = mass = folds = F(0)
            for row in group:
                board = reach.BOARDS.index(row.key[0])
                chance = row.weight / prior_mass
                equity = (row.values[1] + 15) / 30
                if not go:
                    value += chance * (5 + 30 * equity - 15) / 2
                elif not decisions[board]:
                    value += chance * (30 * equity - 15)
                else:
                    bet = reach.BET[board]
                    action = decisions[2 + board]
                    value += chance * ((1 - bet) * (10 * equity - 5) + bet * row.values[action])
                    mass += chance * bet
                    if row.actions[action] == "fold":
                        folds += chance * bet
            choices.add((value, mass, folds))
        per_hand.append(choices)
    return {tuple(a + b for a, b in zip(left, right))
            for left, right in product(*per_hand)}


def bound(lower, upper=None, maximize=True):
    """Optimize the closed flow polytope without a positive mass floor.

    A single ratio interval adds two linear inequalities. At positive mass
    at most one boundary can bind unless the interval is an equality. At zero
    mass both boundaries coincide. The closed relaxation includes zero-mass
    policies, which supply a bound but do not establish a fold rate.
    """
    lower, upper = F(lower), F(lower if upper is None else upper)
    if not 0 <= lower <= upper <= 1:
        raise ValueError("invalid fold interval")
    points = outcomes()
    best = None

    def consider(value, mass, folds):
        nonlocal best
        if mass < 0 or not lower * mass <= folds <= upper * mass:
            return
        if best is None or (value > best if maximize else value < best):
            best = value

    for value, mass, folds in points:
        consider(value, mass, folds)
    for target in {lower, upper}:
        sides = [(point, point[2] - target * point[1]) for point in points]
        for (a, da), (b, db) in product(sides, repeat=2):
            if da >= 0 or db <= 0:
                continue
            share = db / (db - da)
            consider(*(share * x + (1 - share) * y for x, y in zip(a, b)))
    return best


def audit(lower, upper=None, maximize=True):
    """Check the sequence LP against the independent closed-policy envelope."""
    expected = bound(lower, upper, maximize)
    result = reach.solve(lower, upper, maximize)
    if result["status"] == "optimal":
        observed = result["value_bb"]
    elif result["status"] == "abstain":
        observed = result["closed_relaxation_value_bb"]
    else:
        raise ArithmeticError("unexpected infeasible sequence relaxation")
    if observed != expected:
        raise ArithmeticError("sequence LP differs from pure-policy envelope")
    return {"status": result["status"], "closed_bound_bb": expected,
            "fold_rate": result.get("fold_rate"), "pure_outcome_count": len(outcomes())}


if __name__ == "__main__":
    import json
    cases = {"target_max": audit(F(4, 5)), "target_min": audit(F(4, 5), maximize=False),
             "interval_max": audit(F(1, 2), F(4, 5))}
    print(json.dumps({"schema": "conditional-fold-pure-envelope/v2", "cases": cases,
                      "scope": "closed flow bounds; zero mass does not define a fold rate"},
                     default=str, indent=2))
