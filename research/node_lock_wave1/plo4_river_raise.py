"""Bounded PLO4 lock experiment with a legal pot raise on the river.

The public cards are restricted. Earlier streets allow check and pot bet,
fold and call. The river also permits one pot raise when legal. This is a
research reference and does not certify the native traversal.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from .plo4 import Betting, FLOP
from .plo4_full_modes import FullGame, maximin, maximize_response
from .plo4_frozen_response import _drift, _street_summary
from .plo4_modes import TURNS, RIVERS, is_lock
from .plo4_vector_control import HANDS

TOL = 1e-8
SEAT_HANDS = (HANDS[1], HANDS[0])


def betting_tree(state=Betting(), history=(), all_street_raises=False):
    """Compile the declared action abstraction using pot-limit state rules."""
    if state.terminal:
        if state.terminal == "showdown":
            return ("terminal", state.pot, -state.spent[0] - 5)
        return ("terminal", 0, state.payoff(0)[0])
    actions = tuple(a for a in state.actions()
                    if a in ("check", "bet_pot", "fold", "call")
                    or (a == "raise_pot" and (state.street == 2 or all_street_raises)))
    if not actions:
        raise ValueError("no legal actions")
    children = tuple(betting_tree(state.apply(a), history + (a,), all_street_raises)
                     for a in actions)
    return ("decision", state.actor, state.street, history, actions, children)


def solve(details=False, all_street_raises=False):
    import numpy as np

    game = FullGame(TURNS, RIVERS, SEAT_HANDS, betting_tree(all_street_raises=all_street_raises))
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if is_lock(key):
            fold = (0.8, 0.2)[SEAT_HANDS[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold,
                                "raise_pot": 0.}[a] for a in actions)
    if not locks or not any("raise_pot" in actions for _, actions, _ in
                            game.infos[0].values()):
        raise ValueError("missing lock or river raise")
    constrained = game.constrain(flows, 0, locks)

    def equilibrium(flow):
        x, lower = maximin(payoff, flow, flows[1])
        y, negative_upper = maximin(-payoff.T, flows[1], flow)
        if abs(-negative_upper - lower) > TOL:
            raise ArithmeticError("uncertified equilibrium gap")
        return x, y, -negative_upper - lower

    xa, ya, ga = equilibrium(flows[0])
    xb, yb, gb = equilibrium(constrained)
    xc, br = maximize_response(payoff, flows[0], yb)

    def report(x, y, flow, gap):
        for plan, (matrix, rhs) in zip((x, y), (flow, flows[1])):
            if np.max(np.abs(matrix @ plan - rhs)) > TOL:
                raise ArithmeticError("flow residual exceeds tolerance")
        policies = (game.policy(0, x), game.policy(1, y))
        if flow is constrained:
            policies[0].update(locks)
        root, infos, _ = game.evaluate(policies)
        if abs(root - float(x @ (payoff @ y))) > TOL:
            raise ArithmeticError("policy replay mismatch")
        _, free0 = maximize_response(payoff, flows[0], y)
        _, legal0 = maximize_response(payoff, flow, y)
        _, negative_free1 = maximize_response(-payoff.T, flows[1], x)
        if gap is not None and max(legal0 - root, negative_free1 + root) > TOL:
            raise ArithmeticError("admissible deviation exceeds tolerance")
        return {"root_oop_ev_bb": root, "gap_bb": gap,
                "admissible_oop_gain_bb": max(0., legal0 - root),
                "unrestricted_gain_bb": [max(0., free0 - root),
                                         max(0., negative_free1 + root)],
                "target_path_probability": sum(r["reach"] for r in infos if is_lock(
                    (r["player"], r["hand"], r["history"], r["turn"], r["river"]))),
                "street_decisions": _street_summary(infos)}, infos

    a, ai = report(xa, ya, flows[0], ga)
    b, bi = report(xb, yb, constrained, gb)
    c, ci = report(xc, yb, flows[0], None)
    if abs(c["root_oop_ev_bb"] - br) > TOL:
        raise ArithmeticError("frozen response replay mismatch")
    spec = {"flop": FLOP, "hands": SEAT_HANDS, "turns": TURNS, "rivers": RIVERS,
            "chance": "uniform disjoint pairs, then legal restricted cards",
            "actions": "check, pot, fold, call; one pot raise on river only",
            "pot_bb": 10, "stack_behind_bb": 100, "sunk_bb": 5, "rake": 0,
            "lock": "OOP facing river pot after five checks, turn 2d",
            "fold_by_oop_hand": [0.8, 0.2], "raise_probability_when_locked": 0}
    if all_street_raises:
        spec["actions"] = "check, pot, fold, call; one legal pot raise per street"
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result = {"schema": "plo4-all-street-raises/v1" if all_street_raises else "plo4-river-raise/v1", "fixture_sha256": digest,
              "specification": spec, "tolerance_bb": TOL,
              "ordered_deals": len(game.deals), "sequences": game.n,
              "c_opponent": "B IP policy frozen at every decision",
              "scope": "restricted public cards and betting; research only",
              "modes": {"A": a, "B": b, "C": c},
              "range_drift_a_b": _drift(ai, bi), "range_drift_b_c": _drift(bi, ci)}
    if details:
        result["information_sets"] = {"A": ai, "B": bi, "C": ci}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--details", action="store_true")
    parser.add_argument("--all-street-raises", action="store_true")
    args = parser.parse_args()
    output = args.output_dir or Path(tempfile.mkdtemp(prefix="plo4-river-raise-"))
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "report.json"
    if artifact.exists():
        parser.error("report.json already exists")
    try:
        result = solve(args.details, args.all_street_raises)
        result["status"] = "ok"
    except (ValueError, ArithmeticError, RuntimeError) as error:
        result = {"status": "refused", "reason": str(error)}
    artifact.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(artifact)
    raise SystemExit(0 if result["status"] == "ok" else 2)
