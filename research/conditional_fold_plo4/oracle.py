"""Exact single-actor fold constraints in a bounded PLO4-high fixture.

The opponent bets pot after two checked streets and calls a river raise.
Exposure is fixed by that opponent and the declared board weights. This
oracle does not solve a two-player equilibrium or infer policies from data.
"""
from dataclasses import dataclass
from fractions import Fraction as F
from itertools import product

from research.node_lock_wave1.plo4 import DECK, FLOP, shares
from research.node_lock_wave1.plo4_vector_control import HANDS

BOARDS = (("2d", "3d"), ("2d", "3s"))
ACTIONS = ("fold", "call", "raise_pot")


@dataclass(frozen=True)
class Row:
    key: tuple
    weight: F
    values: tuple
    actions: tuple = ACTIONS


def fixture(exposures=(F(1), F(4)), dead=()):
    """Conditional facing-bet rows. Board exposure is externally supplied."""
    exposures = tuple(map(F, exposures))
    dead = set(dead)
    if len(exposures) != 2 or any(w < 0 for w in exposures) or not dead.issubset(DECK):
        raise ValueError("two nonnegative board exposures required")
    rows = []
    for board, exposure in zip(BOARDS, exposures):
        public = set((*FLOP, *board))
        if public & dead:
            if exposure:
                raise ValueError("positive exposure on a blocked board")
            continue
        pairs = [(i, j) for i in range(2) for j in range(2)
                 if len(set((*FLOP, *board, *HANDS[0][i], *HANDS[1][j]))) == 13
                 and not dead.intersection((*HANDS[0][i], *HANDS[1][j]))]
        if not pairs:
            if exposure:
                raise ValueError("positive exposure without compatible hands")
            continue
        for i in range(2):
            others = [j for h, j in pairs if h == i]
            if not others:
                continue
            equities = [shares(HANDS[0][i], HANDS[1][j], (*FLOP, *board)) for j in others]
            equity = sum(equities, F(0)) / len(equities)
            # Pot 10, sunk contribution 5 each. Call costs 10. A pot
            # raise contributes 40 total, followed by the opponent's call.
            values = (F(-5), 30 * equity - 15, 90 * equity - 45)
            rows.append(Row((board, i), exposure * len(others) / len(pairs), values))
    return tuple(rows)


def evaluate(rows, policy):
    """Evaluate explicit action probabilities under the supplied exposure."""
    rows = tuple(rows)
    if (len({r.key for r in rows}) != len(rows) or
            any(r.weight < 0 or len(r.actions) != len(r.values) or
                not r.actions or len(set(r.actions)) != len(r.actions) for r in rows)):
        raise ValueError("invalid rows")
    total = sum((r.weight for r in rows), F(0))
    if total <= 0:
        raise ValueError("zero facing-bet mass; abstain")
    value = fold = F(0)
    for row in rows:
        probs = tuple(map(F, policy[row.key]))
        if (len(probs) != len(row.actions) or not probs or min(probs) < 0 or sum(probs) != 1):
            raise ValueError("invalid action distribution")
        value += row.weight * sum(p * q for p, q in zip(probs, row.values))
        if "fold" in row.actions:
            fold += row.weight * probs[row.actions.index("fold")]
    return value / total, fold / total


def fixed_policy_export(kind, rows, policy):
    """Validate an explicit per-combo policy before any frozen-port handoff."""
    if kind != "fixed_per_combo":
        raise ValueError("aggregate or descriptive targets cannot enter the frozen-policy port")
    rows = tuple(rows)
    if set(policy) != {row.key for row in rows}:
        raise ValueError("complete explicit per-combo policy required")
    evaluate(rows, policy)
    return {row.key: tuple(map(F, policy[row.key])) for row in rows}


