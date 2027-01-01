"""Combine explicit per-combo locks with a weighted fold interval.

Locks fix complete behavioral distributions. All other rows retain their
legal actions. The exposure is supplied by the caller and remains fixed.
"""
from fractions import Fraction as F

from .oracle import evaluate, solve_group, validate_rows


def solve_locked(rows, lower, upper, locks=(), *, maximize=True):
    rows = validate_rows(rows)
    lower, upper = F(lower), F(upper)
    if not 0 <= lower <= upper <= 1:
        raise ValueError("invalid fold interval")
    by_key = {r.key: r for r in rows}
    fixed = {}
    for key, distribution in locks:
        if key not in by_key:
            raise ValueError("unknown lock row")
        probs = tuple(map(F, distribution))
        if len(probs) != len(by_key[key].actions) or min(probs) < 0 or sum(probs) != 1:
            raise ValueError("invalid locked distribution")
        if key in fixed and fixed[key] != probs:
            return {"status": "infeasible", "reason": "contradictory locks"}
        fixed[key] = probs

    total = sum((r.weight for r in rows), F(0))
    if not total:
        return {"status": "abstain", "reason": "zero facing-bet mass"}
    locked_fold = sum((r.weight * fixed[r.key][r.actions.index("fold")]
                       for r in rows if r.key in fixed and "fold" in r.actions), F(0))
    free = tuple(r for r in rows if r.key not in fixed)
    free_mass = sum((r.weight for r in free), F(0))
    lo, hi = lower * total - locked_fold, upper * total - locked_fold
    if hi < 0 or lo > free_mass:
        return {"status": "infeasible", "reason": "locks conflict with fold interval"}
    if free_mass:
        result = solve_group(free, max(F(0), lo / free_mass),
                             min(F(1), hi / free_mass), maximize=maximize)
        if result["status"] != "optimal":
            return result
        policy = {**fixed, **result["policy"]}
    else:
        if not lo <= 0 <= hi:
            return {"status": "infeasible", "reason": "locks conflict with fold interval"}
        policy = {**fixed, **{r.key: (F(1),) + (F(0),) * (len(r.actions) - 1) for r in free}}
    value, rate = evaluate(rows, policy)
    if not lower <= rate <= upper:
        raise AssertionError("inconsistent fold witness")
    return {"status": "optimal", "policy": policy, "value_bb": value,
            "fold_rate": rate, "feasibility_residual": F(0)}


def report():
    from .weighted import fixture, specification

    rows = fixture()
    locks = [(rows[0].key, (F(4, 5), F(1, 5), F(0)))]
    return {"schema": "conditional-fold-locked-interval/v1", "fixture": specification(),
            "scope": "fixed opponent and reference exposure; complete per-combo locks",
            "interval": (F(3, 4), F(17, 20)), "locks": locks,
            "maximum": solve_locked(rows, F(3, 4), F(17, 20), locks),
            "minimum": solve_locked(rows, F(3, 4), F(17, 20), locks, maximize=False)}


if __name__ == "__main__":
    import json
    from .profile_comparison import serial

    print(json.dumps(serial(report()), indent=2))
