"""Write composed A–D policies for static native certification runs."""

from __future__ import annotations

import json
from pathlib import Path

from fixed_opponent_profile_eval import compose_one_seat_policy
from solver_blocker_ablation import build_four_arms, load_declared_fixture


def main() -> None:
    root = Path(__file__).resolve().parents[2]
    target, rows, manifest, ranges = load_declared_fixture(root)
    output = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/native-blocker-profiles"
    output.mkdir(parents=True, exist_ok=True)
    arms_in_order = (
        ("A", "frozen_solver_reference"),
        ("B", "blocker_blind_category_heuristic"),
        ("C", "nuts_blocker_only_heuristic"),
        ("D", "full_conditional_combo_heuristic"),
    )
    for seat in (0, 1):
        arms, _ = build_four_arms(target, rows, manifest, ranges,
                                  profile_id="plo4-solver-two-raise-1", seat=seat)
        for label, arm_id in arms_in_order:
            composed = (target if label == "A" else
                        compose_one_seat_policy(target, arms[arm_id], seat))
            path = output / f"blocker-{label}-hero-{seat}.json"
            path.write_text(json.dumps(composed, indent=2, sort_keys=True) + "\n",
                            encoding="utf-8")


if __name__ == "__main__":
    main()
