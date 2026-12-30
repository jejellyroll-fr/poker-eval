"""Sequence-form A/B/C for the bounded full-public-chance PLO4 fixture.

The tree has no raises. Private ranges contain two hands per seat. This is a
floating-point LP reference, not a certificate for unrestricted PLO4.
"""
from collections import defaultdict
import hashlib
import json

from .plo4_full_response import HISTORY, TOL, deals_for, tree
from .plo4_full_chance import POT_BB, STACK_BB, SUNK_BB
from .plo4 import FLOP
from .plo4_vector_control import HANDS
from .plo4_modes import Game, is_lock
from .plo4_frozen_response import _drift, _street_summary


def _lp(*args, **kwargs):
    from scipy.optimize import linprog
    result = linprog(*args, **kwargs, method="highs-ipm", options={"time_limit": 180})
    if not result.success:
        raise RuntimeError(result.message)
    return result


def maximize_response(payoff, flow, opponent):
    result = _lp(-(payoff @ opponent), A_eq=flow[0], b_eq=flow[1], bounds=(0, None))
    return result.x, -result.fun


def maximin(payoff, flow0, flow1):
    import numpy as np
    from scipy.sparse import hstack, csr_matrix
    e, rhs0 = flow0
    f, rhs1 = flow1
    nx, nv = payoff.shape[0], f.shape[0]
    result = _lp(np.r_[np.zeros(nx), -rhs1],
                 A_ub=hstack((-payoff.T, f.T), format="csr"),
                 b_ub=np.zeros(payoff.shape[1]),
                 A_eq=hstack((e, csr_matrix((e.shape[0], nv))), format="csr"),
                 b_eq=rhs0, bounds=[(0, None)] * nx + [(None, None)] * nv)
    return result.x[:nx], -result.fun


class FullGame(Game):
    """Build sequences without retaining a separate tree for every deal."""

    def __init__(self, turns=None, rivers=None, hands=None, betting_tree=None, deals=None):
        self.hands = HANDS if hands is None else hands
        self.deals = deals_for(turns, rivers, self.hands) if deals is None else deals
        self.tree = tree() if betting_tree is None else betting_tree
        self.infos = ({}, {})
        self.n = [1, 1]
        entries = defaultdict(float)
        for deal in self.deals:
            i, j, turn, river, share, weight = deal

            def visit(node, sequences):
                if node[0] == "terminal":
                    _, scale, offset = node
                    entries[sequences] += weight * (scale * share + offset)
                    return
                _, player, street, history, actions, children = node
                hand = self.hands[player][(i, j)[player]]
                key = (player, hand, history, turn if street >= 1 else "",
                       river if street >= 2 else "")
                if key not in self.infos[player]:
                    ids = tuple(range(self.n[player], self.n[player] + len(actions)))
                    self.n[player] += len(actions)
                    self.infos[player][key] = (sequences[player], actions, ids)
                parent, old_actions, ids = self.infos[player][key]
                if parent != sequences[player] or old_actions != actions:
                    raise ValueError("imperfect recall")
                for index, child in zip(ids, children):
                    next_sequences = list(sequences)
                    next_sequences[player] = index
                    visit(child, tuple(next_sequences))

            visit(self.tree, (0, 0))
        self.entries = [(a, b, value) for (a, b), value in entries.items()]

    @property
    def roots(self):
        # Game.evaluate consumes this iterator. Rebuild one deal tree at a time
        # so the full deck does not retain thousands of duplicate trees.
        for i, j, turn, river, share, weight in self.deals:
            def build(node):
                if node[0] == "terminal":
                    return float(node[1] * share + node[2])
                _, player, street, history, _, children = node
                key = (player, self.hands[player][(i, j)[player]], history,
                       turn if street >= 1 else "", river if street >= 2 else "")
                return key, tuple(build(child) for child in children)
            yield weight, build(self.tree)


def specification(turns=None, rivers=None, hands=None):
    return {"flop": FLOP, "hands": HANDS if hands is None else hands, "turns": turns or "full_deck",
            "rivers": rivers or "full_deck", "chance": "uniform disjoint pairs, then legal cards",
            "actions": "check, pot, fold, call; no raises",
            "pot_bb": str(POT_BB), "stack_bb": str(STACK_BB), "sunk_bb": str(SUNK_BB),
            "rake": 0, "lock_history": HISTORY, "lock_turn": "2d",
            "fold_by_oop_hand": [0.8, 0.2], "utility": "net bb after equal sunk contributions"}


