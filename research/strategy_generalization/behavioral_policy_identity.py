"""Versioned identities for joint and seat-scoped frozen policies.

This module describes policy behavior from persisted solver profile rows. It is
offline research infrastructure; it does not infer equivalence from root EV.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections import defaultdict
from collections.abc import Mapping, Sequence
from typing import Any

SCHEMA = "pe-seat-policy-behavior/v1"


def _canonical_hash(payload: Any) -> str:
    raw = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(raw.encode("ascii")).hexdigest()


def _context(profile: Mapping[str, Any]) -> dict[str, Any]:
    """Return context that gives policy rows their game meaning."""
    required = ("board", "tree_hash", "range_hashes", "combo_width")
    missing = [field for field in required if field not in profile]
    if missing:
        raise ValueError(f"policy identity is missing context fields: {missing}")
    return {
        "game": profile.get("game", "plo4"),
        "variant": profile.get("variant", "PLO4"),
        "board": profile["board"],
        "tree_hash": profile["tree_hash"],
        "range_hashes": profile["range_hashes"],
        "combo_width": int(profile["combo_width"]),
    }


def _row_payload(
    row: Mapping[str, Any], combo_indices: Sequence[int]
) -> dict[str, Any]:
    actions = row.get("action_ids")
    probs = row.get("probabilities")
    if (
        not isinstance(actions, list)
        or not actions
        or not isinstance(probs, list)
        or len(probs) != len(actions)
        or not all(isinstance(vector, list) for vector in probs)
    ):
        raise ValueError("decision action/probability shape is invalid")
    width = len(probs[0])
    if any(len(vector) != width for vector in probs):
        raise ValueError("decision action/probability shape is invalid")
    if any(combo < 0 or combo >= width for combo in combo_indices):
        raise ValueError("combo index is outside the policy width")
    normalized = []
    for combo in combo_indices:
        values = [float(vector[combo]) for vector in probs]
        if not all(math.isfinite(x) and 0.0 <= x <= 1.0 for x in values):
            raise ValueError("policy probabilities must be finite and in [0, 1]")
        if abs(sum(values) - 1.0) > 1e-9:
            raise ValueError("policy action probabilities must sum to one")
        normalized.append([x.hex() for x in values])
    return {
        "node": int(row["node"]),
        "path": row.get("path"),
        "history": row.get("history", row.get("path")),
        "actions": actions,
        "combos": list(combo_indices),
        "probabilities": normalized,
    }


def joint_policy_identity(profile: Mapping[str, Any]) -> str:
    """Hash the complete persisted policy artifact identity."""
    return str(profile.get("strategy_hash") or _canonical_hash(profile))


def seat_policy_identity(profile: Mapping[str, Any], seat: int) -> str:
    """Hash all structural behavior controlled by one acting seat."""
    if seat not in (0, 1):
        raise ValueError("acting seat must be 0 or 1")
    width = int(profile["combo_width"])
    rows = [row for row in profile["decisions"] if int(row["player"]) == seat]
    rows.sort(key=lambda row: (int(row["node"]), str(row.get("path", ""))))
    payload = {
        "schema": SCHEMA,
        "context": _context(profile),
        "seat": seat,
        "decisions": [_row_payload(row, list(range(width))) for row in rows],
    }
    return _canonical_hash(payload)


def supported_behavior_identity(
    profile: Mapping[str, Any],
    seat: int,
    reach_by_node: Mapping[int, Sequence[float]],
) -> str:
    """Hash behavior only on combos with positive declared node reach.

    Reach is part of the scope identity, so two equal policies under different
    support distributions are not silently reported as the same experiment.
    """
    if seat not in (0, 1):
        raise ValueError("acting seat must be 0 or 1")
    rows = []
    width = int(profile["combo_width"])
    for row in profile["decisions"]:
        if int(row["player"]) != seat:
            continue
        node = int(row["node"])
        if node not in reach_by_node:
            raise ValueError(f"reach is missing decision node {node}")
        reach = [float(value) for value in reach_by_node[node]]
        if len(reach) != width or not all(math.isfinite(x) and x >= 0.0 for x in reach):
            raise ValueError(f"reach vector for node {node} is invalid")
        supported = [i for i, value in enumerate(reach) if value > 0.0]
        rows.append(
            {
                "reach_hex": [reach[i].hex() for i in supported],
                **_row_payload(row, supported),
            }
        )
    rows.sort(key=lambda row: (row["node"], str(row["path"])))
    return _canonical_hash(
        {
            "schema": SCHEMA,
            "scope": "declared-positive-reach/v1",
            "context": _context(profile),
            "seat": seat,
            "decisions": rows,
        }
    )


def duplicate_groups(identities: Mapping[str, str]) -> list[list[str]]:
    """Return duplicate logical IDs without discarding provenance."""
    groups: dict[str, list[str]] = defaultdict(list)
    for model_id, identity in identities.items():
        groups[identity].append(model_id)
    return sorted([sorted(ids) for ids in groups.values() if len(ids) > 1])


def weighting_summary(
    values: Mapping[str, float],
    identities: Mapping[str, str],
    prior: Mapping[str, float] | None = None,
) -> dict[str, Any]:
    """Summarize declared-ID and distinct-behavior means with explicit weights."""
    if set(values) != set(identities):
        raise ValueError("values and behavior identities must name the same models")
    if not values:
        raise ValueError("at least one supported model is required")
    if any(not math.isfinite(float(value)) for value in values.values()):
        raise ValueError("economic values must be finite")
    if prior is None:
        weights = {model: 1.0 / len(values) for model in values}
        prior_kind = "uniform_declared_model_ids"
    else:
        if set(prior) != set(values) or any(
            not math.isfinite(float(w)) or w < 0 for w in prior.values()
        ):
            raise ValueError(
                "prior must provide finite nonnegative weights for each model"
            )
        total = sum(float(w) for w in prior.values())
        if total <= 0.0:
            raise ValueError("prior must have positive total weight")
        if not math.isfinite(total):
            # Dividing by an overflowed total would silently zero every weight.
            raise ValueError("prior must have a finite total weight")
        weights = {model: float(prior[model]) / total for model in values}
        prior_kind = "declared_model_prior"
    behavior_weights: dict[str, float] = defaultdict(float)
    behavior_values: dict[str, list[tuple[float, float]]] = defaultdict(list)
    for model, weight in weights.items():
        behavior = identities[model]
        behavior_weights[behavior] += weight
        behavior_values[behavior].append((weight, float(values[model])))
    if prior is None:
        distinct_weights = {
            key: 1.0 / len(behavior_weights) for key in behavior_weights
        }
        behavior_value = {
            key: sum(value for _weight, value in items) / len(items)
            for key, items in behavior_values.items()
        }
    else:
        distinct_weights = dict(behavior_weights)
        # A behavior group the prior excludes has no conditional value; its
        # distinct weight is zero, so it does not enter the mean.
        behavior_value = {
            key: sum(weight * value for weight, value in items) / behavior_weights[key]
            for key, items in behavior_values.items()
            if behavior_weights[key] > 0.0
        }
    return {
        "declared_model_count": len(values),
        "distinct_behavior_count": len(behavior_weights),
        "duplicate_groups": duplicate_groups(identities),
        "prior_kind": prior_kind,
        "declared_weights": weights,
        "behavior_weights": {
            key: behavior_weights[key] for key in sorted(behavior_weights)
        },
        "declared_weighted_mean": sum(weights[k] * float(values[k]) for k in values),
        "distinct_behavior_mean": sum(
            distinct_weights[k] * behavior_value[k] for k in behavior_value
        ),
        "worst_case": min(float(value) for value in values.values()),
    }
