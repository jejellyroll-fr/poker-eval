"""Bounded turn/river PLO4 abstraction experiment with original-game responses."""

import argparse
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache
from itertools import combinations, product
import hashlib
import json
import time

from research.node_lock_wave1.plo4 import rank5

# The card fixture follows the independently enumerated #789 blocked control.
HANDS = ((("Kc", "Kh", "9c", "9h"), ("Kd", "Ad", "Qd", "Jc")),
         (("Ah", "Qc", "Jd", "Tc"), ("3c", "4h", "7s", "8h")))
FLOP = ("Ks", "9d", "6d")
TURNS = ("Kc", "Kd", "Ah", "3c")
RIVERS = ("Kh", "Ad", "Qc", "4h")
WEIGHTS = ((2, 1), (1, 3))
MODES = ("identity", "card", "action", "combined")
TARGETS = (.5, .1, .02)


@lru_cache(None)
def share(i, j, turn, river):
    board = (*FLOP, turn, river)

    def rank(hand):
        return max(rank5(tuple(sorted((*h, *b)))) for h in combinations(hand, 2)
                   for b in combinations(board, 3))

    a, b = rank(HANDS[0][i]), rank(HANDS[1][j])
    return 1. if a > b else 0. if a < b else .5


def deals():
    rows = []
    for i, j in product(range(2), repeat=2):
        private = (*HANDS[0][i], *HANDS[1][j])
        if len(set(private)) != 8:
            continue
        turns = [t for t in TURNS if t not in private]
        for turn in turns:
            rivers = [r for r in RIVERS if r not in private and r != turn]
            for river in rivers:
                weight = WEIGHTS[0][i] * WEIGHTS[1][j] / len(turns) / len(rivers)
                rows.append((i, j, turn, river, share(i, j, turn, river), weight))
    mass = sum(row[-1] for row in rows)
    return [(*row[:-1], row[-1] / mass) for row in rows]


@dataclass(frozen=True)
class Node:
    street: int = 0
    segment: str = ""
    history: str = ""
    pot: float = 10.
    paid: tuple = (0., 0.)


def actor(node):
    return 0 if node.segment in ("", "xb") else 1


def actions(node):
    return ("f", "c") if node.segment in ("b", "xb") else ("x", "b")


def step(node, action):
    if action not in actions(node):
        raise ValueError("illegal action")
    player = actor(node)
    paid = list(node.paid)
    pot = node.pot
    if action == "f":
        return ("fold", 1 - player, pot, tuple(paid))
    if action in ("b", "c"):
        amount = pot if action == "b" else paid[1 - player] - paid[player]
        paid[player] += amount
        pot += amount
    segment = node.segment + action
    history = node.history + action
    if segment in ("xx", "bc", "xbc"):
        if node.street == 1:
            return ("showdown", -1, pot, tuple(paid))
        return Node(1, "", history + "/", pot, tuple(paid))
    return Node(node.street, segment, history, pot, tuple(paid))


def key(node, row, player, mode):
    public = (row[2], row[3] if node.street else "")
    hand = 0 if mode in ("card", "combined") else row[player]
    return player, public, node.history, hand


def probability(policy, node, row, mode):
    if mode in ("action", "combined") and node.street == 0 and not node.segment and not node.history:
        return 0.
    k = key(node, row, actor(node), mode)
    return policy[k]


def uniform_policy(rows, mode="identity"):
    """Build a complete explicit uniform profile for controls and tests."""
    policy = {}

    def visit(node, row):
        if not isinstance(node, Node):
            return
        k = key(node, row, actor(node), mode)
        forced = (mode in ("action", "combined") and node.street == 0
                  and not node.segment and not node.history)
        policy[k] = 0. if forced else .5
        for action in actions(node):
            visit(step(node, action), row)

    for row in rows:
        visit(Node(), row)
    return policy


def terminal_value(end, row):
    kind, winner, pot, paid = end
    share0 = row[4] if kind == "showdown" else float(winner == 0)
    return share0 * pot - 5. - paid[0]


def evaluate(rows, policy, mode="identity", responder=None, *, abstract_response=False):
    """Evaluate a lifted policy or a legal original-game best response.

    A response groups deals by the actor's public observations and private
    hand before choosing. Future cards and opponent hands stay hidden.
    Abstract responses additionally respect the selected bucket and action map.
    """
    def visit(node, ids, weights):
        if not isinstance(node, Node):
            return [terminal_value(node, rows[i]) for i in ids]
        groups = defaultdict(list)
        for pos, i in enumerate(ids):
            row = rows[i]
            groups[(row[2], row[3] if node.street else "")].append(pos)
        if len(groups) > 1:
            result = [0.] * len(ids)
            for positions in groups.values():
                values = visit(node, [ids[k] for k in positions], [weights[k] for k in positions])
                for k, value in zip(positions, values):
                    result[k] = value
            return result
        player = actor(node)
        children = [step(node, action) for action in actions(node)]
        if player == responder:
            if (abstract_response and mode in ("action", "combined") and node.street == 0
                    and not node.segment and not node.history):
                return visit(children[0], ids, weights)
            values = [visit(child, ids, weights) for child in children]
            scores = defaultdict(lambda: [0., 0.])
            for k, i in enumerate(ids):
                for a in range(2):
                    info = key(node, rows[i], player, mode if abstract_response else "identity")
                    scores[info][a] += weights[k] * values[a][k] * (1 if player == 0 else -1)
            choice = {hand: int(v[1] > v[0]) for hand, v in scores.items()}
            return [values[choice[key(node, rows[i], player, mode if abstract_response else "identity")]][k]
                    for k, i in enumerate(ids)]
        probs = [probability(policy, node, rows[i], mode) for i in ids]
        left = visit(children[0], ids, [w * (1 - p) for w, p in zip(weights, probs)])
        right = visit(children[1], ids, [w * p for w, p in zip(weights, probs)])
        return [(1 - p) * a + p * b for p, a, b in zip(probs, left, right)]

    weights = [row[-1] for row in rows]
    values = visit(Node(), list(range(len(rows))), weights)
    return sum(w * v for w, v in zip(weights, values))


