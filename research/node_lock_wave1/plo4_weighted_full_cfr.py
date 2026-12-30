"""Full-public-chance CFR+ for the weighted, blocked PLO4 reference ranges."""
import argparse
from collections import defaultdict
from fractions import Fraction
import hashlib
import json

from .plo4 import DECK, FLOP, RANGES, compatible_pairs, shares
from .plo4_full_modes import FullGame
from .plo4_full_cfr import PlayerTree, train
from .plo4_full_response import HISTORY, tree
from .plo4_modes import is_lock


def weighted_deals(turns=None, rivers=None):
    """Enumerate legal ordered public cards with product-weight private mass."""
    for subset in (turns, rivers):
        if subset is not None and (not subset or len(set(subset)) != len(subset)
                                   or not set(subset) <= set(DECK) - set(FLOP)):
            raise ValueError("invalid public cards")
    pairs = compatible_pairs()
    total = sum(w for _, _, w in pairs)
    indices = [{h: i for i, (h, _) in enumerate(seat)} for seat in RANGES]
    deals = []
    equity = mass = Fraction(0)
    for a, b, weight in pairs:
        dead = set((*FLOP, *a, *b))
        ts = [c for c in (turns if turns is not None else DECK) if c not in dead]
        if not ts:
            raise ValueError("no legal turn")
        for t in ts:
            rs = [c for c in (rivers if rivers is not None else DECK) if c not in dead and c != t]
            if not rs:
                raise ValueError("no legal river")
            probability = weight / total / len(ts) / len(rs)
            for r in rs:
                share = shares(a, b, (*FLOP, t, r))
                equity += probability * share
                mass += probability
                deals.append((indices[0][a], indices[1][b], t, r, float(share), float(probability)))
    if mass != 1:
        raise ArithmeticError("chance mass mismatch")
    return deals, equity


def target_reach(game, x, y, lock_turn):
    """Reach of the target public decision, with hidden hands kept separate."""
    mass = 0.
    hands = [[0.] * len(seat) for seat in game.hands]
    for i, j, turn, river, _, weight in game.deals:
        if lock_turn != "any" and turn != lock_turn:
            continue
        oop, ip = game.hands[0][i], game.hands[1][j]
        parent, _, _ = game.infos[0][(0, oop, HISTORY, turn, river)]
        _, actions, ids = game.infos[1][(1, ip, HISTORY[:-1], turn, river)]
        reach = weight * x[parent] * y[ids[actions.index("bet_pot")]]
        mass += reach
        hands[0][i] += reach
        hands[1][j] += reach
    return {"probability": mass, "conditional_hands": [
        [v / mass for v in seat] if mass else None for seat in hands]}


def street_profile(game, x, y):
    """Replay reached decisions and aggregate conditional values by street."""
    groups = defaultdict(lambda: {"mass": 0., "value": 0., "actions": defaultdict(float),
                                  "action_values": defaultdict(float), "available": defaultdict(float)})
    plans = (x, y)
    root = 0.
    for i, j, turn, river, share, weight in game.deals:
        hands = (game.hands[0][i], game.hands[1][j])

        def visit(node, reach):
            if node[0] == "terminal":
                return node[1] * share + node[2]
            _, player, street, history, actions, children = node
            key = (player, hands[player], history, turn if street >= 1 else "",
                   river if street >= 2 else "")
            parent, _, ids = game.infos[player][key]
            denominator = plans[player][parent]
            if denominator <= 0 and reach > 0:
                raise ArithmeticError("positive reach with zero parent")
            probs = ([float(plans[player][index] / denominator) for index in ids]
                     if denominator > 0 else [1 / len(ids)] * len(ids))
            group = groups[player, street] if reach > 0 else None
            if group is not None:
                group["mass"] += reach
            value = 0.
            for action, prob, child in zip(actions, probs, children):
                child_value = visit(child, reach * prob)
                value += prob * child_value
                if group is not None:
                    group["actions"][action] += reach * prob
                    group["action_values"][action] += reach * (child_value if player == 0 else -child_value)
                    group["available"][action] += reach
            if group is not None:
                group["value"] += reach * (value if player == 0 else -value)
            return value

        root += weight * visit(game.tree, weight)
    rows = [{"player": p, "street": s, "decision_visit_mass": g["mass"],
             "conditional_ev_bb": g["value"] / g["mass"],
             "action_frequencies": {a: v / g["mass"] for a, v in g["actions"].items()},
             "action_available_mass": dict(g["available"]),
             "conditional_action_ev_bb": {a: v / g["available"][a] for a, v in g["action_values"].items()}}
            for (p, s), g in sorted(groups.items())]
    return root, rows


def target_drift(reference, candidate):
    a, b = reference["conditional_hands"], candidate["conditional_hands"]
    return [sum(abs(x - y) for x, y in zip(left, right)) / 2
            if left is not None and right is not None else None
            for left, right in zip(a, b)]