def solve_group(rows, lower, upper=None, maximize=True):
    """Enumerate vertices of simplex rows with one weighted fold bound.

    At a vertex at most one row mixes fold and a nonfold action. Remaining
    rows are pure. Call and raise remain free wherever the constraint permits.
    """
    rows = tuple(rows)
    lower, upper = F(lower), F(lower if upper is None else upper)
    if not 0 <= lower <= upper <= 1:
        raise ValueError("invalid fold interval")
    if len(rows) > 8:
        raise ValueError("exact oracle supports at most eight rows")
    if len({r.key for r in rows}) != len(rows) or any(
           r.weight < 0 or len(r.actions) != len(r.values) or len(r.actions) > 3 or
           not r.actions or len(set(r.actions)) != len(r.actions) for r in rows):
        raise ValueError("invalid rows")
    total = sum((r.weight for r in rows), F(0))
    if total <= 0:
        return {"status": "abstain", "reason": "zero facing-bet mass"}
    best = None

    def consider(probs):
        nonlocal best
        fold = sum(r.weight * (p[r.actions.index("fold")] if "fold" in r.actions else 0)
                   for r, p in zip(rows, probs)) / total
        if not lower <= fold <= upper:
            return
        value = sum(r.weight * sum(p * q for p, q in zip(ps, r.values))
                    for r, ps in zip(rows, probs)) / total
        if best is None or (value > best[0] if maximize else value < best[0]):
            best = (value, fold, tuple(probs))

    def pure(row, action):
        return tuple(F(a == action) for a in range(len(row.actions)))

    for choices in product(*(range(len(r.actions)) for r in rows)):
        consider([pure(r, a) for r, a in zip(rows, choices)])
    for i, row in enumerate(rows):
        if not row.weight or "fold" not in row.actions:
            continue
        fold_index = row.actions.index("fold")
        for choices in product(*(range(len(r.actions)) for j, r in enumerate(rows) if j != i)):
            others = iter(choices)
            probs = [None if j == i else pure(r, next(others)) for j, r in enumerate(rows)]
            fixed = sum(r.weight * (p[r.actions.index("fold")] if "fold" in r.actions else 0)
                        for r, p in zip(rows, probs) if p is not None)
            for bound in (lower, upper):
                fraction = (bound * total - fixed) / row.weight
                if 0 <= fraction <= 1:
                    for a in range(len(row.actions)):
                        if a == fold_index:
                            continue
                        p = [F(0)] * len(row.actions)
                        p[fold_index], p[a] = fraction, 1 - fraction
                        probs[i] = tuple(p)
                        consider(probs)
    if best is None:
        return {"status": "infeasible", "reason": "fold bound conflicts with legal actions"}
    value, fold, probabilities = best
    return {"status": "optimal", "value_bb": value, "fold_rate": fold,
            "policy": {r.key: p for r, p in zip(rows, probabilities)},
            "feasibility_residual": F(0), "optimization_residual": F(0)}


def solve_by_board(rows, target):
    """Independent per-board constraints with the same target."""
    rows = tuple(rows)
    groups = {board: solve_group([r for r in rows if r.key[0] == board], target)
              for board in BOARDS}
    return groups


if __name__ == "__main__":
    import hashlib
    import json
    rows = fixture()
    pooled = solve_group(rows, F(4, 5))
    minimum = solve_group(rows, F(4, 5), maximize=False)
    boards = solve_by_board(rows, F(4, 5))
    # Tuple keys are represented as rows in the command output.
    def serial(result):
        if isinstance(result, dict):
            return {str(k): serial(v) for k, v in result.items()}
        if isinstance(result, (tuple, list)):
            return [serial(v) for v in result]
        return str(result) if isinstance(result, F) else result
    spec = {"flop": FLOP, "boards": BOARDS, "hands": HANDS, "exposures": [1, 4],
            "actions": ACTIONS, "pot_bb": 10, "stacks_behind_bb": [100, 100],
            "rake": 0, "opponent": "pot after checks, calls raise"}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    print(json.dumps(serial({"schema": "conditional-fold-plo4/v1", "fixture_sha256": digest,
                             "specification": spec, "rows": len(rows),
                             "scope": "fixed opponent, reference exposure",
                             "pooled": pooled, "pooled_minimum": minimum,
                             "per_board": boards}), indent=2))
