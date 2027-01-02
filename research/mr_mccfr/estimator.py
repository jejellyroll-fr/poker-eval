"""Multilevel residual estimates for a frozen HU terminal (#360).

The caller supplies unnormalized, importance-weighted action utilities at
three levels for the same sampled deal. This is an offline reference.
"""
import math
from fractions import Fraction

def probabilities(p, floor=0.01):
    if (len(p) != 2 or not math.isfinite(floor) or floor <= 0 or
        any(not math.isfinite(x) or x < floor for x in p) or sum(p) > 1):
        raise ValueError("two positive correction probabilities with sum <= 1 required")
    return p

def estimate(level, index, p, rng):
    """Sample one correction independently of the deal, after p is fixed."""
    probabilities(p)
    base = level(index, 0)
    if not base or any(not math.isfinite(v) for v in base):
        raise ValueError("invalid base values")
    z = rng.random()
    if not math.isfinite(z) or not 0 <= z < 1:
        raise ValueError("invalid random draw")
    selected = 1 if z < p[0] else 2 if z < sum(p) else 0
    if not selected:
        return base
    low = base if selected == 1 else level(index, 1)
    high = level(index, selected)
    if len(base) != len(low) or len(base) != len(high):
        raise ValueError("action shape changed")
    if any(not math.isfinite(v) for v in (*low, *high)):
        raise ValueError("nonfinite correction")
    result = [b + (h-l)/p[selected-1] for b,l,h in zip(base, low, high)]
    if any(not math.isfinite(v) for v in result):
        raise ValueError("nonfinite estimate")
    return result

def moments(levels, p):
    """Exact finite-distribution moments for uniform deal sampling.

    levels is a sequence of three action vectors per deal. Fractions preserve
    exact arithmetic when p and levels are rational.
    """
    probabilities(p)
    if not levels or not levels[0][0]:
        raise ValueError("nonempty levels required")
    actions = len(levels[0][0])
    if not actions or any(len(row) != 3 or any(len(v) != actions for v in row)
                          for row in levels):
        raise ValueError("inconsistent levels")
    if any(not math.isfinite(x) for row in levels for v in row for x in v):
        raise ValueError("nonfinite level")
    exact = all(isinstance(x, (int, Fraction)) for row in levels for v in row for x in v) and all(
        isinstance(x, (int, Fraction)) for x in p)
    if exact:
        levels = [[tuple(Fraction(x) for x in v) for v in row] for row in levels]
        p = tuple(Fraction(x) for x in p)
    add = sum if exact else math.fsum
    means, variances = [], []
    for a in range(actions):
        anchor = levels[0][2][a]
        offset = add(row[2][a]-anchor for row in levels)/len(levels)
        means.append(anchor + offset)
        terms = []
        for row in levels:
            base, middle, high = (v[a] for v in row)
            d1, d2 = middle-base, high-middle
            delta = d1+d2
            conditional = ((1-sum(p))*delta**2 +
                           p[0]*(d1/p[0]-delta)**2 +
                           p[1]*(d2/p[1]-delta)**2)
            terms.append(conditional + ((high-anchor)-offset)**2)
        variances.append(add(terms)/len(levels))
    return {"mean": means, "target": means[:], "variance": variances}


def summarize(samples):
    if len(samples) < 2:
        raise ValueError("at least two samples required")
    n, actions = len(samples), len(samples[0])
    if not actions or any(len(row) != actions or any(not math.isfinite(x) for x in row)
                          for row in samples):
        raise ValueError("invalid sample shape or value")
    exact = all(isinstance(x, (int, Fraction)) for row in samples for x in row)
    add = sum if exact else math.fsum
    mean, variance = [], []
    for a in range(actions):
        anchor = samples[0][a]
        offset = add(Fraction(row[a]-anchor) if exact else row[a]-anchor for row in samples)/n
        mean.append(anchor + offset)
        variance.append(add(((row[a]-anchor)-offset)**2 for row in samples)/(n-1))
    return mean, variance


def regret(values, policy):
    if len(values) != len(policy) or not values or any(not math.isfinite(p) or p < 0 for p in policy) or any(not math.isfinite(v) for v in values) or abs(sum(policy)-1) > 1e-10:
        raise ValueError("invalid action policy")
    value = sum(p*v for p,v in zip(policy, values))
    return [v-value for v in values]
