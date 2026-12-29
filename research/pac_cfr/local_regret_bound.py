"""Exact reference for vanilla local regret matching with bounded feedback.

One information set, fixed action set and unweighted updates. Inputs are
explicit true and approximate counterfactual action values in the same units.
This is a research reference, not a global CFR certificate.
"""

from fractions import Fraction


def number(value):
    if isinstance(value, bool):
        raise ValueError("boolean is not a value")
    try:
        return Fraction(str(value))
    except (ValueError, TypeError, ZeroDivisionError, OverflowError) as error:
        raise ValueError("finite rational value required") from error


def audit_local_regret(steps):
    """Audit RM on approximate values and return an exact squared bound.

    Each step supplies true, estimated and epsilon. The policy is generated
    from the preceding estimated cumulative regrets, with uniform fallback.
    The bound is sqrt(potential_budget) + perturbation_budget.
    """
    if not isinstance(steps, list) or not steps:
        raise ValueError("at least one step required")
    estimated_regret = true_regret = None
    potential_budget = perturbation_budget = Fraction(0)
    policies = []
    for step in steps:
        if not isinstance(step, dict) or set(step) != {"true", "estimated", "epsilon"}:
            raise ValueError("invalid step")
        true = [number(v) for v in step["true"]]
        estimated = [number(v) for v in step["estimated"]]
        epsilon = number(step["epsilon"])
        if not true or len(true) != len(estimated) or epsilon < 0:
            raise ValueError("invalid action vectors or epsilon")
        if estimated_regret is None:
            estimated_regret = [Fraction(0)] * len(true)
            true_regret = [Fraction(0)] * len(true)
        if len(true) != len(estimated_regret):
            raise ValueError("action count changed")
        if any(abs(a - b) > epsilon for a, b in zip(true, estimated)):
            raise ValueError("feedback exceeds declared error")
        positive = [max(Fraction(0), r) for r in estimated_regret]
        total = sum(positive)
        policy = ([r / total for r in positive] if total else
                  [Fraction(1, len(true))] * len(true))
        policies.append(policy)
        estimated_value = sum(p * v for p, v in zip(policy, estimated))
        true_value = sum(p * v for p, v in zip(policy, true))
        delta = [v - estimated_value for v in estimated]
        potential_budget += sum(d * d for d in delta)
        perturbation_budget += 2 * epsilon
        estimated_regret = [r + d for r, d in zip(estimated_regret, delta)]
        true_regret = [r + v - true_value for r, v in zip(true_regret, true)]
    max_true = max(Fraction(0), *true_regret)
    max_estimated = max(Fraction(0), *estimated_regret)
    # Squared comparisons avoid introducing floating-point rounding in the audit.
    return {
        "policies": policies, "true_regret": true_regret,
        "estimated_regret": estimated_regret, "max_true_regret": max_true,
        "max_estimated_regret": max_estimated, "potential_budget": potential_budget,
        "perturbation_budget": perturbation_budget,
        "potential_bound_holds": max_estimated ** 2 <= potential_budget,
        "true_vs_estimated_bound_holds": max_true <= max_estimated + perturbation_budget,
        "combined_bound_holds": (max(Fraction(0), max_true - perturbation_budget) ** 2
                                 <= potential_budget),
    }
