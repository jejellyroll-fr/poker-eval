"""Safe river subgame replacement inside a bounded turn-root PLO4 game."""
from itertools import product
import hashlib
import json
import math

from research.node_lock_wave1.plo4 import FLOP, RANGES
from research.node_lock_wave1.plo4_modes import scenarios, maximize_response

MAX_PLANS_PER_HAND = 4096
MAX_MATRIX_BYTES = 64 * 1024 * 1024


def validate_policy(game, policies):
    if len(policies) != 2:
        raise ValueError("two policies required")
    for p in (0, 1):
        if set(policies[p]) != set(game.infos[p]):
            raise ValueError("incomplete or unexpected policy")
        for key, (_, actions, _) in game.infos[p].items():
            probs = policies[p][key]
            if (len(probs) != len(actions) or any(not math.isfinite(x) or x < 0 or x > 1 for x in probs)
                    or abs(sum(probs) - 1.) > 1e-9):
                raise ValueError("invalid policy distribution")


def digest(value):
    raw = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    return hashlib.sha256(raw).hexdigest()


def game_identity(game):
    return digest({"flop": FLOP, "ranges": RANGES, "turns": game.turns, "rivers": game.rivers,
                   "menu": game.menu, "sequences": game.n, "payoffs": game.entries,
                   "infos": [list(game.infos[p].items()) for p in (0, 1)]})


def checkpoint(game, policies, parent=None):
    """Return a detached, hash-bound policy for a subsequent nested resolve."""
    validate_policy(game, policies)
    if parent is not None and (not isinstance(parent, str) or len(parent) != 64 or
                               any(c not in "0123456789abcdef" for c in parent)):
        raise ValueError("invalid parent digest")
    body = {"schema": "plo4-nested-policy/v1", "game": game_identity(game), "parent": parent,
            "policies": [[[key, policies[p][key]] for key in game.infos[p]] for p in (0, 1)]}
    body = json.loads(json.dumps(body, allow_nan=False))
    return {"body": body, "sha256": digest(body)}


def restore(game, document):
    body = document["body"]
    if (digest(body) != document["sha256"] or body.get("schema") != "plo4-nested-policy/v1" or
            body.get("game") != game_identity(game) or len(body["policies"]) != 2):
        raise ValueError("checkpoint identity mismatch")
    policies = []
    for p in (0, 1):
        rows = body["policies"][p]
        if len(rows) != len(game.infos[p]):
            raise ValueError("checkpoint policy shape mismatch")
        policy = {}
        for key, (saved_key, probs) in zip(game.infos[p], rows):
            if json.loads(json.dumps(key)) != saved_key:
                raise ValueError("checkpoint infoset mismatch")
            policy[key] = tuple(probs)
        policies.append(policy)
    validate_policy(game, policies)
    return tuple(policies)


