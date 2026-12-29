"""Restricted PLO4 equilibrium and response to a frozen opponent for #789.

A is unrestricted, B fixes one river policy, and C is an unrestricted OOP
best response to B's IP policy at every decision. The public chance law and
betting abstraction are those of plo4_modes.Game.
"""
from collections import defaultdict
import hashlib
import json

from .plo4 import FLOP, RANGES
from .plo4_modes import Game, TURNS, RIVERS, is_lock, maximize_response, maximin

TOL = 1e-8


def _ranges(infos):
    rows = defaultdict(dict)
    for row in infos:
        key = (row["player"], row["history"], row["turn"], row["river"])
        rows[key][row["hand"]] = row["reach"]
    return {key: {hand: mass / sum(hands.values()) for hand, mass in hands.items()}
            for key, hands in rows.items()}


def _drift(first, second):
    a, b = _ranges(first), _ranges(second)
    result = []
    for key in sorted(a.keys() & b.keys()):
        tv = sum(abs(a[key].get(h, 0.) - b[key].get(h, 0.))
                 for h in a[key].keys() | b[key].keys()) / 2
        result.append((key, tv))
    by_street = {}
    for key, tv in result:
        street = 2 if key[3] else 1 if key[2] else 0
        row = by_street.setdefault(street, {"shared_decisions": 0, "max_total_variation": 0.})
        row["shared_decisions"] += 1
        row["max_total_variation"] = max(row["max_total_variation"], tv)
    return {"shared_decisions": len(result), "only_a": len(a.keys() - b.keys()),
            "only_b": len(b.keys() - a.keys()),
            "max_total_variation": max((tv for _, tv in result), default=0.),
            "by_street": by_street}


def _street_summary(infos):
    rows = {}
    for row in infos:
        key = (row["street"], row["player"])
        acc = rows.setdefault(key, {"decision_mass": 0., "weighted_ev": 0., "actions": {}})
        mass = row["reach"]
        acc["decision_mass"] += mass
        acc["weighted_ev"] += mass * sum(p * q for p, q in
                                          zip(row["policy"], row["conditional_action_ev"]))
        for action, probability in zip(row["actions"], row["policy"]):
            acc["actions"][action] = acc["actions"].get(action, 0.) + mass * probability
    return [{"street": street, "player": player, "decision_mass": row["decision_mass"],
             "mean_conditional_ev_bb": row["weighted_ev"] / row["decision_mass"],
             "action_frequency": {a: w / row["decision_mass"] for a, w in row["actions"].items()}}
            for (street, player), row in sorted(rows.items())]


def solve(details=False, vector_control=False):
    import numpy as np
    import scipy

    if vector_control:
        from .plo4_vector_game import VectorGame
        from .plo4_vector_control import HANDS
        game = VectorGame()
    else:
        game = Game()
    payoff, flows = game.matrices()
    def lock_actions(key, actions):
        fold = (.8 if key[1] == HANDS[0][0] else .2) if vector_control else .8
        return tuple({"fold": fold, "call": 1 - fold, "raise_pot": 0.}[a] for a in actions)
    locks = {key: lock_actions(key, actions)
             for key, (_, actions, _) in game.infos[0].items() if is_lock(key)}
    if not locks:
        raise ValueError("no matching lock")
    locked_flow = game.constrain(flows, 0, locks)

    def equilibrium(flow0):
        x, lower = maximin(payoff, flow0, flows[1])
        y, negative_upper = maximin(-payoff.T, flows[1], flow0)
        gap = -negative_upper - lower
        if abs(gap) > TOL:
            raise ArithmeticError("equilibrium duality gap exceeds tolerance")
        return x, y, gap

    xa, ya, ga = equilibrium(flows[0])
    xb, yb, gb = equilibrium(locked_flow)
    xc, br0 = maximize_response(payoff, flows[0], yb)
    _, admissible0 = maximize_response(payoff, locked_flow, yb)

    def report(x, y, flow0, gap=None):
        policies = (game.policy(0, x), game.policy(1, y))
        root, infos, _ = game.evaluate(policies)
        flow_error = max(float(np.max(np.abs(flow0[0] @ x - flow0[1]))),
                         float(np.max(np.abs(flows[1][0] @ y - flows[1][1]))))
        if flow_error > TOL or abs(root - float(x @ (payoff @ y))) > TOL:
            raise ArithmeticError("realization or valuation residual exceeds tolerance")
        _, free0 = maximize_response(payoff, flows[0], y)
        _, legal0 = maximize_response(payoff, flow0, y)
        _, free1 = maximize_response(-payoff.T, flows[1], x)
        if gap is not None and (abs(legal0 - root) > TOL or abs(free1 + root) > TOL):
            raise ArithmeticError("equilibrium deviation exceeds tolerance")
        target = sum(r["reach"] for r in infos
                     if is_lock((r["player"], r["hand"], r["history"], r["turn"], r["river"])))
        return {"root_oop_ev_bb": root, "root_ip_ev_bb": -root,
                "lp_gap_bb": gap, "flow_residual": flow_error,
                "target_path_probability": target,
                "street_decisions": _street_summary(infos),
                "unrestricted_deviation_gain_bb": [max(0., free0 - root), max(0., free1 + root)],
                "admissible_oop_deviation_gain_bb": max(0., legal0 - root)}, infos

    a, ai = report(xa, ya, flows[0], ga)
    b, bi = report(xb, yb, locked_flow, gb)
    c, ci = report(xc, yb, flows[0])
    if abs(c["root_oop_ev_bb"] - br0) > TOL:
        raise ArithmeticError("frozen-opponent response value mismatch")
    specification = {"flop": FLOP, "ranges": RANGES, "turns": TURNS, "rivers": RIVERS,
                     "pot_bb": 10, "stacks_behind_bb": [100, 100], "rake": 0,
                     "actions": "check, pot, fold, call, river pot raise",
                     "lock": "OOP fold .8 call .2 raise 0 after five checks and IP pot on 2d",
                     "chance": "weighted compatible hands then uniform legal restricted cards"}
    if vector_control:
        specification.update(ranges=HANDS, actions="check, pot, fold, call; no raises",
                             lock="OOP fold .8/.2 by hand after five checks and IP pot on 2d",
                             chance="uniform 2x2 disjoint hands and 2x2 ordered public cards",
                             stacks_behind_bb="unbounded in vector fixture")
    digest = hashlib.sha256(json.dumps(specification, sort_keys=True,
                                       separators=(",", ":")).encode()).hexdigest()
    result = {"schema": "plo4-frozen-response/v1", "scipy_version": scipy.__version__,
            "fixture_sha256": digest, "specification": specification,
            "scope": "restricted public cards and betting, weighted disjoint hands",
            "c_opponent": "B IP behavioral policy frozen at every decision",
            "tolerance_bb": TOL, "modes": {"A": a, "B": b, "C": c},
            "b_admissible_oop_response_gain_bb": max(0., admissible0 - b["root_oop_ev_bb"]),
            "range_drift_a_b": _drift(ai, bi),
            "range_drift_b_c": _drift(bi, ci),
            "information_sets_sha256": hashlib.sha256(
                json.dumps([ai, bi, ci], sort_keys=True, separators=(",", ":")).encode()
            ).hexdigest()}
    if details:
        result["information_sets"] = {"A": ai, "B": bi, "C": ci}
    return result


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true", help="include reachable information sets")
    parser.add_argument("--vector-control", action="store_true", help="use the native vector test tree")
    args = parser.parse_args()
    print(json.dumps(solve(args.details, args.vector_control), indent=2, sort_keys=True))