def solve(turns=None, rivers=None, details=False, hands=None):
    import numpy as np
    import scipy

    game = FullGame(turns, rivers, hands)
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if is_lock(key):
            fold = (0.8, 0.2)[game.hands[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold}[a] for a in actions)
    if not locks:
        raise ValueError("no matching lock")
    locked = game.constrain(flows, 0, locks)

    def equilibrium(flow):
        x, lower = maximin(payoff, flow, flows[1])
        y, negative_upper = maximin(-payoff.T, flows[1], flow)
        gap = -negative_upper - lower
        if abs(gap) > TOL:
            raise ArithmeticError("LP gap exceeds tolerance")
        return x, y, gap

    xa, ya, ga = equilibrium(flows[0])
    xb, yb, gb = equilibrium(locked)
    xc, br = maximize_response(payoff, flows[0], yb)

    def report(x, y, flow, gap):
        policies = (game.policy(0, x), game.policy(1, y))
        if flow is locked:
            # A fixed behavioral row remains fixed even when its parent has
            # zero realization weight.
            policies[0].update(locks)
        root, infos, _ = game.evaluate(policies)
        residual = max(float(np.max(np.abs(flow[0] @ x - flow[1]))),
                       float(np.max(np.abs(flows[1][0] @ y - flows[1][1]))),
                       abs(root - float(x @ (payoff @ y))))
        if residual > TOL:
            raise ArithmeticError("flow or valuation residual exceeds tolerance")
        _, free0 = maximize_response(payoff, flows[0], y)
        _, legal0 = maximize_response(payoff, flow, y)
        _, negative_free1 = maximize_response(-payoff.T, flows[1], x)
        if gap is not None and max(abs(legal0 - root), abs(negative_free1 + root)) > TOL:
            raise ArithmeticError("admissible deviation exceeds tolerance")
        target = sum(row["reach"] for row in infos if is_lock(
            (row["player"], row["hand"], row["history"], row["turn"], row["river"])))
        return {"root_oop_ev_bb": root, "root_ip_ev_bb": -root,
                "lp_gap_bb": gap, "residual": residual,
                "target_path_probability": target,
                "unrestricted_deviation_gain_bb": [max(0., free0 - root),
                                                    max(0., negative_free1 + root)],
                "admissible_oop_deviation_gain_bb": max(0., legal0 - root),
                "street_decisions": _street_summary(infos)}, infos

    a, ai = report(xa, ya, flows[0], ga)
    b, bi = report(xb, yb, locked, gb)
    c, ci = report(xc, yb, flows[0], None)
    if abs(c["root_oop_ev_bb"] - br) > TOL:
        raise ArithmeticError("frozen opponent response mismatch")
    spec = specification(turns, rivers, game.hands)
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    result = {"schema": "plo4-full-modes/v1", "fixture_sha256": digest,
              "specification": spec, "scipy_version": scipy.__version__, "tolerance_bb": TOL,
              "ordered_deals": len(game.deals), "sequences": game.n,
              "infosets": [len(i) for i in game.infos],
              "c_opponent": "B IP policy frozen at every decision",
              "scope": "bounded private ranges and no-raise betting; float64 LP",
              "modes": {"A": a, "B": b, "C": c},
              "range_drift_a_b": _drift(ai, bi), "range_drift_b_c": _drift(bi, ci)}
    if details:
        result["information_sets"] = {"A": ai, "B": bi, "C": ci}
    return result


if __name__ == "__main__":
    import argparse
    from pathlib import Path
    import tempfile
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-deck", action="store_true", help="solve all legal ordered runouts")
    parser.add_argument("--output-dir", type=Path)
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    from .plo4_modes import TURNS, RIVERS
    output = args.output_dir or Path(tempfile.mkdtemp(prefix="plo4-full-modes-"))
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "report.json"
    if artifact.exists():
        parser.error("report.json already exists")
    try:
        result = solve(None if args.full_deck else TURNS, None if args.full_deck else RIVERS,
                       args.details)
        result["status"] = "ok"
    except (ValueError, ArithmeticError, RuntimeError) as error:
        result = {"status": "refused", "reason": str(error)}
    artifact.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(artifact)
    raise SystemExit(0 if result["status"] == "ok" else 2)
