"""Independent finite normal-form oracle for the two synthetic river fixtures.

SciPy proposes mixed strategies. Fraction arithmetic verifies the resulting
primal/dual certificate exactly. Requires SciPy for the LP proposal only.
"""
import itertools
import json
from fractions import Fraction as F

from studio_e2e import ROOT, cards, rows, score


def build(name):
    tree = json.loads((ROOT / "fixtures" / f"{name}.json").read_text())
    nodes = tree["nodes"]
    by_id = {n["id"]: i for i, n in enumerate(nodes)}
    data = rows((ROOT / "evidence" / f"{name}-studio.txt").read_text())
    board = cards("Ks9d6d2d3d")
    args = json.loads((ROOT / "evidence" / f"{name}-argv.json").read_text())
    hands = [[frozenset(cards(h)) for h in args[args.index(f"--range{p}") + 1].split(",")]
             for p in range(2)]
    assert len(hands) == 2 and all(len(h) == 2 for h in hands)
    infos = [[(i, h) for i, n in enumerate(nodes) if n["type"] == "player"
              and n["player"] == p for h in hands[p]] for p in range(2)]
    policies = [list(itertools.product(range(2), repeat=len(info))) for info in infos]
    assert all(len(p) == 16 for p in policies)
    index = [{key: i for i, key in enumerate(info)} for info in infos]
    observed = {}
    for hand, node, actor, freq, _ in data:
        key = (int(node), frozenset(cards(hand)))
        # Report action order follows the tree; labels check/bet map to call/raise.
        n = nodes[int(node)]
        labels = ["check" if a["type"] == "call" and i < 2 else a["type"]
                  for i, a in enumerate(n["actions"])]
        if n["actions"][0]["type"] == "fold":
            labels = ["fold", "call"]
        else:
            labels = ["check", "bet"]
        observed[(int(actor[1:]) - 1, key)] = tuple(F(str(round(freq[x], 3))) for x in labels)
    assert len(observed) == sum(map(len, infos))

    scores = {}
    for p in range(2):
        for h in hands[p]:
            scores[p, h] = score(tuple(h), board)
    deals = [(a, b) for a in hands[0] for b in hands[1] if not a & b]
    assert deals

    def payoff(deal, choices):
        def walk(i, contributions):
            n = nodes[i]
            if n["type"] == "terminal":
                total = F(4) + sum(contributions)
                s0, s1 = scores[0, deal[0]], scores[1, deal[1]]
                gross = total if s0 > s1 else total / 2 if s0 == s1 else F(0)
                return gross - contributions[0] - 2
            p = n["player"]
            probs = choices[p](i, deal[p])
            value = F(0)
            for prob, action in zip(probs, n["actions"]):
                if not prob:
                    continue
                c = list(contributions)
                kind = action["type"]
                if kind == "fold":
                    gross = F(4) + sum(c) if p == 1 else F(0)
                    v = gross - c[0] - 2
                else:
                    if kind == "raise":
                        c[p] = max(c) + 2
                    elif kind == "call":
                        c[p] = max(c)
                    else:
                        raise AssertionError(kind)
                    v = walk(by_id[action["next"]], c)
                value += prob * v
            return value
        return walk(by_id[tree["root"]], [F(0), F(0)])

    pure = []
    for p in range(2):
        def policy(bits, player=p):
            return lambda node, hand: ((F(1), F(0)) if bits[index[player][node, hand]] == 0
                                       else (F(0), F(1)))
        pure.append([policy(bits) for bits in policies[p]])
    def average(a, b):
        return sum((payoff(d, (a, b)) for d in deals), F(0)) / len(deals)
    matrix = [[average(a, b) for b in pure[1]] for a in pure[0]]
    fixed = [lambda node, hand, p=p: observed[p, (node, hand)] for p in range(2)]
    value = average(*fixed)
    br0 = max(average(a, fixed[1]) for a in pure[0])
    br1 = min(average(fixed[0], b) for b in pure[1])
    return matrix, value, br0 - br1


def certify(matrix):
    from scipy.optimize import linprog
    import numpy as np
    a = np.array(matrix, dtype=float)
    m, n = a.shape
    row = linprog([0] * m + [-1], A_ub=np.c_[-a.T, np.ones(n)],
                  b_ub=np.zeros(n), A_eq=[[1] * m + [0]], b_eq=[1],
                  bounds=[(0, None)] * m + [(None, None)], method="highs")
    col = linprog([0] * n + [1], A_ub=np.c_[a, -np.ones(m)],
                  b_ub=np.zeros(m), A_eq=[[1] * n + [0]], b_eq=[1],
                  bounds=[(0, None)] * n + [(None, None)], method="highs")
    assert row.success and col.success
    def rational(xs):
        result = [F(float(x)).limit_denominator(100000) for x in xs]
        assert min(result) >= 0 and sum(result) == 1
        return result
    x, y = rational(row.x[:-1]), rational(col.x[:-1])
    lower = min(sum(x[i] * matrix[i][j] for i in range(m)) for j in range(n))
    upper = max(sum(matrix[i][j] * y[j] for j in range(n)) for i in range(m))
    assert lower == upper, (lower, upper)
    return lower


if __name__ == "__main__":
    for name in ("holdem-river", "plo4-river"):
        matrix, value, gap = build(name)
        print(f"{name}: exact centered equilibrium value={certify(matrix)}, "
              f"rounded-report profile value={value}, NashConv={gap} ({float(gap):.6f})")
