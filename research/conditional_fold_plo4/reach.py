"""Exact one-actor PLO4 reach constraints with upstream choices.

The opponent is fixed. The river lead and flop exit are chosen before the
facing-bet decision. Chance and opponent probabilities enter utility and
conditioning mass, while own choices enter the sequence-flow constraints.
"""
from dataclasses import replace
from fractions import Fraction as F
import hashlib
import json

from .oracle import BOARDS, fixture, solve_group, evaluate
from research.node_lock_wave1.plo4 import FLOP
from research.node_lock_wave1.plo4_vector_control import HANDS
from research.strategic_constraints.constrained_equilibrium import solve_lp_max, InfeasibleLP

BET = (F(3, 4), F(1, 4))


def build():
    rows = fixture()
    prior_mass = sum((row.weight for row in rows), F(0))
    if prior_mass <= 0:
        raise ValueError("positive joint prior required")
    keys, parent, objective, numerator, denominator = [], {}, {}, {}, {}
    def variable(key):
        keys.append(key)
        objective[key] = numerator[key] = denominator[key] = F(0)
        return key

    for hand in range(2):
        go = variable(("flop", hand, "go"))
        leave = variable(("flop", hand, "bet"))
        parent[("root", hand)] = (None, (go, leave))
        hand_rows = [r for r in rows if r.key[1] == hand]
        for row in hand_rows:
            board = row.key[0]
            b = BOARDS.index(board)
            chance = row.weight / prior_mass
            equity = (row.values[1] + 15) / 30
            showdown = 10 * equity - 5
            called = 30 * equity - 15
            # A flop pot bet folds the opponent half the time and otherwise
            # goes to showdown. A river lead is always called.
            objective[leave] += chance * (5 + called) / 2
            lead = variable(("river", board, hand, "lead"))
            check = variable(("river", board, hand, "check"))
            parent[("river", board, hand)] = (go, (lead, check))
            objective[lead] += chance * called
            objective[check] += chance * (1 - BET[b]) * showdown
            actions = []
            for action, value in zip(row.actions, row.values):
                key = variable(("facing", board, hand, action))
                actions.append(key)
                mass = chance * BET[b]
                objective[key] += mass * value
                denominator[key] += mass
                if action == "fold":
                    numerator[key] += mass
            parent[("facing", board, hand)] = (check, tuple(actions))
    return keys, parent, objective, numerator, denominator


def solve(lower=F(4, 5), upper=None, maximize=True, minimum_mass=F(0)):
    lower, upper = F(lower), F(lower if upper is None else upper)
    minimum_mass = F(minimum_mass)
    if not 0 <= lower <= upper <= 1 or not 0 <= minimum_mass <= 1:
        raise ValueError("invalid fold interval")
    keys, parent, objective, numerator, denominator = build()
    index = {k: i for i, k in enumerate(keys)}
    def vector(terms):
        return [terms.get(k, F(0)) for k in keys]
    equalities = []
    for ancestor, children in parent.values():
        terms = {child: F(1) for child in children}
        if ancestor is not None:
            terms[ancestor] = -F(1)
        equalities.append((vector(terms), F(1) if ancestor is None else F(0)))
    bounds = []
    for sign, bound in ((F(1), upper), (-F(1), lower)):
        bounds.append((vector({k: sign * (numerator[k] - bound * denominator[k])
                               for k in keys}), F(0)))
    if minimum_mass:
        bounds.append((vector({k: -denominator[k] for k in keys}), -minimum_mass))
    cost = vector(objective)
    try:
        plan = solve_lp_max(cost if maximize else [-v for v in cost], bounds, equalities)
    except InfeasibleLP:
        return {"status": "infeasible"}
    mass = sum(denominator[k] * plan[index[k]] for k in keys)
    if not mass:
        return {"status": "abstain", "reason": "zero on-path facing-bet mass",
                "closed_relaxation_value_bb": sum(c * x for c, x in zip(cost, plan))}
    fold = sum(numerator[k] * plan[index[k]] for k in keys) / mass
    policy = {}
    for name, (ancestor, children) in parent.items():
        reach = plan[index[ancestor]] if ancestor is not None else F(1)
        policy[name] = tuple(plan[index[k]] / reach for k in children) if reach else (
            (F(1, len(children)),) * len(children))
    direct_value, direct_mass, direct_fold = evaluate_tree(policy)
    value = sum(c * x for c, x in zip(cost, plan))
    if value != direct_value or mass != direct_mass or fold != direct_fold or not lower <= fold <= upper:
        raise ArithmeticError("direct tree evaluation disagrees with sequence plan")
    return {"status": "optimal", "value_bb": value, "facing_mass": mass,
            "fold_rate": fold, "policy": policy, "feasibility_residual": F(0)}


