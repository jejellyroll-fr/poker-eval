"""Exact bounded PLO4 river replacement with per-opponent-hand boundary bounds."""
from fractions import Fraction as F
import hashlib
import json

from research.cd_cfr.plo_river_campaign import exact_gap
from research.strategic_constraints.constrained_equilibrium import solve_lp_max


def root_value(game, policy):
    n, half, bet = game["hands"], game["half"], game["bet"]
    if len(policy) != 4*n or any(not 0 <= p <= 1 for p in policy):
        raise ValueError("invalid policy")
    total = F(0)
    for i, j, weight, sign in game["pairs"]:
        x, y, z, w = (policy[i], policy[n+j], policy[2*n+i], policy[3*n+j])
        show, called = sign*half, sign*(half+bet)
        total += F(weight, game["mass"]) * ((1-x)*((1-y)*show + y*((1-z)*-half + z*called))
                                          + x*((1-w)*half + w*called))
    return total


def resolve(game, baseline, slack=F(0)):
    """Replace only P0 responses after check/bet. P1 boundary values are capped."""
    baseline = tuple(map(F, baseline))
    root_value(game, baseline)
    slack = F(slack)
    if slack < 0:
        raise ValueError("negative boundary slack")
    n, half, bet = game["hands"], game["half"], game["bet"]
    if n > 8:
        raise ValueError("bounded oracle supports at most eight hands")
    objective = [F(0)] * n
    coefficients = [[F(0)] * n for _ in range(n)]
    masses = [F(0)] * n
    for i, j, weight, sign in game["pairs"]:
        x, y = baseline[i], baseline[n+j]
        reach = F(weight, game["mass"]) * (1-x)
        delta = sign*(half+bet) + half
        objective[i] += reach*y*delta
        coefficients[j][i] -= reach*delta
        masses[j] += reach
    bounds = [([F(i == k) for i in range(n)], F(1)) for k in range(n)]
    for j in range(n):
        if masses[j]:
            row = coefficients[j]
            bounds.append((row, sum(a*b for a, b in zip(row, baseline[2*n:3*n])) + slack*masses[j]))
    z = solve_lp_max(objective, bounds, [])
    policy = list(baseline)
    policy[2*n:3*n] = z
    changes = [sum(a*(new-old) for a, new, old in zip(row, z, baseline[2*n:3*n]))
               for row in coefficients]
    if any(change > slack*mass for change, mass in zip(changes, masses)):
        raise ArithmeticError("boundary cap violated")
    return {"policy": policy, "boundary_mass": masses, "opponent_value_changes": changes,
            "root_value": root_value(game, policy), "nashconv": exact_gap(game, policy)}


def report(game, baseline):
    base = {"root_value": root_value(game, baseline), "nashconv": exact_gap(game, baseline)}
    identity = hashlib.sha256(json.dumps(game["identity"], sort_keys=True).encode()).hexdigest()
    return {"schema": "plo4-safe-boundary/v1", "fixture_sha256": identity,
            "baseline": base, "safe": resolve(game, baseline),
            "relaxed": resolve(game, baseline, F(1, 2)),
            "scope": "fixed river tree, P0 response only; exact per-P1-hand boundary caps"}


def serial(value):
    if isinstance(value, dict):
        return {k: serial(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [serial(v) for v in value]
    return str(value) if isinstance(value, F) else value


if __name__ == "__main__":
    from research.cgar.plo4 import load_game
    game = load_game("k9_certified", 4)
    print(json.dumps(serial(report(game, [F(1, 2)] * (4*game["hands"]))), indent=2))
