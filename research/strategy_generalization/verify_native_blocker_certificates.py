"""Verify native A–D blocker certificates against exhaustive Python traversal."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fixed_opponent_profile_eval import (
    compose_one_seat_policy,
    exhaustive_pair_best_response_values,
    exhaustive_pair_policy_values,
)
from solver_blocker_ablation import build_four_arms, load_declared_fixture
from solver_profiles import canonical_profile_hash


def verify(root: Path) -> dict[str, Any]:
    target, rows, manifest, ranges = load_declared_fixture(root)
    result_dir = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1"
    arms_by_seat = {
        seat: build_four_arms(target, rows, manifest, ranges,
                              profile_id="plo4-solver-two-raise-1", seat=seat)[0]
        for seat in (0, 1)
    }
    rows_out = []
    for seat in (0, 1):
        for label, arm_id in zip("ABCD", (
            "frozen_solver_reference", "blocker_blind_category_heuristic",
            "nuts_blocker_only_heuristic", "full_conditional_combo_heuristic",
        ), strict=True):
            composed = (target if label == "A" else
                        compose_one_seat_policy(target, arms_by_seat[seat][arm_id], seat))
            cert = json.loads((result_dir / f"native-blocker-{label}-hero-{seat}.json").read_text())
            values = exhaustive_pair_policy_values(manifest, composed, ranges)
            br_values = exhaustive_pair_best_response_values(manifest, composed, ranges)
            if cert.get("strategy_hash") != canonical_profile_hash(composed):
                raise ValueError(f"{label} seat {seat}: certificate strategy hash mismatch")
            if cert.get("tree_hash") != manifest["tree_hash"]:
                raise ValueError(f"{label} seat {seat}: certificate tree hash mismatch")
            if cert.get("range_hashes") != composed["range_hashes"]:
                raise ValueError(f"{label} seat {seat}: certificate range hashes mismatch")
            policy_delta = max(
                abs(float(cert["policy_value"]["chips"][s]) - values[s])
                for s in (0, 1)
            )
            if policy_delta > 1e-10:
                raise ValueError(
                    f"{label} seat {seat}: policy certificate differs from exhaustive value "
                    f"by {policy_delta:.3g} chips"
                )
            br_delta = max(
                abs(float(cert["br_value"]["chips"][s]) - br_values[s])
                for s in (0, 1)
            )
            if br_delta > 1e-10:
                raise ValueError(
                    f"{label} seat {seat}: best-response certificate differs from exhaustive "
                    f"value by {br_delta:.3g} chips"
                )
            rows_out.append({
                "arm": label, "hero_seat": seat,
                "strategy_hash": cert["strategy_hash"],
                "verdict": cert["verdict"], "mode": cert["mode"],
                "root_values_chips": cert["policy_value"]["chips"],
                "best_response_values_chips": cert["br_value"]["chips"],
                "nashconv_chips": cert["nashconv"]["chips"],
                "exhaustive_root_values_chips": values,
                "exhaustive_best_response_values_chips": br_values,
                "max_abs_agreement_delta_chips": max(
                    *[abs(float(cert["policy_value"]["chips"][s]) - values[s]) for s in (0, 1)],
                    *[abs(float(cert["br_value"]["chips"][s]) - br_values[s]) for s in (0, 1)],
                ),
            })
    return {"schema": "pe-native-blocker-ablation-certification/v1", "rows": rows_out}


if __name__ == "__main__":
    root = Path(__file__).resolve().parents[2]
    output = verify(root)
    path = root / "research/strategy_generalization/results/fixed-opponent-plo4-v1/native-blocker-ablation-certification-v1.json"
    path.write_text(json.dumps(output, indent=2, sort_keys=True) + "\n", encoding="utf-8")
