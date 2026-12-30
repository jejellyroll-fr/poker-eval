"""Bounded original-game policy lift experiment for PLO4/5/6 high."""
import argparse
from itertools import combinations, product
import hashlib
import json
import math
from pathlib import Path
import random

from research.node_lock_wave1.plo4 import DECK, FLOP, RANGES, rank5

BOARD = (*FLOP, "2d", "3s")
NODES = (("open0", "facing0"), ("after1", "facing1"))


def fixture(size):
    if size not in (4, 5, 6):
        raise ValueError("only PLO4/5/6 supported")
    selected = [[(hand, weight) for hand, weight in seat
                 if not set(hand).intersection(BOARD)][:3] for seat in RANGES]
    base = [[hand for hand, _ in seat] for seat in selected]
    available = [c for c in DECK if c not in BOARD and
                 all(c not in hand for seat in base for hand in seat)]
    # Fixed-seed shuffle for a reproducible research fixture, never security.
    random.Random(346).shuffle(available)  # nosec B311 # nosemgrep
    hands = []
    for seat in base:
        hands.append([tuple(hand) + tuple(available.pop() for _ in range(size - 4))
                      for hand in seat])
    weights = [[w for _, w in seat] for seat in selected]
    return hands, weights


def omaha_rank(hand):
    return max(rank5(tuple(sorted(h + b))) for h in combinations(hand, 2)
               for b in combinations(BOARD, 3))


def deals(hands, weights):
    if (len(hands) != 2 or len(weights) != 2 or
            any(len(hands[p]) != len(weights[p]) for p in (0, 1))):
        raise ValueError("two matching weighted ranges required")
    for seat, seat_weights in zip(hands, weights):
        for hand, weight in zip(seat, seat_weights):
            if (len(hand) not in (4, 5, 6) or len(set(hand)) != len(hand)
                    or any(c not in DECK or c in BOARD for c in hand)
                    or not math.isfinite(weight) or weight <= 0):
                raise ValueError("invalid private hand or weight")
    ranks = [[omaha_rank(h) for h in seat] for seat in hands]
    result = []
    for i, j in product(range(len(hands[0])), range(len(hands[1]))):
        if len(set((*BOARD, *hands[0][i], *hands[1][j]))) != 5 + len(hands[0][i]) + len(hands[1][j]):
            continue
        share = 1. if ranks[0][i] > ranks[1][j] else 0. if ranks[0][i] < ranks[1][j] else .5
        result.append((i, j, share, weights[0][i] * weights[1][j]))
    mass = sum(d[3] for d in result)
    if not mass:
        raise ValueError("no compatible deals")
    return [(i, j, share, w / mass) for i, j, share, w in result], ranks


def plans(buckets, restrict=False):
    keys = [(node, bucket) for node in NODES[0] + NODES[1]
            for bucket in range(max(max(b) for b in buckets) + 1)]
    keys = [k for k in keys if k[1] in buckets[0 if k[0] in NODES[0] else 1]
            and not (restrict and k[0] == "open0")]
    by_player = [list(k for k in keys if k[0] in NODES[p]) for p in (0, 1)]
    return [[dict(zip(ks, bits)) for bits in product((0., 1.), repeat=len(ks))]
            for ks in by_player]


def probability(policy, buckets, player, node, hand, restrict=False):
    if restrict and node == "open0":
        return 0.
    return policy[player][(node, buckets[player][hand])]


def matrix_value(deal_list, buckets, p0, p1, restrict):
    value = 0.
    for i, j, share, w in deal_list:
        def q(p, n, h):
            return probability((p0, p1), buckets, p, n, h, restrict)
        opening = q(0, "open0", i)
        after = q(1, "after1", j)
        facing0 = q(0, "facing0", i)
        facing1 = q(1, "facing1", j)
        showdown = 30 * share - 15
        checked = (1 - after) * (10 * share - 5) + after * ((1 - facing0) * -5 + facing0 * showdown)
        bet = (1 - facing1) * 5 + facing1 * showdown
        value += w * ((1 - opening) * checked + opening * bet)
    return value


def equilibrium(matrix):
    import numpy as np
    from scipy.optimize import linprog
    m = np.asarray(matrix)
    def maximin(a):
        n = len(a)
        result = linprog(np.r_[np.zeros(n), -1.], A_ub=np.c_[-a.T, np.ones(a.shape[1])],
                         b_ub=np.zeros(a.shape[1]), A_eq=[[*np.ones(n), 0.]],
                         b_eq=[1.], bounds=[(0, None)] * n + [(None, None)], method="highs")
        if not result.success:
            raise RuntimeError(result.message)
        return result.x[:-1], result.x[-1]
    x, lower = maximin(m)
    y, negative_upper = maximin(-m.T)
    if abs(lower + negative_upper) > 1e-8:
        raise ArithmeticError("LP gap")
    return x, y, lower


