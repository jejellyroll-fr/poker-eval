"""Bounded #789 lock experiment with half-pot and pot bets on every street."""
import argparse
import hashlib
import json
from pathlib import Path

from .plo4_full_cfr import PlayerTree, train
from .plo4_full_modes import FullGame
from .plo4_frozen_response import _drift, _street_summary
from .plo4_modes import RIVERS, TURNS, is_lock
from .plo4_river_raise import betting_tree
from .plo4_river_verify import evaluate
from .plo4_vector_control import HANDS

TOL = 1e-8


def solve(turns=TURNS, rivers=RIVERS, tolerance=.05, iterations=5000):
    game = FullGame(turns, rivers, HANDS,
                    betting_tree(all_street_raises=True, include_half=True))
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if is_lock(key):
            fold = (0.8, 0.2)[HANDS[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold,
                                "raise_pot": 0.}[a] for a in actions)
    if not locks or not any("bet_half" in actions for _, actions, _ in game.infos[0].values()):
        raise ArithmeticError("missing lock or half-pot action")
    free = [PlayerTree(game, p) for p in (0, 1)]
    constrained = [PlayerTree(game, 0, locks), free[1]]
    xa, ya, na, ga = train(payoff, free, tolerance, iterations)
    xb, yb, nb, gb = train(payoff, constrained, tolerance, iterations)
    xc, br = free[0].best_response(payoff @ yb)

    def report(x, y, fixed, gap):
        root = float(x @ (payoff @ y))
        policies = (game.policy(0, x), game.policy(1, y))
        if fixed:
            policies[0].update(locks)
            for key, probs in locks.items():
                parent, _, ids = game.infos[0][key]
                if max(abs(x[i] - x[parent] * p) for i, p in zip(ids, probs)) > TOL:
                    raise ArithmeticError("lock residual exceeds tolerance")
        policy_root, infos, _ = game.evaluate(policies)
        args = dict(all_street_raises=True, include_half=True)
        replay = evaluate(HANDS, turns, rivers, policies, **args)
        free0 = evaluate(HANDS, turns, rivers, policies, 0, **args)
        legal0 = evaluate(HANDS, turns, rivers, policies, 0, locks if fixed else None, **args)
        best1 = evaluate(HANDS, turns, rivers, policies, 1, **args)
        _, seq_free0 = free[0].best_response(payoff @ y)
        _, seq_legal0 = (constrained if fixed else free)[0].best_response(payoff @ y)
        _, seq_neg1 = free[1].best_response(-payoff.T @ x)
        if max(abs(root - replay), abs(root - policy_root), abs(free0 - seq_free0),
               abs(legal0 - seq_legal0), abs(best1 + seq_neg1)) > TOL:
            raise ArithmeticError("independent state-tree mismatch")
        for p, plan in enumerate((x, y)):
            import numpy as np
            if np.max(np.abs(flows[p][0] @ plan - flows[p][1])) > TOL:
                raise ArithmeticError("flow mismatch")
        target = sum(r["reach"] for r in infos if is_lock(
            (r["player"], r["hand"], r["history"], r["turn"], r["river"])))
        return {"root_oop_ev_bb": root, "gap_bb": gap, "target_path_probability": target,
                "street_decisions": _street_summary(infos),
                "admissible_oop_gain_bb": max(0., legal0 - root),
                "unrestricted_gain_bb": [max(0., free0 - root), max(0., root - best1)]}, infos

    a, ai = report(xa, ya, False, ga)
    b, bi = report(xb, yb, True, gb)
    c, ci = report(xc, yb, False, None)
    modes = {"A": a, "B": b, "C": c}
    if abs(modes["C"]["root_oop_ev_bb"] - br) > TOL:
        raise ArithmeticError("frozen response mismatch")
    spec = {"hands": HANDS, "turns": turns, "rivers": rivers,
            "chance": "uniform disjoint pairs and legal restricted public cards",
            "actions": "check, half-pot, pot, fold, call, one legal pot raise per street",
            "pot_bb": 10, "sunk_bb": 5, "stack_behind_bb": 100, "rake": 0,
            "lock": "OOP facing pot after five checks on 2d",
            "fold_by_oop_hand": [0.8, 0.2], "locked_raise_probability": 0}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "plo4-multi-size-lock/v1", "fixture_sha256": digest,
            "specification": spec, "ordered_deals": len(game.deals),
            "sequences": game.n, "iterations": {"A": na, "B": nb},
            "gap_tolerance_bb": tolerance, "converged": max(ga, gb) <= tolerance,
            "modes": modes, "c_opponent": "B IP policy frozen at every decision",
            "range_drift_a_b": _drift(ai, bi), "range_drift_b_c": _drift(bi, ci),
            "scope": "restricted public cards and bet sizes; float64 research solver",
            "native_certified": False}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    result = solve()
    if not result["converged"]:
        parser.error("gap tolerance not reached")
    with args.output.open("x") as out:
        json.dump(result, out, sort_keys=True, indent=2)
        out.write("\n")
