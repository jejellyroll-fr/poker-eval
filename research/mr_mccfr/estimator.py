"""Multilevel residual estimates for a frozen HU terminal (#360).

The caller supplies unnormalized, importance-weighted action utilities at
three levels for the same sampled deal. This is an offline reference.
"""
import math

def probabilities(p, floor=0.01):
    if (len(p) != 2 or not math.isfinite(floor) or floor <= 0 or
        any(not math.isfinite(x) or x < floor for x in p) or sum(p) > 1):
        raise ValueError("two positive correction probabilities with sum <= 1 required")
    return p

def estimate(level, index, p, rng):
    """Sample one correction independently of the deal, after p is fixed."""
    probabilities(p)
    base = level(index, 0)
    z = rng.random()
    selected = 1 if z < p[0] else 2 if z < sum(p) else 0
    if not selected:
        return base
    low = base if selected == 1 else level(index, 1)
    high = level(index, selected)
    if len(base) != len(low) or len(base) != len(high):
        raise ValueError("action shape changed")
    return [b + (h-l)/p[selected-1] for b,l,h in zip(base, low, high)]

def moments(levels, p):
    """Exact finite-distribution moments for uniform deal sampling.

    levels is a sequence of three action vectors per deal. Fractions preserve
    exact arithmetic when p and levels are rational.
    """
    probabilities(p)
    if not levels or not levels[0][0]:
        raise ValueError("nonempty levels required")
    actions = len(levels[0][0])
    mean, second, target = [0]*actions, [0]*actions, [0]*actions
    for row in levels:
        if len(row) != 3 or any(len(v) != actions for v in row):
            raise ValueError("inconsistent levels")
        for a in range(actions):
            base, middle, high = (v[a] for v in row)
            d1, d2 = middle-base, high-middle
            mean[a] += base + d1 + d2
            target[a] += high
            second[a] += base*base + 2*base*(d1+d2) + d1*d1/p[0] + d2*d2/p[1]
    n = len(levels)
    return {"mean": [x/n for x in mean], "target": [x/n for x in target],
            "variance": [max(0, second[a]/n-(mean[a]/n)**2) for a in range(actions)]}

def summarize(samples):
    if len(samples) < 2:
        raise ValueError("at least two samples required")
    n, actions = len(samples), len(samples[0])
    mean = [sum(row[a] for row in samples)/n for a in range(actions)]
    variance = [sum((row[a]-mean[a])**2 for row in samples)/(n-1) for a in range(actions)]
    return mean, variance

def regret(values, policy):
    if len(values) != len(policy) or not values or any(p < 0 for p in policy) or abs(sum(policy)-1) > 1e-10:
        raise ValueError("invalid action policy")
    value = sum(p*v for p,v in zip(policy, values))
    return [v-value for v in values]
