"""Report whether checked-in solver artifacts support blocker ablation (#555).

This is a fail-closed capability audit. It never interprets synthetic
blocker-ablation values as solver-derived evidence and emits no EV estimates.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

SCHEMA = "pe-solver-blocker-readiness/v1"


def assess(profile_rows: dict[str, Any], complete_transfer: dict[str, Any]) -> dict[str, Any]:
    profiles = profile_rows.get("profiles")
    has_rows = isinstance(profiles, list) and bool(profiles) and all(
        isinstance(profile, dict)
        and isinstance(profile.get("nodes"), list)
        and all(isinstance(node, dict) and isinstance(node.get("rows"), list)
                and bool(node.get("rows"))
                for node in profile["nodes"])
        for profile in profiles
    )
    has_conditional_ev = has_rows and all(
        isinstance(row.get("conditional_action_ev"), list)
        for profile in profiles for node in profile["nodes"]
        for row in node["rows"]
    )
    has_policy_rows = has_rows and all(
        isinstance(row.get("action_probabilities"), list)
        for profile in profiles for node in profile["nodes"]
        for row in node["rows"]
    )
    has_complete_transfers = bool(complete_transfer.get("experiments"))
    # Current certified transfer reports summarize changed columns, but do not
    # persist the full target-seat action vector needed for paired traversal.
    has_persisted_transfer_policy = any(
        isinstance(experiment, dict)
        and isinstance(experiment.get("transferred_policy_by_node"), dict)
        for experiment in (complete_transfer.get("experiments") or [])
    )
    blockers = [
        "no held-out nominal/worst-case opponent response-model family beyond the frozen solver policy",
        "no paired complete blocker-blind, nuts-only, and full blocker candidate policies",
        "no matched solver-derived blocker campaign with shared feature, tuning, and coverage budgets",
    ]
    supported_inputs = []
    seats = sorted({
        node.get("player")
        for profile in (profiles if isinstance(profiles, list) else [])
        for node in (profile.get("nodes", []) if isinstance(profile, dict) else [])
        if isinstance(node, dict) and isinstance(node.get("player"), int)
    })
    row_count = sum(
        len(node.get("rows", []))
        for profile in (profiles if isinstance(profiles, list) else [])
        for node in (profile.get("nodes", []) if isinstance(profile, dict) else [])
        if isinstance(node, dict) and isinstance(node.get("rows"), list)
    )
    node_count = sum(
        len(profile.get("nodes", []))
        for profile in (profiles if isinstance(profiles, list) else [])
        if isinstance(profile, dict) and isinstance(profile.get("nodes"), list)
    )
    if has_conditional_ev:
        supported_inputs.append("per-combo conditional action EV rows for source profiles")
    if has_policy_rows:
        supported_inputs.append("per-combo source policy probabilities")
    if not has_rows:
        blockers.append("profile-row artifact is missing complete decision rows")
    return {
        "schema": SCHEMA,
        "status": "UNSUPPORTED",
        "claim": "No solver-derived blocker-ablation result is available.",
        "emitted_numerical_evidence": False,
        "available_artifact_capabilities": supported_inputs,
        "source_profile_row_coverage": {
            "profile_count": len(profiles) if isinstance(profiles, list) else 0,
            "decision_node_count": node_count,
            "combo_row_count": row_count,
            "acting_seats": seats,
            "includes_per_combo_reference_policy": has_policy_rows,
            "includes_conditional_action_ev": has_conditional_ev,
        },
        "complete_transfer_experiments_present": has_complete_transfers,
        "complete_transferred_policy_persisted": has_persisted_transfer_policy,
        "blockers": blockers,
        "required_unblockers": [
            "persist hash-bound complete profiles for frozen reference, target-fit, and all blocker candidate arms",
            "declare a nominal frozen-solver opponent plus held-out and misspecified response models with compatible per-combo policies",
            "materialize blocker-conditioned compatible opponent ranges, fold/call/raise mass, showdown equity, and continuation values",
            "run four arms on identical weighted ranges, tree, tuning, complexity, coverage, and held-out contexts",
            "validate each blocker-conditioned value and root aggregation with an independent exhaustive oracle",
        ],
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    rows = json.loads((root / "results/solver-profile-rows-plo4-v4.json").read_text())
    transfer = json.loads((root / "results/solver-complete-policy-transfer-plo4-v1.json").read_text())
    print(json.dumps(assess(rows, transfer), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
