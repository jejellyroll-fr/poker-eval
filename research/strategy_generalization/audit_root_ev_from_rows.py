"""Reconstruct each profile's root decision EV from exported combo rows.

This deliberately consumes only checked-in JSON. It independently applies
the required row aggregation identity and emits certificate deltas so the
same command can be run before and after regenerating the reports.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
RESULTS = ROOT / "results"
ABS_TOLERANCE_CHIPS = 1e-10
PROBABILITY_TOLERANCE = 1e-9


def _finite_number(value: object, label: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise TypeError(f"{label} must be a number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError(f"{label} must be finite")
    return result


def validate_tolerance(tolerance: float) -> float:
    result = _finite_number(tolerance, "tolerance")
    if result < 0.0:
        raise ValueError("tolerance must be non-negative")
    return result


def root_row_value(node: dict[str, object]) -> float:
    total = 0.0
    rows = node["rows"]
    if not isinstance(rows, list):
        raise TypeError("root rows must be a list")
    if not rows:
        raise ValueError("root rows must not be empty")
    seen_masks: set[int] = set()
    seen_hands: set[str] = set()
    for row in rows:
        if not isinstance(row, dict):
            raise TypeError("root row entries must be objects")
        mask = row.get("hand_mask")
        hand = row.get("hand")
        if isinstance(mask, bool) or not isinstance(mask, int) or mask <= 0:
            raise ValueError("root rows require a positive integer hand_mask")
        if not isinstance(hand, str) or not hand:
            raise ValueError("root rows require a non-empty hand identity")
        if mask in seen_masks or hand in seen_hands:
            raise ValueError(f"duplicate root combo identity: {hand}")
        seen_masks.add(mask)
        seen_hands.add(hand)

        reach = _finite_number(row.get("reach_weight"), "reach_weight")
        if reach < 0.0:
            raise ValueError("reach_weight must be non-negative")
        ev = row["conditional_action_ev"]
        probs = row["action_probabilities"]
        if not isinstance(ev, list) or not isinstance(probs, list):
            raise TypeError("root rows require complete EV and probability vectors")
        if not ev or len(probs) != len(ev):
            raise ValueError("root rows require equally sized non-empty action vectors")
        numeric_evs = [_finite_number(value, "conditional_action_ev") for value in ev]
        numeric_probs = [_finite_number(value, "action_probability") for value in probs]
        if any(probability < 0.0 or probability > 1.0 for probability in numeric_probs):
            raise ValueError("action probabilities must be in [0, 1]")
        if not math.isclose(sum(numeric_probs), 1.0, rel_tol=0.0,
                            abs_tol=PROBABILITY_TOLERANCE):
            raise ValueError("action probabilities must sum to one")
        total += reach * sum(
            probability * action_ev
            for probability, action_ev in zip(numeric_probs, numeric_evs, strict=True)
        )
    if not math.isfinite(total):
        raise ValueError("reconstructed root EV must be finite")
    return total


def certified_root_value(profile: dict[str, Any], acting_seat: int) -> float:
    if acting_seat not in (0, 1):
        raise ValueError("acting seat must be 0 or 1")
    source = profile.get("source_profile")
    if not isinstance(source, dict):
        raise TypeError("profile requires source_profile")
    values = source.get("policy_value_chips")
    if not isinstance(values, list) or len(values) != 2:
        raise ValueError("profile requires two certified policy values")
    return _finite_number(values[acting_seat], "certified policy value")


def assert_root_consistent(reconstructed: float, certified: float,
                           tolerance: float = ABS_TOLERANCE_CHIPS) -> float:
    tol = validate_tolerance(tolerance)
    reconstructed_value = _finite_number(reconstructed, "reconstructed root EV")
    certified_value = _finite_number(certified, "certified root EV")
    delta = reconstructed_value - certified_value
    if not math.isfinite(delta):
        raise ValueError("root EV delta must be finite")
    if abs(delta) > tol:
        raise AssertionError(
            f"row-root EV {reconstructed_value:.17g} != certified "
            f"{certified_value:.17g}; delta {delta:.17g} exceeds {tol:g} chips"
        )
    return delta


def main() -> None:
    for version in range(1, 5):
        path = RESULTS / f"solver-profile-rows-plo4-v{version}.json"
        report = json.loads(path.read_text(encoding="utf-8"))
        for profile in report["profiles"]:
            root = next(node for node in profile["nodes"] if node["node"] == 0)
            acting_seat = int(root["player"])
            certified = certified_root_value(profile, acting_seat)
            reconstructed = root_row_value(root)
            delta = assert_root_consistent(reconstructed, certified)
            print(
                f"v{version}\t{profile['profile_id']}\tseat={acting_seat}"
                f"\tcertified={certified:.12g}"
                f"\treconstructed={reconstructed:.12g}"
                f"\tdelta={delta:.12g}"
            )


if __name__ == "__main__":
    main()
