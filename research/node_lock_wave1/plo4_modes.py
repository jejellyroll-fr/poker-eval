"""Sequence-form LP for a restricted public-runout PLO4 three-street game.

AI-assisted original implementation. Requires scipy only when solving.
Uses the independent PLO oracle for showdown, never the product solver.
"""
from collections import defaultdict
from fractions import Fraction as F
from .plo4 import Betting, DECK, FLOP, RANGES, compatible_pairs, shares

# Chance is restricted explicitly, with uniform choice among legal cards at
# each street conditional on both holdings. Cards outside these sets are never
# dealt. The action abstraction allows check, pot bet, fold and call,
# plus one pot raise on the river.
TURNS = ("2d", "2s")
RIVERS = ("3d", "3s")
LOCK_HISTORY = ("check",) * 5 + ("bet_pot",)


def scenarios(turn_cards=TURNS, river_cards=RIVERS):
    for cards in (turn_cards, river_cards):
        if not cards or len(set(cards)) != len(cards) or not set(cards) <= set(DECK) - set(FLOP):
            raise ValueError("invalid restricted chance cards")
    pairs = compatible_pairs()
    total = sum(w for _, _, w in pairs)
    for a, b, weight in pairs:
        turns = [t for t in turn_cards if t not in (*FLOP, *a, *b)]
        if not turns:
            raise ValueError("no legal turn for a compatible pair")
        for t in turns:
            rivers = [r for r in river_cards if r not in (*FLOP, *a, *b, t)]
            if not rivers:
                raise ValueError("no legal river for a compatible pair and turn")
            for r in rivers:
                yield (a, b), (t, r), weight / total / len(turns) / len(rivers)


def is_lock(key):
    player, hand, history, turn, river = key
    return player == 0 and history == LOCK_HISTORY and turn == "2d"


