"""CFR+ on the bounded full-chance sequence game with exact finite-tree BRs.

The reported gap is measured by legal best responses. Iteration count alone
never certifies convergence. All chance weights are in the payoff matrix.
"""
import argparse
import hashlib
import json
from pathlib import Path
import tempfile

from .plo4_full_modes import FullGame, specification
from .plo4_frozen_response import _drift, _street_summary
from .plo4_modes import is_lock
from .plo4_vector_control import HANDS


class PlayerTree:
    """Vectorized own-sequence traversal, grouped by own decision depth."""

    def __init__(self, game, player, fixed=None):
        import numpy as np
        self.size = game.n[player]
        depth = np.zeros(self.size, dtype=int)
        groups = {}
        fixed = fixed or {}
        for key, (parent, actions, ids) in game.infos[player].items():
            if not actions:
                raise ValueError("empty action set")
            d = depth[parent] + 1
            depth[list(ids)] = d
            groups.setdefault((d, len(actions)), []).append((parent, ids, fixed.get(key)))
        self.groups = []
        for _, rows in sorted(groups.items()):
            parents = np.array([r[0] for r in rows], dtype=int)
            ids = np.array([r[1] for r in rows], dtype=int)
            mask = np.array([r[2] is not None for r in rows])
            probabilities = np.array([r[2] if r[2] is not None else
                                      (1 / len(r[1]),) * len(r[1])
                                      for r in rows], dtype=float)
            if any(len(r[2]) != len(r[1]) for r in rows if r[2] is not None):
                raise ValueError("fixed policy action count mismatch")
            self.groups.append((parents, ids, mask, probabilities))

    def realization(self, policies):
        import numpy as np
        x = np.zeros(self.size)
        x[0] = 1.
        for (parents, ids, _, _), policy in zip(self.groups, policies):
            x[ids] = x[parents, None] * policy
        return x

    def backward(self, gradient, policies=None, regrets=None):
        import numpy as np
        values = gradient.copy()
        selected = [None] * len(self.groups)
        for k in reversed(range(len(self.groups))):
            parents, ids, fixed, fixed_probs = self.groups[k]
            q = values[ids]
            if policies is None:
                policy = np.zeros_like(q)
                policy[np.arange(len(q)), np.argmax(q, axis=1)] = 1.
                policy[fixed] = fixed_probs[fixed]
                selected[k] = policy
            else:
                policy = policies[k]
            v = (policy * q).sum(axis=1)
            if regrets is not None:
                regrets[k] = np.maximum(0., regrets[k] + q - v[:, None])
                regrets[k][fixed] = 0.
            np.add.at(values, parents, v)
        return float(values[0]), selected

    def best_response(self, gradient):
        value, policy = self.backward(gradient)
        return self.realization(policy), value

    def initial_policy(self):
        import numpy as np
        return [probs.copy() for _, _, _, probs in self.groups]

    def regret_policy(self, regrets):
        import numpy as np
        policies = []
        for (_, _, fixed, probs), regret in zip(self.groups, regrets):
            mass = regret.sum(axis=1, keepdims=True)
            policy = np.divide(regret, mass, out=np.full_like(regret, 1 / regret.shape[1]),
                               where=mass > 0)
            policy[fixed] = probs[fixed]
            policies.append(policy)
        return policies


def train(payoff, trees, tolerance=.01, iterations=5000, check_every=100):
    import numpy as np
    if tolerance <= 0 or iterations < 1 or check_every < 1:
        raise ValueError("positive tolerance and iteration limits required")
    policies = [tree.initial_policy() for tree in trees]
    regrets = [[np.zeros_like(p) for p in policy] for policy in policies]
    averages = [np.zeros(tree.size) for tree in trees]
    for iteration in range(1, iterations + 1):
        x, y = [tree.realization(policy) for tree, policy in zip(trees, policies)]
        for avg, plan in zip(averages, (x, y)):
            avg += iteration * plan
        for p, gradient in enumerate((payoff @ y, -payoff.T @ x)):
            trees[p].backward(gradient, policies[p], regrets[p])
            policies[p] = trees[p].regret_policy(regrets[p])
        if iteration % check_every == 0 or iteration == iterations:
            divisor = iteration * (iteration + 1) / 2
            x, y = [avg / divisor for avg in averages]
            _, upper = trees[0].best_response(payoff @ y)
            _, negative_lower = trees[1].best_response(-payoff.T @ x)
            gap = upper + negative_lower
            if gap <= tolerance:
                return x, y, iteration, max(0., gap)
    return x, y, iteration, max(0., gap)


