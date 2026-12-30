"""Weighted, card-compatible PLO4 lock experiment for #789.

The private prior is the product of the declared range weights, conditioned
on disjoint cards. Public cards are uniform conditional on both holdings.
This is a finite research game, not a certificate for the native backend.
"""
import argparse
import hashlib
import json
import math
from itertools import product
from pathlib import Path

from .plo4 import DECK, FLOP, shares
from .plo4_full_cfr import PlayerTree, train
from .plo4_full_modes import FullGame, maximize_response, maximin
from .plo4_frozen_response import _drift, _street_summary
from .plo4_modes import is_lock

HANDS = ((("Kc", "Kh", "9c", "9h"), ("Kd", "Ad", "Qd", "Jc")),
         (("Ah", "Qc", "Jd", "Tc"), ("Kc", "As", "8d", "4c")))
WEIGHTS = ((3, 2), (2, 1))
FOLDS = (0.8, 0.2)
TOL = 1e-8
STACK_BB = 100


def betting_tree(street=0, actor=0, checks=0, owed=0, pot=10,
                 spent=(0, 0), history=()):
    """No-raise tree with pot bets capped by the 100 BB effective stack."""
    def close(next_pot, next_spent, next_history):
        if street == 2:
            return ("terminal", next_pot, -next_spent[0] - 5)
        return betting_tree(street + 1, 0, 0, 0, next_pot, next_spent, next_history)

    if owed:
        fold = pot - spent[0] - 5 if actor == 1 else -spent[0] - 5
        paid = list(spent)
        paid[actor] += owed
        return ("decision", actor, street, history, ("fold", "call"),
                (("terminal", 0, fold),
                 close(pot + owed, tuple(paid), history + ("call",))))
    check = (close(pot, spent, history + ("check",)) if checks else
             betting_tree(street, 1 - actor, 1, 0, pot, spent, history + ("check",)))
    size = min(pot, STACK_BB - spent[0], STACK_BB - spent[1])
    if size <= 0:
        return check
    paid = list(spent)
    paid[actor] += size
    bet = betting_tree(street, 1 - actor, 0, size, pot + size, tuple(paid),
                       history + ("bet_pot",))
    return ("decision", actor, street, history, ("check", "bet_pot"), (check, bet))


def private_pairs(hands=HANDS, weights=WEIGHTS):
    if len(hands) != 2 or len(weights) != 2:
        raise ValueError("two seats required")
    for seat, ws in zip(hands, weights):
        if len(seat) != len(ws) or not seat or len({frozenset(h) for h in seat}) != len(seat):
            raise ValueError("invalid private range")
        if any(len(h) != 4 or len(set(h)) != 4 or
               any(c not in DECK or c in FLOP for c in h) for h in seat):
            raise ValueError("invalid private cards")
        if any(not isinstance(w, (int, float)) or not 0 <= w < float("inf") for w in ws):
            raise ValueError("invalid private weights")
    pairs = [(i, j, weights[0][i] * weights[1][j])
             for i, j in product(range(len(hands[0])), range(len(hands[1])))
             if not set(hands[0][i]).intersection(hands[1][j])
             and weights[0][i] * weights[1][j] > 0]
    total = sum(w for _, _, w in pairs)
    if not total or not math.isfinite(total):
        raise ValueError("no finite compatible private mass")
    return [(i, j, w / total) for i, j, w in pairs]


def weighted_deals(turns=None, rivers=None):
    for subset in (turns, rivers):
        if subset is not None and (not subset or len(set(subset)) != len(subset)
                                   or any(c not in DECK for c in subset)):
            raise ValueError("invalid public card subset")
    deals = []
    for i, j, prior in private_pairs():
        dead = set((*FLOP, *HANDS[0][i], *HANDS[1][j]))
        ts = [c for c in (turns or DECK) if c not in dead]
        if not ts:
            raise ValueError("no legal turn")
        for t in ts:
            rs = [c for c in (rivers or DECK) if c not in dead and c != t]
            if not rs:
                raise ValueError("no legal river")
            for r in rs:
                share = float(shares(HANDS[0][i], HANDS[1][j], (*FLOP, t, r)))
                deals.append((i, j, t, r, share, prior / len(ts) / len(rs)))
    if abs(sum(d[5] for d in deals) - 1) > TOL:
        raise ArithmeticError("chance mass mismatch")
    return deals


def make_game(turns=None, rivers=None):
    return FullGame(turns, rivers, HANDS, betting_tree=betting_tree(),
                    deals=weighted_deals(turns, rivers))