class Game:
    """Build perfect-recall sequences and chance-weighted terminal payoffs."""
    def __init__(self, turns=TURNS, rivers=RIVERS, menu="river_raise"):
        if menu not in ("river_raise", "pot_raises", "half_pot_raises"):
            raise ValueError("unknown action menu")
        self.turns, self.rivers, self.menu = tuple(turns), tuple(rivers), menu
        self.infos = ({}, {})
        self.n = [1, 1]  # sequence 0 is the empty sequence
        self.entries = []
        self.roots = []
        for hands, board, probability in scenarios(self.turns, self.rivers):
            share = shares(*hands, (*FLOP, *board))
            self.roots.append((float(probability),
                               self._build(Betting(), hands, board, share,
                                           (), (0, 0), probability)))

    def _build(self, state, hands, board, share, history, seq, weight):
        if state.terminal:
            value = state.payoff(share)[0]
            self.entries.append((seq[0], seq[1], float(weight * value)))
            return float(value)
        p = state.actor
        key = (p, hands[p], history,
               board[0] if state.street >= 1 else "",
               board[1] if state.street >= 2 else "")
        allowed = {"check", "bet_pot", "fold", "call"}
        if state.street == 2 or self.menu != "river_raise":
            allowed.add("raise_pot")
        if self.menu == "half_pot_raises":
            allowed.add("bet_half")
        actions = tuple(a for a in state.actions() if a in allowed)
        if key not in self.infos[p]:
            ids = tuple(range(self.n[p], self.n[p] + len(actions)))
            self.n[p] += len(actions)
            self.infos[p][key] = (seq[p], actions, ids)
        parent, old_actions, ids = self.infos[p][key]
        if parent != seq[p] or old_actions != actions:
            raise ValueError("imperfect recall")
        children = []
        for action, index in zip(actions, ids):
            next_seq = list(seq)
            next_seq[p] = index
            children.append(self._build(state.apply(action), hands, board, share,
                                        history + (action,), tuple(next_seq), weight))
        return key, tuple(children)

    def matrices(self):
        import numpy as np
        from scipy.sparse import coo_matrix
        rows, cols, values = zip(*self.entries)
        payoff = coo_matrix((values, (rows, cols)), shape=tuple(self.n)).tocsr()
        flow = []
        for p in (0, 1):
            rr, cc, vv = [0], [0], [1.]
            for row, (_, (parent, _, ids)) in enumerate(self.infos[p].items(), 1):
                rr.append(row); cc.append(parent); vv.append(-1.)
                for index in ids:
                    rr.append(row); cc.append(index); vv.append(1.)
            matrix = coo_matrix((vv, (rr, cc)),
                                shape=(len(self.infos[p]) + 1, self.n[p])).tocsr()
            rhs = np.zeros(matrix.shape[0]); rhs[0] = 1.
            flow.append((matrix, rhs))
        return payoff, flow

    def constrain(self, flow, player, fixed):
        import numpy as np
        from scipy.sparse import coo_matrix, vstack
        mat, rhs = flow[player]
        rr, cc, vv = [], [], []
        count = 0
        for key, probs in fixed.items():
            parent, _, ids = self.infos[player][key]
            # Last action follows from the flow equation.
            for index, probability in zip(ids[:-1], probs[:-1]):
                rr.extend([count, count]); cc.extend([index, parent])
                vv.extend([1., -float(probability)]); count += 1
        if not count:
            return mat, rhs
        extra = coo_matrix((vv, (rr, cc)), shape=(count, self.n[player])).tocsr()
        return vstack((mat, extra), format="csr"), np.r_[rhs, np.zeros(count)]

    def policy(self, player, realization):
        result = {}
        for key, (parent, actions, ids) in self.infos[player].items():
            mass = realization[parent]
            probs = ([max(0., float(realization[i] / mass)) for i in ids]
                     if mass > 1e-10 else [1 / len(ids)] * len(ids))
            total = sum(probs)
            result[key] = tuple(x / total for x in probs)
        return result

    def evaluate(self, policies):
        """Forward own-reach probabilities and conditional action values."""
        stats = defaultdict(lambda: {"mass": 0., "action_values": None})
        path = defaultdict(float)
        def visit(node, reach, history):
            if isinstance(node, float):
                return node
            key, children = node
            p = key[0]
            probs = policies[p][key]
            path[history] += reach
            vals = []
            for action, prob, child in zip(self.infos[p][key][1], probs, children):
                vals.append(visit(child, reach * prob, history + (action,)))
            row = stats[key]
            if row["action_values"] is None:
                row["action_values"] = [0.] * len(vals)
            row["mass"] += reach
            for i, v in enumerate(vals):
                row["action_values"][i] += reach * (v if p == 0 else -v)
            return sum(prob * val for prob, val in zip(probs, vals))
        root = sum(weight * visit(node, weight, ()) for weight, node in self.roots)
        infos = []
        for p in (0, 1):
            for key, (parent, actions, ids) in self.infos[p].items():
                row = stats[key]; mass = row["mass"]
                if mass <= 1e-12:
                    continue
                _, hand, history, turn, river = key
                street = 2 if river else 1 if turn else 0
                infos.append({"player": p, "street": street, "hand": hand, "history": history,
                              "turn": turn, "river": river, "reach": mass,
                              "actions": actions, "policy": policies[p][key],
                              "conditional_action_ev": [v / mass for v in row["action_values"]]})
        return root, infos, path


def maximize_response(payoff, flow, opponent):
    from scipy.optimize import linprog
    E, e = flow
    r = linprog(-(payoff @ opponent), A_eq=E, b_eq=e,
                bounds=(0, None), method="highs")
    if not r.success:
        raise RuntimeError(r.message)
    return r.x, -r.fun


def maximin(payoff, flow0, flow1):
    """Solve max_x min_y x' A y using the opponent LP dual."""
    import numpy as np
    from scipy.optimize import linprog
    from scipy.sparse import hstack, vstack, csr_matrix
    E, e = flow0
    Fmat, f = flow1
    nx, nv = payoff.shape[0], Fmat.shape[0]
    inequalities = hstack((-payoff.T, Fmat.T), format="csr")
    equalities = hstack((E, csr_matrix((E.shape[0], nv))), format="csr")
    result = linprog(np.r_[np.zeros(nx), -f], A_ub=inequalities,
                     b_ub=np.zeros(payoff.shape[1]), A_eq=equalities, b_eq=e,
                     bounds=[(0, None)] * nx + [(None, None)] * nv, method="highs")
    if not result.success:
        raise RuntimeError(result.message)
    return result.x[:nx], -result.fun


