"""Counterfactual feedback for a bounded three-player river betting tree.

One fixed bet, no raises or side pots. All players contribute one unit
initially. Folded hands remain in the compatibility calculation.
"""
from dataclasses import replace
from fractions import Fraction as F
import math

from .operator import sparse, validate


def tree():
    nodes, leaves = {}, {}
    def visit(history, pending, active, paid, bettor):
        if not pending:
            leaves[history] = (tuple(active), tuple(paid))
            return
        player, rest = pending[0], pending[1:]
        nodes[history] = player
        if bettor is None:
            visit(history+(0,), rest, active, paid, None)
            next_paid = list(paid)
            next_paid[player] = 1
            others = ((player+1) % 3, (player+2) % 3)
            visit(history+(1,), others, active, next_paid, player)
        else:
            folded = list(active)
            folded[player] = False
            visit(history+(0,), rest, folded, paid, bettor)
            called = list(paid)
            called[player] = 1
            visit(history+(1,), rest, active, called, bettor)
    visit((), (0, 1, 2), [True]*3, [0]*3, None)
    return nodes, leaves


def policies(ranges, nodes, policy):
    expected = {(p, h.mask, history) for history, p in nodes.items() for h in ranges[p]}
    if set(policy) != expected:
        raise ValueError("policy must cover every hand and public decision")
    for mix in policy.values():
        if len(mix) != 2 or any(not math.isfinite(x) or x < 0 or x > 1 for x in mix) or \
                abs(sum(mix)-1) > 1e-12:
            raise ValueError("invalid action probabilities")


def exact_inputs(ranges, policy):
    """Preserve the exact binary value of floats and normalize each action mix."""
    ranges = [[replace(h, weight=F(h.weight)) for h in hands] for hands in ranges]
    normalized = {}
    for key, mix in policy.items():
        values = tuple(F(x) for x in mix)
        total = sum(values)
        normalized[key] = tuple(x/total for x in values)
    return ranges, normalized


def feedback(ranges, policy, board=0, cap=1000000, work_limit=1000000):
    """Return normalized chance/opponent-weighted action values and regrets."""
    validate(ranges, board)
    nodes, leaves = tree()
    policies(ranges, nodes, policy)
    if type(work_limit) is not int or work_limit < 1:
        raise ValueError("positive work limit required")
    # Upper bound on hero/leaf sparse calls, independent of support density.
    work = sum(len(ranges[p]) * sum(leaf[:len(hist)] == hist for leaf in leaves)
               for hist, p in nodes.items())
    if work > work_limit:
        raise ValueError("feedback exceeds work limit")
    ranges, policy = exact_inputs(ranges, policy)
    mass, _ = sparse(ranges, board, cap=cap)
    normalizer = sum(h.weight * row[0] for h, row in zip(ranges[0], mass))
    if normalizer <= 0:
        raise ValueError("zero joint support")
    result = {}
    for history, hero in nodes.items():
        values = [[0, 0] for _ in ranges[hero]]
        reaches = [0 for _ in ranges[hero]]
        for leaf, (active, paid) in leaves.items():
            if leaf[:len(history)] != history:
                continue
            action = leaf[len(history)]
            # Exclude this player's earlier actions and the forced action.
            # Later decisions by the same player still follow the policy.
            def weight(player, hand):
                w = hand.weight
                for d, a in enumerate(leaf):
                    actor = nodes[leaf[:d]]
                    if actor == player and (player != hero or d > len(history)):
                        w *= policy[player, hand.mask, leaf[:d]][a]
                return w
            ordered = [hero] + [p for p in range(3) if p != hero]
            weighted = [[replace(h, weight=weight(p, h)) for h in ranges[p]] for p in ordered]
            # Rank categories are relative to each hero; folded hands still block.
            for i, h in enumerate(weighted[0]):
                opponents = [[replace(o, rank=(0 if not active[p] else
                                   0 if o.rank < h.rank else 1 if o.rank == h.rank else 2))
                              for o in weighted[j]] for j, p in enumerate(ordered[1:], 1)]
                hero_row = [replace(h, rank=1)]
                rows, _ = sparse([hero_row, *opponents], board,
                                 pot=3+sum(paid) if active[hero] else 0,
                                 invested=1+paid[hero], cap=cap)
                values[i][action] += h.weight * rows[0][2]
                # Each forced action has one unit of reach across its continuations.
                # The two actions share that reach equally in this leaf sum.
                reaches[i] += F(1, 2) * h.weight * rows[0][0]
        for h, u, reach in zip(ranges[hero], values, reaches):
            u = [x/normalizer for x in u]
            mix = policy[hero, h.mask, history]
            mean = sum(p*v for p, v in zip(mix, u))
            result[hero, h.mask, history] = {"counterfactual_reach": reach/normalizer,
                "action_values": tuple(u), "regret": tuple(v-mean for v in u)}
    return result

def exhaustive(ranges, policy, board=0):
    """Independent legal-deal walk, with no subset moments."""
    from itertools import product
    validate(ranges, board)
    nodes, leaves = tree()
    policies(ranges, nodes, policy)
    ranges, policy = exact_inputs(ranges, policy)
    out = {(p, h.mask, hist): [0, 0, 0] for hist, p in nodes.items() for h in ranges[p]}
    total = 0
    for deal in product(*ranges):
        if any(deal[i].mask & deal[j].mask for i in range(3) for j in range(i)):
            continue
        prior = math.prod(h.weight for h in deal)
        total += prior
        for leaf, (active, paid) in leaves.items():
            winners = [i for i in range(3) if active[i] and
                       all(not active[j] or deal[i].rank >= deal[j].rank for j in range(3))]
            for d, action in enumerate(leaf):
                hero = nodes[leaf[:d]]
                mass = prior
                for e, a in enumerate(leaf):
                    if e == d:
                        continue
                    p = nodes[leaf[:e]]
                    if p == hero and e < d:
                        continue
                    mass *= policy[p, deal[p].mask, leaf[:e]][a]
                utility = (F(3+sum(paid), len(winners)) if hero in winners else 0) - 1-paid[hero]
                row = out[hero, deal[hero].mask, leaf[:d]]
                row[action] += mass*utility
                row[2] += mass/2
    if total <= 0:
        raise ValueError("zero joint support")
    result = {}
    for key, (a, b, reach) in out.items():
        u = (a/total, b/total)
        mean = sum(p*v for p,v in zip(policy[key], u))
        result[key] = {"counterfactual_reach": reach/total, "action_values": u,
                       "regret": tuple(v-mean for v in u)}
    return result


def regret_step(ranges, regrets, board=0):
    """One synchronous regret-matching update in the bounded research tree."""
    nodes, _ = tree()
    keys = {(p, h.mask, hist) for hist, p in nodes.items() for h in ranges[p]}
    if set(regrets) != keys or any(len(r) != 2 or any(not math.isfinite(x) for x in r)
                                   for r in regrets.values()):
        raise ValueError("invalid regret state")
    policy = {}
    for key, row in regrets.items():
        positive = [max(F(0), F(x)) for x in row]
        total = sum(positive)
        policy[key] = tuple((x/total if isinstance(total, float) else F(x, total))
                            for x in positive) if total else (F(1, 2), F(1, 2))
    values = feedback(ranges, policy, board)
    updated = {key: tuple(a+b for a, b in zip(regrets[key], values[key]["regret"])) for key in keys}
    return policy, values, updated