def solve(turns=None, rivers=None, tolerance=.02, iterations=5000, exact=False,
          lock_turn="2d"):
    import numpy as np

    if not math.isfinite(tolerance) or tolerance <= 0 or iterations < 1:
        raise ValueError("positive finite tolerance and iteration limit required")
    if lock_turn not in ("2d", "any"):
        raise ValueError("invalid lock turn")

    def matches(key):
        return is_lock(key) if lock_turn == "2d" else (
            key[0] == 0 and key[2] == ("check",) * 5 + ("bet_pot",) and bool(key[3]))

    game = make_game(turns, rivers)
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if matches(key):
            fold = FOLDS[HANDS[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold}[a] for a in actions)
    if not locks:
        raise ValueError("no matching lock")
    free = [PlayerTree(game, p) for p in (0, 1)]
    constrained = [PlayerTree(game, 0, locks), free[1]]
    if exact:
        locked_flow = game.constrain(flows, 0, locks)
        solutions = []
        for flow in (flows[0], locked_flow):
            x, lower = maximin(payoff, flow, flows[1])
            y, neg_upper = maximin(-payoff.T, flows[1], flow)
            gap = -neg_upper - lower
            if abs(gap) > TOL:
                raise ArithmeticError("LP gap exceeds tolerance")
            solutions.append((x, y, 0, max(0., gap)))
    else:
        solutions = [train(payoff, trees, tolerance, iterations)
                     for trees in (free, constrained)]
    xa, ya, na, ga = solutions[0]
    xb, yb, nb, gb = solutions[1]
    xc, br = free[0].best_response(payoff @ yb)

    def report(x, y, fixed, gap):
        root = float(x @ (payoff @ y))
        for p, plan in enumerate((x, y)):
            if np.max(np.abs(flows[p][0] @ plan - flows[p][1])) > TOL:
                raise ArithmeticError("flow residual exceeds tolerance")
        policies = (game.policy(0, x), game.policy(1, y))
        if fixed:
            policies[0].update(locks)
            for key, probs in locks.items():
                parent, _, ids = game.infos[0][key]
                if max(abs(x[i] - x[parent] * p) for i, p in zip(ids, probs)) > TOL:
                    raise ArithmeticError("lock residual exceeds tolerance")
        replay, infos, _ = game.evaluate(policies)
        if abs(replay - root) > TOL:
            raise ArithmeticError("policy replay mismatch")
        _, free0 = free[0].best_response(payoff @ y)
        _, legal0 = (constrained if fixed else free)[0].best_response(payoff @ y)
        _, neg1 = free[1].best_response(-payoff.T @ x)
        target = sum(r["reach"] for r in infos if matches(
            (r["player"], r["hand"], r["history"], r["turn"], r["river"])))
        return {"root_oop_ev_bb": root, "gap_bb": gap,
                "admissible_oop_gain_bb": max(0., legal0 - root),
                "unrestricted_gain_bb": [max(0., free0 - root), max(0., neg1 + root)],
                "target_path_probability": target, "street_decisions": _street_summary(infos)}, infos

    a, ai = report(xa, ya, False, ga)
    b, bi = report(xb, yb, True, gb)
    c, ci = report(xc, yb, False, None)
    if abs(c["root_oop_ev_bb"] - br) > TOL:
        raise ArithmeticError("frozen response replay mismatch")
    spec = {"flop": FLOP, "hands": HANDS, "weights": WEIGHTS,
            "turns": turns or "full_deck", "rivers": rivers or "full_deck",
            "prior": "product conditioned on disjoint holdings",
            "actions": "check, pot capped by effective stack, fold, call; no raises",
            "pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
            "lock": "OOP after five checks then pot", "lock_turn": lock_turn,
            "fold_by_oop_hand": FOLDS}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "plo4-blocked-lock/v1", "fixture_sha256": digest,
            "specification": spec, "private_pairs": private_pairs(),
            "ordered_deals": len(game.deals), "sequences": game.n,
            "iterations": {"A": na, "B": nb}, "gap_tolerance_bb": tolerance,
            "converged": max(ga, gb) <= tolerance, "modes": {"A": a, "B": b, "C": c},
            "range_drift_a_b": _drift(ai, bi), "range_drift_b_c": _drift(bi, ci),
            "scope": "weighted blocked ranges; bounded betting; float64 research solver",
            "native_certified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exact", action="store_true", help="use sequence-form LP on a restricted subset")
    parser.add_argument("--restricted", action="store_true", help="use a small public card subset")
    parser.add_argument("--iterations", type=int, default=5000)
    parser.add_argument("--lock-turn", choices=("2d", "any"), default="2d")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    if args.exact and not args.restricted:
        parser.error("--exact requires --restricted for the CLI")
    turns, rivers = (("2d", "2s", "Kc"), ("3d", "3s", "As")) if args.restricted else (None, None)
    result = solve(turns, rivers, iterations=args.iterations, exact=args.exact,
                   lock_turn=args.lock_turn)
    result["status"] = "ok" if result["converged"] else "unconverged"
    with args.output.open("x") as out:
        json.dump(result, out, sort_keys=True, indent=2)
        out.write("\n")
    raise SystemExit(0 if result["converged"] else 2)