def evaluate_tree(policy):
    """Independent forward evaluation of behavioral probabilities."""
    rows = fixture()
    prior_mass = sum((row.weight for row in rows), F(0))
    if prior_mass <= 0:
        raise ValueError("positive joint prior required")
    value = mass = folds = F(0)
    for hand in range(2):
        go, leave = policy["root", hand]
        group = [r for r in rows if r.key[1] == hand]
        for row in group:
            board = row.key[0]
            chance = row.weight / prior_mass
            bet = BET[BOARDS.index(board)]
            equity = (row.values[1] + 15) / 30
            called = 30 * equity - 15
            lead, check = policy["river", board, hand]
            response = policy["facing", board, hand]
            value += chance * (leave * (5 + called) / 2 + go * (
                lead * called + check * ((1-bet) * (10*equity-5) +
                                         bet * sum(p*q for p, q in zip(response, row.values)))))
            exposure = chance * go * check * bet
            mass += exposure
            folds += exposure * response[0]
    return value, mass, folds / mass if mass else None


def report():
    rows = fixture()
    weighted = tuple(replace(r, weight=r.weight * BET[BOARDS.index(r.key[0])]) for r in rows)
    reference = solve_group(weighted, F(4, 5))
    # Replay the fixed reference policy after an explicit change in upstream
    # check frequency on the first board. This changes the on-path denominator.
    shifted = tuple(replace(r, weight=r.weight * BET[BOARDS.index(r.key[0])] *
                            (F(1, 4) if r.key[0] == BOARDS[0] else F(1))) for r in rows)
    _, reference_rate = evaluate(weighted, reference["policy"])
    _, shifted_rate = evaluate(shifted, reference["policy"])
    spec = {"flop": FLOP, "hands": HANDS, "boards": BOARDS,
            "board_weights": [1, 4], "opponent_bet": list(map(str, BET)),
            "prior": "normalized joint board and private-hand row weights",
            "constraint": "on-path fold mass / facing mass", "opponent": "fixed",
            "flop_exit": "pot bet, half folds, otherwise showdown",
            "river_lead": "always called", "pot_bb": 10, "sunk_bb": 5,
            "stacks_behind_bb": [100, 100], "rake": 0}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "conditional-fold-plo4-reach/v2", "fixture_sha256": digest,
            "specification": spec, "reference_fold_rate": reference_rate,
            "shifted_reference_fold_rate": shifted_rate,
            "on_path_max": solve(), "on_path_min": solve(maximize=False),
            "positive_mass_max": solve(minimum_mass=F(1, 20)),
            "positive_mass_min": solve(maximize=False, minimum_mass=F(1, 20)),
            "interval": solve(F(1, 2), F(4, 5)),
            "scope": "one optimized actor; fixed opponent; no two-player equilibrium"}


if __name__ == "__main__":
    def serialize(value):
        if isinstance(value, dict):
            return {str(k): serialize(v) for k, v in value.items()}
        if isinstance(value, (tuple, list)):
            return [serialize(v) for v in value]
        return str(value) if isinstance(value, F) else value
    print(json.dumps(serialize(report()), indent=2))
