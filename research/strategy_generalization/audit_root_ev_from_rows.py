"""Reconstruct each profile's root decision EV from exported combo rows.

This deliberately consumes only checked-in JSON. It independently applies
the required row aggregation identity and emits certificate deltas so the
same command can be run before and after regenerating the reports.
"""

from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
ABS_TOLERANCE_CHIPS = 1e-10


def root_row_value(node: dict[str, object]) -> float:
    total = 0.0
    rows = node["rows"]
    if not isinstance(rows, list):
        raise TypeError("root rows must be a list")
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("root row entries must be objects")
        ev = row["conditional_action_ev"]
        probs = row["action_probabilities"]
        if not isinstance(ev, list) or not isinstance(probs, list):
            raise TypeError("root rows require complete EV and probability vectors")
        total += float(row["reach_weight"]) * sum(
            float(probability) * float(action_ev)
            for probability, action_ev in zip(probs, ev, strict=True)
        )
    return total


def main() -> None:
    for version in range(1, 5):
        path = RESULTS / f"solver-profile-rows-plo4-v{version}.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        for profile in report["profiles"]:
            root = next(node for node in profile["nodes"] if node["node"] == 0)
            acting_seat = int(root["player"])
            certified = float(
                profile["source_profile"]["policy_value_chips"][acting_seat]
            )
            reconstructed = root_row_value(root)
            delta = reconstructed - certified
            if abs(delta) > ABS_TOLERANCE_CHIPS:
                raise AssertionError(
                    f"{path.name}:{profile['profile_id']}: row-root EV "
                    f"{reconstructed:.17g} != certified {certified:.17g}; "
                    f"delta {delta:.17g} exceeds "
                    f"{ABS_TOLERANCE_CHIPS:g} chips"
                )
            print(
                f"v{version}\t{profile['profile_id']}\tseat={acting_seat}"
                f"\tcertified={certified:.12g}"
                f"\treconstructed={reconstructed:.12g}"
                f"\tdelta={delta:.12g}"
            )


if __name__ == "__main__":
    main()
