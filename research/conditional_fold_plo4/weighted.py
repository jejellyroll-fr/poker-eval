"""Bounded weighted PLO4 fold constraints with unequal showdown equities."""
from fractions import Fraction as F
import hashlib
import json

from .oracle import Row, evaluate, solve_group
from .profile_comparison import serial
from research.node_lock_wave1.plo4 import FLOP, RANGES, shares

BOARDS = (("2d", "3d"), ("2d", "2c"))
RANGE_INDICES = ((0, 2), (1, 2))


def specification():
    return {"schema": "conditional-fold-plo4-weighted/v1", "flop": FLOP,
            "boards": BOARDS, "ranges": tuple(tuple(RANGES[p][i] for i in indices)
                for p, indices in enumerate(RANGE_INDICES)),
            "board_exposures": (1, 4), "pot_bb": 10, "stack_behind_bb": 100,
            "rake": 0, "opponent": "pot then call raise",
            "weight_definition": "board exposure times compatible private pair weight / board pair weight"}


def fixture():
    """Aggregate the hidden opponent before constructing each actor row."""
    spec = specification()
    oop, ip = spec["ranges"]
    rows = []
    for board, exposure in zip(BOARDS, spec["board_exposures"]):
        public = (*FLOP, *board)
        pairs = [(i, j, F(wa) * F(wb), shares(a, b, public))
                 for i, (a, wa) in enumerate(oop)
                 for j, (b, wb) in enumerate(ip)
                 if len(set((*public, *a, *b))) == 13]
        total = sum((w for _, _, w, _ in pairs), F(0))
        if not total:
            raise ValueError("positive exposure without compatible hands")
        for i in range(len(oop)):
            group = [(w, equity) for h, _, w, equity in pairs if h == i]
            mass = sum((w for w, _ in group), F(0))
            if not mass:
                continue
            equity = sum((w * e for w, e in group), F(0)) / mass
            rows.append(Row((board, i), F(exposure) * mass / total,
                            (F(-5), 30 * equity - 15, 90 * equity - 45)))
    return tuple(rows)


def compare():
    rows = fixture()
    target = F(4, 5)
    fixed = {r.key: (target, 1-target, F(0)) for r in rows}
    pooled = solve_group(rows, target)
    per_board = {board: solve_group([r for r in rows if r.key[0] == board], target)
                 for board in BOARDS}
    board_policy = {key: p for result in per_board.values() for key, p in result["policy"].items()}
    spec = specification()
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "conditional-fold-weighted-comparison/v1", "fixture_sha256": digest,
            "specification": spec, "rows": [dict(key=r.key, weight=r.weight, values=r.values) for r in rows],
            "fixed": evaluate(rows, fixed), "pooled": pooled, "per_board": per_board,
            "per_board_value_and_rate": evaluate(rows, board_policy),
            "scope": "fixed opponent and externally supplied board exposure; no equilibrium claim"}


if __name__ == "__main__":
    print(json.dumps(serial(compare()), indent=2))