def solve(turns=None, rivers=None, tolerance=.02, iterations=1000, lock_turn="2d"):
    import numpy as np
    if lock_turn not in ("2d", "any"):
        raise ValueError("invalid lock turn")
    deals, showdown = weighted_deals(turns, rivers)
    hands = tuple(tuple(h for h, _ in seat) for seat in RANGES)
    game = FullGame(hands=hands, deals=deals, betting_tree=tree(stack_bb=100))
    payoff, flows = game.matrices()
    locks = {}
    fold_by_hand = (.8, .2, .6, .4)
    for key, (_, actions, _) in game.infos[0].items():
        match = is_lock(key) if lock_turn == "2d" else (
            key[0] == 0 and key[2] == HISTORY and bool(key[4]))
        if match:
            fold = fold_by_hand[hands[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold}[a] for a in actions)
    if not locks:
        raise ValueError("no matching lock")
    free = [PlayerTree(game, p) for p in (0, 1)]
    constrained = [PlayerTree(game, 0, locks), free[1]]
    xa, ya, na, ga = train(payoff, free, tolerance, iterations)
    xb, yb, nb, gb = train(payoff, constrained, tolerance, iterations)
    xc, br = free[0].best_response(payoff @ yb)

    def report(x, y, trees, gap):
        residual = max(float(np.max(np.abs(flow @ plan - rhs)))
                       for (flow, rhs), plan in zip(flows, (x, y)))
        if residual > 1e-8:
            raise ArithmeticError("flow residual exceeds tolerance")
        root = float(x @ (payoff @ y))
        _, legal = trees[0].best_response(payoff @ y)
        _, unrestricted = free[0].best_response(payoff @ y)
        _, opponent = free[1].best_response(-payoff.T @ x)
        lock_error = max((abs(x[i] - x[parent] * p)
                          for key, probs in locks.items()
                          for parent, _, ids in (game.infos[0][key],)
                          for i, p in zip(ids, probs)), default=0.) if trees is constrained else 0.
        if lock_error > 1e-8:
            raise ArithmeticError("lock residual exceeds tolerance")
        replay, streets = street_profile(game, x, y)
        if abs(replay - root) > 1e-8:
            raise ArithmeticError("policy replay mismatch")
        root_rows = []
        for key, (parent, actions, ids) in game.infos[0].items():
            if key[2] == ():
                root_rows.append({"hand": key[1], "actions": actions,
                                  "probabilities": [float(x[i] / x[parent]) for i in ids]})
        return {"root_oop_ev_bb": root, "gap_bb": gap, "flow_residual": residual,
                "lock_residual": lock_error, "admissible_oop_gain_bb": max(0., legal - root),
                "unrestricted_gain_bb": [max(0., unrestricted - root), max(0., opponent + root)],
                "target": target_reach(game, x, y, lock_turn), "oop_root_policy": root_rows,
                "street_decisions": streets}

    a = report(xa, ya, free, ga)
    b = report(xb, yb, constrained, gb)
    c = report(xc, yb, free, None)
    if abs(c["root_oop_ev_bb"] - br) > 1e-8:
        raise ArithmeticError("best response valuation mismatch")
    spec = {"flop": FLOP, "ranges": RANGES, "turns": turns or "full_deck",
            "rivers": rivers or "full_deck", "lock_turn": lock_turn,
            "fold_by_oop_hand": fold_by_hand, "lock_history": HISTORY,
            "actions": "check, pot bet capped by effective stack, fold, call; no raises",
            "pot_bb": 10, "sunk_bb": [5, 5], "stack_bb": 100, "rake": 0}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "plo4-weighted-full-cfr/v1", "fixture_sha256": digest,
            "specification": spec, "ordered_deals": len(deals), "showdown_oop_share": str(showdown),
            "sequences": game.n, "iterations": {"A": na, "B": nb}, "tolerance_bb": tolerance,
            "converged": ga <= tolerance and gb <= tolerance,
            "C": "OOP best response to B IP policy frozen at every decision",
            "target_range_tv_a_b": target_drift(a["target"], b["target"]),
            "target_range_tv_b_c": target_drift(b["target"], c["target"]),
            "modes": {"A": a, "B": b, "C": c}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restricted", action="store_true")
    parser.add_argument("--lock-turn", choices=("2d", "any"), default="2d")
    parser.add_argument("--iterations", type=int, default=8000)
    parser.add_argument("--tolerance", type=float, default=.02)
    args = parser.parse_args()
    turns, rivers = (("2d", "2s"), ("3d", "3s")) if args.restricted else (None, None)
    result = solve(turns, rivers, args.tolerance, args.iterations, args.lock_turn)
    print(json.dumps(result, indent=2, allow_nan=False))
    raise SystemExit(0 if result["converged"] else 2)