def behavior(mixed, pure, player, buckets, restrict):
    result = {}
    zero_reach = []
    keys = set(k for plan in pure for k in plan)
    for node, bucket in keys:
        denominator = numerator = 0.
        for weight, plan in zip(mixed, pure):
            # P0 can face a bet only after its own opening check.
            if node == "facing0" and not restrict and plan[("open0", bucket)]:
                continue
            denominator += weight
            numerator += weight * plan[(node, bucket)]
        result[(node, bucket)] = numerator / denominator if denominator > 1e-12 else .5
        if denominator <= 1e-12:
            zero_reach.append((node, bucket))
    if restrict and player == 0:
        result.update({("open0", b): 0. for b in buckets[0]})
    return result, sorted(zero_reach)


def replay(deal_list, buckets, policy):
    """Direct tree replay using behavioral rows, independent of matrix construction."""
    total = 0.
    for i, j, share, weight in deal_list:
        def visit(node):
            if node == "checkdown":
                return 10 * share - 5
            if node == "fold0":
                return -5.
            if node == "fold1":
                return 5.
            if node == "showdown":
                return 30 * share - 15
            player, children = {
                "open0": (0, ("after1", "facing1")),
                "after1": (1, ("checkdown", "facing0")),
                "facing0": (0, ("fold0", "showdown")),
                "facing1": (1, ("fold1", "showdown")),
            }[node]
            p = policy[player][(node, buckets[player][(i, j)[player]])]
            return (1 - p) * visit(children[0]) + p * visit(children[1])
        total += weight * visit("open0")
    return total


def solve(size, abstraction):
    if abstraction not in ("identity", "card", "action", "combined"):
        raise ValueError("unknown abstraction")
    hands, weights = fixture(size)
    ds, ranks = deals(hands, weights)
    original = [list(range(len(seat))) for seat in hands]
    buckets = [list(b) for b in original]
    if abstraction in ("card", "combined"):
        for p in (0, 1):
            strongest = max(range(len(ranks[p])), key=lambda i: ranks[p][i])
            buckets[p] = [int(i == strongest) for i in original[p]]
    restrict = abstraction in ("action", "combined")
    pure = plans(buckets, restrict)
    m = [[matrix_value(ds, buckets, a, b, restrict) for b in pure[1]] for a in pure[0]]
    x, y, value = equilibrium(m)
    converted = [behavior(v, pure[p], p, buckets, restrict) for p, v in enumerate((x, y))]
    abstract = [item[0] for item in converted]
    lifted = [{(node, hand): abstract[p][(node, buckets[p][hand])]
               for node in NODES[p] for hand in original[p]} for p in (0, 1)]
    root = replay(ds, original, lifted)
    if abs(root - value) > 1e-8:
        raise ArithmeticError("lifted policy does not reproduce abstract value")
    import numpy as np
    matrix = np.asarray(m)
    abstract_gap = float(np.max(matrix @ y) - np.min(x @ matrix))
    if abstract_gap > 1e-8:
        raise ArithmeticError("abstract deviation gap")
    unrestricted = plans(original)
    br = []
    for p in (0, 1):
        values = []
        for plan in unrestricted[p]:
            profile = list(lifted)
            profile[p] = plan
            values.append(replay(ds, original, profile))
        br.append(max(values) if p == 0 else min(values))
    spec = {"hole_cards": size, "board": BOARD, "hands": hands, "weights": weights,
            "buckets": buckets, "abstraction": abstraction, "pot_bb": 10,
            "bet_bb": 10, "sunk_bb": 5, "rake": 0}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest()
    rows = [[{"node": node, "hand_index": hand, "second_action_probability": prob}
             for (node, hand), prob in sorted(lifted[p].items())] for p in (0, 1)]
    return {"specification": spec, "fixture_sha256": digest, "legal_pairs": len(ds),
            "abstract_pure_plan_counts": list(map(len, pure)),
            "abstract_nashconv_bb": max(0., abstract_gap),
            "lifted_rows": rows, "missing_original_rows": 0,
            "zero_reach_abstract_rows_uniform": [item[1] for item in converted],
            "abstract_value_bb": value, "original_value_bb": root,
            "original_deviation_gains_bb": [max(0., br[0] - root), max(0., root - br[1])],
            "original_nashconv_bb": max(0., br[0] - br[1]),
            "scope": "finite weighted river, single pot bet, exhaustive pure best responses"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cards", type=int, choices=(4, 5, 6))
    parser.add_argument("--abstraction", choices=("identity", "card", "action", "combined"))
    parser.add_argument("--all", action="store_true")
    args = parser.parse_args()
    if args.all:
        if args.cards or args.abstraction:
            parser.error("--all cannot be combined with --cards or --abstraction")
        result = [solve(n, a) for n in (4, 5, 6)
                  for a in ("identity", "card", "action", "combined")]
    else:
        if args.cards is None or args.abstraction is None:
            parser.error("provide both --cards and --abstraction, or --all")
        result = solve(args.cards, args.abstraction)
    print(json.dumps(result, indent=2))