def train(rows, mode, checkpoints=(10, 100, 500), *, timing=False, policy_observer=None):
    if mode not in MODES or not checkpoints or any(
            n < 1 or (i and n <= checkpoints[i-1]) for i, n in enumerate(checkpoints)):
        raise ValueError("invalid mode or checkpoints")
    regrets = defaultdict(lambda: [0., 0.])
    averages = defaultdict(lambda: [0., 0.])
    records = []
    started = time.perf_counter()
    verification_seconds = 0.
    for iteration in range(1, checkpoints[-1] + 1):
        delta = defaultdict(lambda: [0., 0.])

        def walk(node, row, reach):
            if not isinstance(node, Node):
                return terminal_value(node, row)
            player = actor(node)
            k = key(node, row, player, mode)
            forced = (mode in ("action", "combined") and node.street == 0 and
                      not node.segment and not node.history)
            positive = [max(0., v) for v in regrets[k]]
            p = 0. if forced else positive[1] / sum(positive) if sum(positive) else .5
            values = []
            for a, action in enumerate(actions(node)):
                nxt = list(reach)
                nxt[player] *= p if a else 1 - p
                values.append(walk(step(node, action), row, nxt))
            value = (1 - p) * values[0] + p * values[1]
            if not forced:
                sign = 1 if player == 0 else -1
                for a in range(2):
                    delta[k][a] += row[-1] * reach[1 - player] * sign * (values[a] - value)
            weight = row[-1] * reach[player]
            averages[k][0] += weight * (1 - p)
            averages[k][1] += weight * p
            return value

        for row in rows:
            walk(Node(), row, (1., 1.))
        for k, values in delta.items():
            for a in range(2):
                regrets[k][a] += values[a]
        if iteration in checkpoints:
            elapsed = time.perf_counter() - started
            verify_start = time.perf_counter()
            policy = {k: v[1] / sum(v) if sum(v) else .5 for k, v in averages.items()}
            if policy_observer is not None:
                policy_observer(iteration, dict(policy))
            value = evaluate(rows, policy, mode)
            br0 = evaluate(rows, policy, mode, responder=0)
            br1 = evaluate(rows, policy, mode, responder=1)
            abstract_br0 = evaluate(rows, policy, mode, responder=0, abstract_response=True)
            abstract_br1 = evaluate(rows, policy, mode, responder=1, abstract_response=True)
            if br0 < value - 1e-8 or br1 > value + 1e-8:
                raise ArithmeticError("best response is worse than the lifted policy")
            gains = [max(0., br0 - value), max(0., value - br1)]
            records.append({"iteration": iteration, "value_bb": value,
                            "original_deviation_gains_bb": gains,
                            "original_nashconv_bb": sum(gains), "elapsed_seconds": elapsed,
                            "abstract_nashconv_bb": max(0., abstract_br0 - abstract_br1),
                            "zero_reach_rows_uniform": sum(not sum(v) for v in averages.values()),
                            "missing_policy_rows": 0, "policy_rows": len(policy)})
            if timing:
                previous_verification = verification_seconds
                verification_seconds += time.perf_counter() - verify_start
                records[-1]["solve_seconds"] = elapsed - previous_verification
                records[-1]["verification_seconds"] = verification_seconds
    return records


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=(10, 100, 500))
    args = parser.parse_args()
    rows = deals()
    spec = {"hands": HANDS, "flop": FLOP, "turns": TURNS, "rivers": RIVERS,
            "weights": WEIGHTS, "pot_bb": 10, "initial_contribution_bb": 5,
            "stack_bb": 100, "first_to_act": 0, "rake": 0, "bet": "pot", "raises": False}
    runs = {mode: train(rows, mode, args.checkpoints) for mode in MODES}
    hits = {mode: {str(t): next((r["iteration"] for r in records
                                if r["original_nashconv_bb"] <= t), None) for t in TARGETS}
            for mode, records in runs.items()}
    print(json.dumps({"schema": "plo-turn-original-quality/v1", "fixture": spec,
                      "fixture_sha256": hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest(),
                      "legal_deals": len(rows), "runs": runs, "first_observed_targets": hits,
                      "scope": "restricted turn/river cards and single pot bet per street",
                      "timing": "elapsed includes earlier checkpoint evaluations"}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
