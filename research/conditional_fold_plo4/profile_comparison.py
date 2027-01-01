"""Compare explicit #789 river locks with aggregate constraints in one fixture."""
from dataclasses import replace
from fractions import Fraction as F
import hashlib
import json

from .oracle import BOARDS, fixture, evaluate, fixed_policy_export, solve_group, solve_by_board
from .reach import BET


def serial(value):
    if isinstance(value, dict):
        return {str(k): serial(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return [serial(v) for v in value]
    return str(value) if isinstance(value, F) else value


def compare():
    # The #789 vector control fixes fold/call to 0.8/0.2 on turn 2d.
    # This fixture adds a legal raise, assigned zero by the fixed policy.
    rows = fixture()
    fixed = fixed_policy_export("fixed_per_combo", rows, {
        r.key: (F(4, 5), F(1, 5), F(0)) for r in rows})
    fixed_value, target = evaluate(rows, fixed)
    pooled_max = solve_group(rows, target)
    pooled_min = solve_group(rows, target, maximize=False)
    board_results = solve_by_board(rows, target)
    board_policy = {key: p for result in board_results.values() for key, p in result["policy"].items()}
    board_value, board_rate = evaluate(rows, board_policy)
    # The same behavioral policy under a changed upstream exposure.
    shifted = tuple(replace(r, weight=r.weight * (F(1, 4) if r.key[0] == BOARDS[0] else F(1)))
                    for r in rows)
    shifted_value, shifted_rate = evaluate(shifted, fixed)
    shifted_max = solve_group(shifted, target)
    spec = {"boards": BOARDS, "exposure": [1, 4], "fold_by_hand": ["4/5", "4/5"],
            "raise_when_fixed": 0, "pot_bb": 10, "stack_behind_bb": 100, "rake": 0,
            "shift_first_board_exposure_factor": "1/4"}
    digest = hashlib.sha256(json.dumps(spec, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return {"schema": "conditional-fold-plo4-profile-comparison/v1", "fixture_sha256": digest,
            "specification": spec, "rows": len(rows), "fixed_policy": fixed,
            "fixed_value_bb": fixed_value, "target": target,
            "per_board_value_bb": board_value, "per_board_rate": board_rate,
            "per_board_policy": board_policy, "pooled_max": pooled_max, "pooled_min": pooled_min,
            "shifted_fixed_value_bb": shifted_value, "shifted_fixed_rate": shifted_rate,
            "shifted_pooled_max": shifted_max,
            "scope": "projected #789 lock on #792 fixed-opponent fixture; no equilibrium claim"}


if __name__ == "__main__":
    print(json.dumps(serial(compare()), indent=2))
