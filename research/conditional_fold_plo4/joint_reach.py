"""Recompute PLO4 facing equities under private-hand dependent upstream play."""
from fractions import Fraction as F
import json

from research.node_lock_wave1.plo4 import FLOP, shares
from .oracle import Row, solve_group
from .profile_comparison import serial
from .weighted import BOARDS, specification


def joint_prior():
    spec = specification()
    oop, ip = spec["ranges"]
    result = []
    exposures = tuple(map(F, spec["board_exposures"]))
    for board, exposure in zip(BOARDS, exposures):
        public = (*FLOP, *board)
        pairs = [(i, j, F(wa) * F(wb), shares(a, b, public))
                 for i, (a, wa) in enumerate(oop)
                 for j, (b, wb) in enumerate(ip)
                 if len(set((*public, *a, *b))) == 13]
        mass = sum((w for _, _, w, _ in pairs), F(0))
        if exposure and not mass:
            raise ValueError("positive exposure without compatible hands")
        if mass:
            result.extend((board, i, j, exposure / sum(exposures) * w / mass, e)
                          for i, j, w, e in pairs)
    return tuple(result)


def upstream(prior, check, bet):
    """Validate complete information-set policies and return joint reach."""
    oop_keys = {(b, i) for b, i, _, _, _ in prior}
    ip_keys = {(b, j) for b, _, j, _, _ in prior}
    if set(check) != oop_keys or set(bet) != ip_keys:
        raise ValueError("complete private-hand upstream policies required")
    if any(not 0 <= F(p) <= 1 for p in (*check.values(), *bet.values())):
        raise ValueError("invalid upstream probability")
    return tuple((b, i, j, w * F(check[b, i]) * F(bet[b, j]), e)
                 for b, i, j, w, e in prior)


def facing_rows(prior, check, bet):
    reached = upstream(prior, check, bet)
    groups = {}
    for b, i, _, w, e in reached:
        mass, equity = groups.get((b, i), (F(0), F(0)))
        groups[b, i] = mass + w, equity + w * e
    rows = []
    for key, (mass, weighted_equity) in groups.items():
        # Values at an unreachable information set are immaterial.
        e = weighted_equity / mass if mass else F(0)
        rows.append(Row(key, mass, (F(-5), 30 * e - 15, 90 * e - 45)))
    return tuple(rows)


def forward(prior, check, bet, policy):
    """Evaluate the tree directly at private-pair level."""
    rows = facing_rows(prior, check, bet)
    if set(policy) != {r.key for r in rows}:
        raise ValueError("complete continuation policy required")
    for probabilities in policy.values():
        p = tuple(map(F, probabilities))
        if len(p) != 3 or min(p) < 0 or sum(p) != 1:
            raise ValueError("invalid continuation distribution")
    value = mass = folds = F(0)
    for b, i, j, w, e in prior:
        c, t = F(check[b, i]), F(bet[b, j])
        p = tuple(map(F, policy[b, i]))
        continuation = sum(x * y for x, y in zip(p, (F(-5), 30*e-15, 90*e-45)))
        value += w * ((1-c)*(30*e-15) + c*((1-t)*(10*e-5) + t*continuation))
        mass += w*c*t
        folds += w*c*t*p[0]
    return {"root_value_bb": value, "facing_mass": mass,
            "fold_rate": folds / mass if mass else None}


def report():
    prior = joint_prior()
    check = {(b, i): F(1) for b, i, _, _, _ in prior}
    bet = {(b, j): F(1) for b, _, j, _, _ in prior}
    reference = solve_group(facing_rows(prior, check, bet), F(4, 5))
    shifted_check = {k: F(1, 4) if k[0] == BOARDS[0] else v for k, v in check.items()}
    shifted_bet = {k: F(1, 3) if k[1] == 0 else v for k, v in bet.items()}
    rows = facing_rows(prior, shifted_check, shifted_bet)
    solution = solve_group(rows, F(4, 5))
    per_board = {b: solve_group([r for r in rows if r.key[0] == b], F(4, 5)) for b in BOARDS}
    board_policy = {k: p for s in per_board.values() for k, p in s["policy"].items()}
    return {"schema": "conditional-fold-plo4-joint-reach/v1", "fixture": specification(),
            "target": F(4, 5), "check": shifted_check, "bet": shifted_bet,
            "rows": [dict(key=r.key, weight=r.weight, values=r.values) for r in rows],
            "reference_policy_replay": forward(prior, shifted_check, shifted_bet, reference["policy"]),
            "resolved": solution,
            "resolved_forward": forward(prior, shifted_check, shifted_bet, solution["policy"]),
            "per_board": per_board,
            "per_board_forward": forward(prior, shifted_check, shifted_bet, board_policy),
            "scope": "fixed upstream policies; no joint equilibrium claim"}


if __name__ == "__main__":
    print(json.dumps(serial(report()), indent=2))
