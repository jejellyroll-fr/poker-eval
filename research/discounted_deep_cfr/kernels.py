"""Numerical primitives for the discounted neural CFR research track."""

import math


def _vector(values):
    values = tuple(float(value) for value in values)
    if not values or not all(math.isfinite(value) for value in values):
        raise ValueError("expected a nonempty finite vector")
    return values


def _distribution(values):
    values = _vector(values)
    if min(values) < 0 or not math.isclose(sum(values), 1.0, rel_tol=1e-8, abs_tol=1e-8):
        raise ValueError("expected a probability distribution")
    return values


def sampling_policy(strategy, epsilon, traverser):
    """Explore only the traverser's actions during outcome sampling."""
    strategy = _distribution(strategy)
    if not math.isfinite(epsilon) or not 0 < epsilon <= 1:
        raise ValueError("epsilon must be in (0, 1]")
    if not traverser:
        return strategy
    return tuple((1 - epsilon) * p + epsilon / len(strategy) for p in strategy)


def baseline_values(baseline, sampling, sampled, child_value):
    """Control-variate action estimates after one sampled transition."""
    baseline, sampling = _vector(baseline), _distribution(sampling)
    if len(baseline) != len(sampling) or not 0 <= sampled < len(sampling):
        raise ValueError("inconsistent action vectors or sampled index")
    if sampling[sampled] <= 0 or not math.isfinite(child_value):
        raise ValueError("sampled action needs positive probability and finite value")
    result = list(baseline)
    result[sampled] += (child_value - baseline[sampled]) / sampling[sampled]
    return tuple(result)


def advantages(strategy, action_values):
    strategy, action_values = _distribution(strategy), _vector(action_values)
    if len(strategy) != len(action_values):
        raise ValueError("inconsistent action vectors")
    value = sum(p * v for p, v in zip(strategy, action_values))
    return tuple(v - value for v in action_values)


def discount(iteration, alpha):
    """Discount for the previous cumulative advantage at iteration t."""
    if iteration < 1 or not math.isfinite(alpha) or alpha <= 0:
        raise ValueError("iteration and alpha must be positive")
    if iteration == 1:
        return 0.0
    # This form avoids overflow in (t - 1)**alpha.
    return 1.0 / (1.0 + math.exp(-alpha * math.log(iteration - 1)))


def bootstrap_target(previous, observed, iteration, alpha):
    previous, observed = _vector(previous), _vector(observed)
    if len(previous) != len(observed):
        raise ValueError("inconsistent action vectors")
    factor = discount(iteration, alpha)
    return tuple(max(0.0, old) * factor + new for old, new in zip(previous, observed))


def regret_match(values, fallback="uniform"):
    values = _vector(values)
    if fallback not in ("uniform", "argmax"):
        raise ValueError("unknown regret matching fallback")
    positive = tuple(max(0.0, value) for value in values)
    total = sum(positive)
    if not math.isfinite(total):
        # Scale only on overflow so ordinary research runs retain their
        # existing numerical results.
        scale = max(positive)
        positive = tuple(value / scale for value in positive)
        total = sum(positive)
    if total:
        return tuple(value / total for value in positive)
    if fallback == "argmax":
        best = max(range(len(values)), key=values.__getitem__)
        return tuple(float(index == best) for index in range(len(values)))
    return (1.0 / len(values),) * len(values)


def predictive_strategy(previous, prediction, iteration, alpha, fallback="uniform"):
    return regret_match(bootstrap_target(previous, prediction, iteration, alpha), fallback)


def strategy_loss_weight(iteration, total_iterations, gamma):
    if not 1 <= iteration <= total_iterations or not math.isfinite(gamma) or gamma < 0:
        raise ValueError("invalid iteration or gamma")
    return (iteration / total_iterations) ** gamma
