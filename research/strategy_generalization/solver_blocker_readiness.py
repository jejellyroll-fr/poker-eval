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
        "no solver-derived opponent population-model variants or held-out model family",
        "no paired complete candidate-policy artifact for target-fit and transferred blocker arms",
        "no solver-derived blocker-ablation campaign with matched feature/tuning budgets",
    ]
    supported_inputs = []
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
        "complete_transfer_experiments_present": has_complete_transfers,
        "complete_transferred_policy_persisted": has_persisted_transfer_policy,
        "blockers": blockers,
        "required_unblockers": [
            "persist hash-bound complete profiles for source, target-fit, and both blocker transfer arms",
            "declare nominal, held-out, and misspecified opponent response models with per-combo action distributions",
            "materialize matched check/bet EVs and reach from the same weighted ranges and tree",
            "run the four arms under identical tuning, complexity, coverage, and held-out budgets",
            "validate with an independent exhaustive blocker-conditioned oracle",
        ],
    }


def main() -> None:
    root = Path(__file__).resolve().parent
    rows = json.loads((root / "results/solver-profile-rows-plo4-v4.json").read_text())
    transfer = json.loads((root / "results/solver-complete-policy-transfer-plo4-v1.json").read_text())
    print(json.dumps(assess(rows, transfer), indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
