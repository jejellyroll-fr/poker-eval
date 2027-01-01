"""Forward sensitivity of weighted PLO4 witnesses to fixed upstream play."""
from dataclasses import replace
from fractions import Fraction as F
import json

from .oracle import evaluate, solve_group
from .profile_comparison import serial
from .weighted import BOARDS, fixture, specification


def facing_rows(rows, check, bet):
    """Return unconditional facing masses, preserving the original row values."""
    rows = tuple(rows)
    if len({r.key for r in rows}) != len(rows) or any(r.weight < 0 for r in rows):
        raise ValueError("invalid prior rows")
    if set(check) != {r.key for r in rows} or set(bet) != set(BOARDS):
        raise ValueError("complete check and opponent bet probabilities required")
    if any(not 0 <= F(p) <= 1 for p in (*check.values(), *bet.values())):
        raise ValueError("invalid upstream probability")
    total = sum((r.weight for r in rows), F(0))
    if total <= 0:
        raise ValueError("zero prior mass")
    return tuple(replace(r, weight=r.weight / total * F(check[r.key]) * F(bet[r.key[0]]))
                 for r in rows)


def forward(rows, check, bet, policy):
    """Evaluate root utility with pot leads always called and fixed opponent play."""
    facing = facing_rows(rows, check, bet)
    total = sum((r.weight for r in rows), F(0))
    # Validate complete behavioral distributions even on unreachable rows.
    evaluate(rows, policy)
    value = F(0)
    for row in rows:
        prior = row.weight / total
        equity = (row.values[1] + 15) / 30
        lead_called = 30 * equity - 15
        showdown = 10 * equity - 5
        continuation = sum(p*q for p, q in zip(policy[row.key], row.values))
        c, b = F(check[row.key]), F(bet[row.key[0]])
        value += prior * ((1-c)*lead_called + c*((1-b)*showdown + b*continuation))
    mass = sum((r.weight for r in facing), F(0))
    rate = evaluate(facing, policy)[1] if mass else None
    return {"root_value_bb": value, "facing_mass": mass, "fold_rate": rate}


def report():
    rows = fixture()
    target = F(4, 5)
    reference = solve_group(rows, target)
    check = {r.key: F(1) for r in rows}
    shifted = {r.key: F(1, 4) if r.key[0] == BOARDS[0] else F(1) for r in rows}
    bet = {board: F(1) for board in BOARDS}
    models = {}
    for name, probabilities in (("reference", check), ("shifted", shifted)):
        facing = facing_rows(rows, probabilities, bet)
        solution = solve_group(facing, target)
        models[name] = {"check": probabilities, "opponent_bet": bet,
                        "reference_witness": forward(rows, probabilities, bet, reference["policy"]),
                        "resolved_witness": forward(rows, probabilities, bet, solution["policy"]),
                        "resolved_policy": solution["policy"]}
    return {"schema": "conditional-fold-weighted-reach/v1", "fixture": specification(),
            "target": target, "models": models,
            "scope": "fixed upstream policies and opponent; no joint equilibrium claim"}


if __name__ == "__main__":
    print(json.dumps(serial(report()), indent=2))