def solve_modes(game=None):
    import scipy
    game = game if game is not None else Game()
    A, flows = game.matrices()
    lock = {key: tuple({"fold": 0.8, "call": 0.2, "raise_pot": 0.0}[a] for a in actions)
            for key, (_, actions, _) in game.infos[0].items() if is_lock(key)}
    if not lock:
        raise ValueError("empty lock")
    def solve(flow0, flow1):
        x, lower = maximin(A, flow0, flow1)
        y, neg_upper = maximin(-A.T, flow1, flow0)
        gap = -neg_upper - lower
        return x, y, gap
    xa, ya, ga = solve(flows[0], flows[1])
    fa = game.constrain(flows, 0, lock)
    xb, yb, gb = solve(fa, flows[1])
    fixed = game.policy(0, xa)
    fixed.update(lock)
    fc = game.constrain(flows, 0, fixed)
    xc, yc, gc = solve(fc, flows[1])
    out = {}
    for name, x, y, flow0, gap in (("A", xa, ya, flows[0], ga),
                                    ("B", xb, yb, fa, gb),
                                    ("C", xc, yc, fc, gc)):
        p0, p1 = game.policy(0, x), game.policy(1, y)
        # Reconstruct realization plans from behavioral policies to avoid
        # arbitrary solver choices at zero-reach information sets.
        root, infos, paths = game.evaluate((p0, p1))
        _, br0 = maximize_response(A, flows[0], y)
        _, neg_br1 = maximize_response(-A.T, flows[1], x)
        _, admissible0 = maximize_response(A, flow0, y)
        import numpy as np
        E0, e0 = flow0
        E1, e1 = flows[1]
        flow_error = max(float(np.max(np.abs(E0 @ x - e0))),
                         float(np.max(np.abs(E1 @ y - e1))))
        valuation_error = abs(root - float(x @ (A @ y)))
        target_mass = sum(row["reach"] for row in infos
                          if is_lock((row["player"], row["hand"], row["history"],
                                      row["turn"], row["river"])))
        public = {}
        for row in infos:
            k = (row["street"], row["history"], row["turn"], row["river"])
            if k not in public:
                public[k] = {"street": k[0], "history": k[1], "turn": k[2],
                             "river": k[3], "reach": 0.}
            public[k]["reach"] += row["reach"]
        if not (flow_error < 1e-8 and valuation_error < 1e-8 and abs(gap) < 1e-8):
            raise ArithmeticError("LP residual exceeds tolerance")
        if not (abs(admissible0 - root) < 1e-8 and abs(neg_br1 + root) < 1e-8):
            raise ArithmeticError("admissible deviation exceeds tolerance")
        out[name] = {
            "root_oop_ev_bb": root, "root_ip_ev_bb": -root,
            "lp_primal_dual_gap_bb": gap,
            "unrestricted_deviation_gain_bb": [br0 - root, neg_br1 + root],
            "admissible_deviation_gain_bb": [admissible0 - root, neg_br1 + root],
            "target_path_probability": target_mass,
            "flow_residual": flow_error, "valuation_residual_bb": valuation_error,
            "public_reach": list(public.values()),
            "information_sets": infos,
        }
    return {"schema": 1, "solver": "scipy.optimize.linprog highs",
            "scipy_version": scipy.__version__,
            "game": {"turns": game.turns, "rivers": game.rivers, "flop": FLOP,
                     "chance": "uniform legal restricted cards conditional on hands",
                     "actions": {"river_raise": "check, pot bet, fold, call; one pot raise on river",
                                 "pot_raises": "check, pot bet, fold, call; one pot raise per street",
                                 "half_pot_raises": "check, half/pot bet, fold, call; one pot raise per street"}[game.menu],
                     "lock": "OOP folds 80%, calls 20%, raises 0% after five checks and IP pot on turn 2d",
                     "C": "OOP freezes A behavioral policy at every other decision; zero-parent sequences use uniform"},
            "scenario_count": len(game.roots), "sequences": game.n,
            "infosets": [len(i) for i in game.infos], "modes": out}


def compact(result):
    """Compact report, preserving target conditional rows for inspection."""
    import hashlib
    import json
    result = dict(result)
    modes = {}
    for name, mode in result["modes"].items():
        full = json.dumps(mode["information_sets"], sort_keys=True, separators=(",", ":"))
        row = {k: v for k, v in mode.items() if k not in ("information_sets", "public_reach")}
        row["information_sets_sha256"] = hashlib.sha256(full.encode()).hexdigest()
        row["target_information_sets"] = [
            r for r in mode["information_sets"]
            if is_lock((r["player"], r["hand"], r["history"], r["turn"], r["river"]))]
        modes[name] = row
    result["modes"] = modes
    return result


if __name__ == "__main__":
    import argparse
    import json
    parser = argparse.ArgumentParser()
    parser.add_argument("--summary", action="store_true")
    args = parser.parse_args()
    result = solve_modes()
    print(json.dumps(compact(result) if args.summary else result, indent=2))