def resolve(game, policies, history, turn, river, slack=0.):
    """Replace P0's river subtree under per-P1-hand best-response caps.

    All policies outside the public boundary stay frozen. P1's continuation
    plans are enumerated, including actions with zero blueprint probability.
    """
    import numpy as np
    from scipy.optimize import linprog

    history = tuple(history)
    if not history or turn not in game.turns or river not in game.rivers or not math.isfinite(slack) or slack < 0:
        raise ValueError("invalid boundary")
    if not any(k[2:] == (history, turn, river) for k in game.infos[0]):
        raise ValueError("boundary is not a P0 river decision")
    validate_policy(game, policies)
    keys = [k for k in game.infos[0] if k[3:] == (turn, river) and k[2][:len(history)] == history]
    slots, sequence, size = {}, {}, 0
    for key in keys:
        parent, actions, ids = game.infos[0][key]
        slots[key] = (parent, tuple(range(size, size + len(actions))))
        for seq, slot in zip(ids, slots[key][1]):
            sequence[seq] = slot
        size += len(actions)
    if len(keys) * size * 8 > MAX_MATRIX_BYTES:
        raise ValueError("boundary flow exceeds matrix budget")
    eq = np.zeros((len(keys), size))
    rhs = np.ones(len(keys))
    base = np.zeros(size)
    for i, key in enumerate(keys):
        parent, columns = slots[key]
        eq[i, list(columns)] = 1.
        parent_slot = sequence.get(parent)
        if parent_slot is not None:
            eq[i, parent_slot] = -1.
            rhs[i] = 0.
        mass = base[parent_slot] if parent_slot is not None else 1.
        base[list(columns)] = mass * np.asarray(policies[0][key])
    objective = np.zeros(size)
    by_hand, seen = {}, set()

    for (hands, board, weight), (root_weight, root) in zip(
            scenarios(game.turns, game.rivers), game.roots, strict=True):
        if abs(float(weight) - root_weight) > 1e-12:
            raise ValueError("chance identity mismatch")
        if board != (turn, river):
            continue
        node, reach0, reach1 = root, float(weight), 1.
        for action in history:
            if isinstance(node, float):
                raise ValueError("terminal before boundary")
            key, children = node
            _, choices, _ = game.infos[key[0]][key]
            if action not in choices:
                raise ValueError("illegal boundary history")
            a = choices.index(action)
            if key[0] == 0:
                reach0 *= policies[0][key][a]
            else:
                reach1 *= policies[1][key][a]
            node = children[a]
        if isinstance(node, float) or node[0] not in slots:
            raise ValueError("boundary identity mismatch")
        row = by_hand.setdefault(hands[1], {"mass": 0., "terms": [], "responses": {}})
        row["mass"] += reach0

        def walk(current, last_slot, path, probability):
            if isinstance(current, float):
                if last_slot is None:
                    raise ValueError("missing P0 sequence")
                objective[last_slot] += reach0 * reach1 * probability * current
                row["terms"].append((last_slot, path, -reach0 * current))
                return
            key, children = current
            p = key[0]
            if p == 0:
                if key not in slots:
                    raise ValueError("P0 decision outside river subtree")
                seen.add(key)
                for slot, child in zip(slots[key][1], children):
                    walk(child, slot, path, probability)
            else:
                row["responses"][key] = len(children)
                for a, child in enumerate(children):
                    walk(child, last_slot, path + ((key, a),), probability * policies[1][key][a])

        walk(node, None, (), 1.)
    if seen != set(keys):
        raise ValueError("incomplete boundary coverage")

    bounds, caps = [], []
    for row in by_hand.values():
        responses = list(row["responses"])
        plans = math.prod(row["responses"].values())
        if plans > MAX_PLANS_PER_HAND:
            raise ValueError("too many opponent continuation plans")
        if (len(bounds) + plans + len(keys)) * size * 8 > MAX_MATRIX_BYTES:
            raise ValueError("boundary constraints exceed matrix budget")
        coefficients = []
        for choices in product(*(range(row["responses"][r]) for r in responses)):
            plan = dict(zip(responses, choices))
            coeff = np.zeros(size)
            for slot, path, value in row["terms"]:
                if all(plan[k] == a for k, a in path):
                    coeff[slot] += value
            coefficients.append(coeff)
        cap = max(float(c @ base) for c in coefficients) + slack * row["mass"]
        bounds.extend(coefficients)
        caps.extend([cap] * len(coefficients))
    result = linprog(-objective, A_ub=np.asarray(bounds), b_ub=np.asarray(caps),
                     A_eq=eq, b_eq=rhs, bounds=(0, 1), method="highs")
    if not result.success:
        raise ArithmeticError(result.message)
    violation = float(max(np.asarray(bounds) @ result.x - caps, default=0.))
    if violation > 1e-8 or np.max(np.abs(eq @ result.x - rhs)) > 1e-8:
        raise ArithmeticError("boundary cap or flow violated")
    updated = (dict(policies[0]), dict(policies[1]))
    for key in keys:
        parent, columns = slots[key]
        parent_slot = sequence.get(parent)
        mass = result.x[parent_slot] if parent_slot is not None else 1.
        if mass > 1e-10:
            probs = np.maximum(0., result.x[list(columns)] / mass)
            updated[0][key] = tuple(probs / probs.sum())
    return {"policies": updated, "boundary_hands": len(by_hand),
            "max_cap_violation": violation, "objective_before": float(objective @ base),
            "objective_after": float(objective @ result.x)}


def whole_game_metrics(game, policies):
    import numpy as np
    def realization(player):
        x = np.zeros(game.n[player])
        x[0] = 1.
        for key, (parent, _, ids) in game.infos[player].items():
            for index, probability in zip(ids, policies[player][key]):
                x[index] = x[parent] * probability
        return x
    payoff, flows = game.matrices()
    x, y = (realization(p) for p in (0, 1))
    _, br0 = maximize_response(payoff, flows[0], y)
    _, neg_br1 = maximize_response(-payoff.T, flows[1], x)
    return {"value": float(x @ (payoff @ y)), "br0": float(br0),
            "br1": float(neg_br1), "nashconv": float(br0 + neg_br1)}