def solve(turns=None, rivers=None, tolerance=.01, iterations=5000, swap_seats=False,
          raises="none", lock_turn="2d", include_half=False):
    hands = (HANDS[1], HANDS[0]) if swap_seats else HANDS
    if raises not in ("none", "river", "all"):
        raise ValueError("unknown raise abstraction")
    if lock_turn not in ("2d", "any"):
        raise ValueError("unknown lock turn")
    if include_half and raises == "none":
        raise ValueError("half-pot experiment requires a raise abstraction")

    def matches_lock(key):
        return is_lock(key) if lock_turn == "2d" else (
            key[0] == 0 and key[2] == ("check",) * 5 + ("bet_pot",) and bool(key[3]))
    if raises == "none":
        game = FullGame(turns, rivers, hands)
    else:
        from .plo4_river_raise import betting_tree
        game = FullGame(turns, rivers, hands, betting_tree(
            all_street_raises=raises == "all", include_half=include_half))
    payoff, flows = game.matrices()
    locks = {}
    for key, (_, actions, _) in game.infos[0].items():
        if matches_lock(key):
            fold = (.8, .2)[game.hands[0].index(key[1])]
            locks[key] = tuple({"fold": fold, "call": 1 - fold, "raise_pot": 0.}[a]
                               for a in actions)
    if not locks:
        raise ValueError("no matching lock")
    free = [PlayerTree(game, p) for p in (0, 1)]
    constrained = [PlayerTree(game, 0, locks), free[1]]
    xa, ya, na, ga = train(payoff, free, tolerance, iterations)
    xb, yb, nb, gb = train(payoff, constrained, tolerance, iterations)
    xc, br = free[0].best_response(payoff @ yb)

    def report(x, y, trees, gap):
        import numpy as np
        root = float(x @ (payoff @ y))
        for p, plan in enumerate((x, y)):
            if np.max(np.abs(flows[p][0] @ plan - flows[p][1])) > 1e-8:
                raise ArithmeticError("flow residual exceeds tolerance")
        _, free0 = free[0].best_response(payoff @ y)
        _, legal0 = trees[0].best_response(payoff @ y)
        _, negative_free1 = free[1].best_response(-payoff.T @ x)
        policies = (game.policy(0, x), game.policy(1, y))
        if trees is constrained:
            policies[0].update(locks)
        replay, infos, _ = game.evaluate(policies)
        if abs(replay - root) > 1e-8:
            raise ArithmeticError("policy replay mismatch")
        if trees is constrained:
            for key, probs in locks.items():
                parent, _, ids = game.infos[0][key]
                if max(abs(x[i] - x[parent] * p) for i, p in zip(ids, probs)) > 1e-8:
                    raise ArithmeticError("lock residual exceeds tolerance")
        return {"root_oop_ev_bb": root, "admissible_oop_gain_bb": max(0., legal0 - root),
                "unrestricted_gain_bb": [max(0., free0 - root), max(0., negative_free1 + root)],
                "gap_bb": gap, "street_decisions": _street_summary(infos),
                "target_path_probability": sum(r["reach"] for r in infos if matches_lock(
                    (r["player"], r["hand"], r["history"], r["turn"], r["river"])))}, infos

    a, ai = report(xa, ya, free, ga)
    b, bi = report(xb, yb, constrained, gb)
    c, ci = report(xc, yb, free, None)
    if abs(c["root_oop_ev_bb"] - br) > 1e-8:
        raise ArithmeticError("frozen response replay mismatch")
    spec = specification(turns, rivers, game.hands)
    if lock_turn != "2d":
        spec["lock_turn"] = lock_turn
    if raises != "none":
        spec["actions"] = ("check, pot, fold, call; one legal pot raise on river"
                           if raises == "river" else
                           "check, pot, fold, call; one legal pot raise per street")
        spec["stack_bb"] = "100"
        spec["raise_probability_when_locked"] = 0
    if include_half:
        spec["actions"] = spec["actions"].replace("check, pot", "check, half-pot, pot")
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "plo4-full-cfr/v1", "fixture_sha256": digest, "specification": spec,
            "ordered_deals": len(game.deals),
            "sequences": game.n, "iterations": {"A": na, "B": nb},
            "gap_tolerance_bb": tolerance, "converged": ga <= tolerance and gb <= tolerance,
            "root_change_b_minus_a_bb": b["root_oop_ev_bb"] - a["root_oop_ev_bb"],
            "c_opponent": "B IP policy frozen at every decision",
            "scope": (f"two hands per seat; raises={raises}; "
                      + ("half_pot=True; " if include_half else "") + "float64 finite tree"),
            "modes": {"A": a, "B": b, "C": c},
            "range_drift_a_b": _drift(ai, bi), "range_drift_b_c": _drift(bi, ci)}


if __name__ == "__main__":
    from .plo4_modes import TURNS, RIVERS
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--full-deck", action="store_true")
    parser.add_argument("--swap-seats", action="store_true",
                        help="swap the two private ranges to test a different position")
    parser.add_argument("--raises", choices=("none", "river", "all"), default="none")
    parser.add_argument("--half-pot", action="store_true",
                        help="include half-pot opening bets alongside pot bets")
    parser.add_argument("--lock-turn", choices=("2d", "any"), default="2d")
    parser.add_argument("--iterations", type=int, default=5000)
    parser.add_argument("--tolerance", type=float, default=.01)
    parser.add_argument("--output-dir", type=Path)
    args = parser.parse_args()
    output = args.output_dir or Path(tempfile.mkdtemp(prefix="plo4-full-cfr-"))
    output.mkdir(parents=True, exist_ok=True)
    artifact = output / "report.json"
    if artifact.exists():
        parser.error("report.json already exists")
    try:
        result = solve(None if args.full_deck else TURNS, None if args.full_deck else RIVERS,
                       args.tolerance, args.iterations, args.swap_seats, args.raises,
                       args.lock_turn, args.half_pot)
        result["status"] = "ok" if result["converged"] else "unconverged"
    except (ValueError, ArithmeticError, RuntimeError) as error:
        result = {"status": "refused", "reason": str(error)}
    artifact.write_text(json.dumps(result, indent=2) + "\n")
    print(artifact)
    raise SystemExit(0 if result["status"] == "ok" else 2)
