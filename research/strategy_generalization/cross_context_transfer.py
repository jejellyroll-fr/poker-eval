#!/usr/bin/env python3
"""Evaluate an explicit action-mapped rule on a distinct held-out context.

This is an offline research adapter for issue #555. It reuses the typed
candidate grammar and local metrics, but allows a candidate produced for one
source context to be evaluated on a distinct held-out target context only
through a declared, hash-bound and legal action mapping. The mapping is an
explicit provenance declaration; it does not prove semantic equivalence.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path
from typing import Any

from candidate_replay import (
    CandidateError,
    UnsupportedTransferError,
    evaluate_candidate,
    select_candidate_action,
    validate_candidate,
    verify_candidate_claims,
)

TRANSFER_SCHEMA = "pe-strategy-generalization-transfer/v1"
FIXTURE_SCHEMA = "pe-strategy-generalization-cross-context-fixture/v1"
HELDOUT_REPORT_SCHEMA = "pe-strategy-generalization-heldout-transfer/v1"
REPORT_SCHEMA = "pe-strategy-generalization-cross-context-report/v1"

_TRANSFER_FIELDS = {
    "schema", "mapping_id", "source", "target", "action_mapping",
    "action_mapping_hash",
}
_CONTEXT_FIELDS = {
    "context_sha256", "variant_id", "street", "acting_seat", "seat_count",
    "legal_actions", "board_family", "range_family", "tree_family",
}
_FIXTURE_FIELDS = {
    "schema", "allowed_features", "candidate", "transfer", "source_rows",
    "target_rows",
}
_FAMILY_FIELDS = ("board_family", "range_family", "tree_family")
_COMPATIBILITY_FIELDS = ("variant_id", "street", "acting_seat", "seat_count")


class TransferError(ValueError):
    """Malformed or inconsistent explicit transfer fixture."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise TransferError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _context_digest(value: Any, label: str) -> str:
    _require(isinstance(value, str) and len(value) == 64 and
             all(char in "0123456789abcdef" for char in value),
             f"{label} must be a lowercase SHA-256 digest")
    return value


def _mapping_hash_digest(value: Any) -> str:
    _require(isinstance(value, str) and value.startswith("sha256:") and
             len(value) == 71 and
             all(char in "0123456789abcdef" for char in value[7:]),
             "action_mapping_hash must be sha256: followed by 64 lowercase hex characters")
    return value


def canonical_action_mapping_hash(action_mapping: dict[str, int]) -> str:
    """Return the SHA-256 hash of the canonical declared action mapping."""
    encoded = json.dumps(action_mapping, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return "sha256:" + hashlib.sha256(encoded).hexdigest()


def _validate_context_side(side: Any, label: str) -> dict[str, Any]:
    _require(isinstance(side, dict) and set(side) == _CONTEXT_FIELDS,
             f"transfer {label} has missing or unsupported fields")
    context_sha256 = _context_digest(side.get("context_sha256"),
                                     f"{label}.context_sha256")
    variant_id = side.get("variant_id")
    _require(_is_int(variant_id) and variant_id > 0,
             f"{label}.variant_id must be a positive integer")
    street = side.get("street")
    _require(isinstance(street, str) and street.strip(),
             f"{label}.street must be a non-empty string")
    acting_seat = side.get("acting_seat")
    _require(_is_int(acting_seat) and acting_seat >= 0,
             f"{label}.acting_seat must be a nonnegative integer")
    seat_count = side.get("seat_count")
    _require(_is_int(seat_count) and seat_count >= 2,
             f"{label}.seat_count must be an integer of at least two")
    actions = side.get("legal_actions")
    _require(isinstance(actions, list) and actions and
             all(_is_int(action) and action >= 0 for action in actions) and
             len(actions) == len(set(actions)),
             f"{label}.legal_actions must contain unique nonnegative integers")
    families: dict[str, str] = {}
    for field in _FAMILY_FIELDS:
        value = side.get(field)
        _require(isinstance(value, str) and value.strip(),
                 f"{label}.{field} must be a non-empty string")
        families[field] = value
    return {
        "context_sha256": context_sha256,
        "variant_id": variant_id,
        "street": street,
        "acting_seat": acting_seat,
        "seat_count": seat_count,
        "legal_actions": tuple(sorted(actions)),
        **families,
    }


def validate_transfer_manifest(transfer: Any) -> dict[str, Any]:
    """Validate one explicit source-to-held-out-target action mapping."""
    _require(isinstance(transfer, dict) and set(transfer) == _TRANSFER_FIELDS,
             "transfer manifest has missing or unsupported fields")
    _require(transfer.get("schema") == TRANSFER_SCHEMA,
             f"transfer schema must be {TRANSFER_SCHEMA}")
    mapping_id = transfer.get("mapping_id")
    _require(isinstance(mapping_id, str) and mapping_id.strip(),
             "mapping_id must be a non-empty string")
    source = _validate_context_side(transfer.get("source"), "source")
    target = _validate_context_side(transfer.get("target"), "target")
    _require(source["context_sha256"] != target["context_sha256"],
             "held-out transfer requires distinct source and target contexts")
    for field in _COMPATIBILITY_FIELDS:
        if source[field] != target[field]:
            raise UnsupportedTransferError(
                f"source and target contexts have incompatible {field}"
            )
    changed_families = [field for field in _FAMILY_FIELDS
                        if source[field] != target[field]]
    _require(changed_families,
             "held-out transfer must change at least one declared context family")

    raw_mapping = transfer.get("action_mapping")
    _require(isinstance(raw_mapping, dict),
             "action_mapping must be an object")
    source_actions = set(source["legal_actions"])
    target_actions = set(target["legal_actions"])
    expected_keys = {str(action) for action in source_actions}
    _require(set(raw_mapping) == expected_keys,
             "action_mapping must map every source legal action exactly once")
    mapping: dict[int, int] = {}
    canonical: dict[str, int] = {}
    for key in sorted(raw_mapping):
        target_action = raw_mapping[key]
        _require(_is_int(target_action), "action_mapping values must be integers")
        _require(target_action in target_actions,
                 "action_mapping maps to an illegal target action")
        mapping[int(key)] = target_action
        canonical[key] = target_action
    declared_hash = _mapping_hash_digest(transfer.get("action_mapping_hash"))
    _require(declared_hash == canonical_action_mapping_hash(canonical),
             "action_mapping_hash does not match the declared action_mapping")
    return {
        "mapping_id": mapping_id,
        "source": source,
        "target": target,
        "action_mapping": mapping,
        "action_mapping_hash": declared_hash,
        "changed_families": changed_families,
    }


def _context_summary(side: dict[str, Any]) -> dict[str, Any]:
    return {
        "context_sha256": side["context_sha256"],
        "variant_id": side["variant_id"],
        "street": side["street"],
        "acting_seat": side["acting_seat"],
        "seat_count": side["seat_count"],
        "legal_actions": list(side["legal_actions"]),
        "board_family": side["board_family"],
        "range_family": side["range_family"],
        "tree_family": side["tree_family"],
    }


def evaluate_heldout_transfer(candidate: dict[str, Any], transfer: dict[str, Any],
                              rows: list[dict[str, Any]], *,
                              allowed_features: set[str]) -> dict[str, Any]:
    """Recompute held-out local metrics through an explicit action mapping."""
    manifest = validate_transfer_manifest(transfer)
    source_actions = set(manifest["source"]["legal_actions"])
    target_actions = set(manifest["target"]["legal_actions"])
    model = validate_candidate(
        candidate,
        expected_context_sha256=manifest["source"]["context_sha256"],
        allowed_features=allowed_features,
        legal_actions=source_actions,
    )
    target_context = manifest["target"]["context_sha256"]
    mapping = manifest["action_mapping"]
    _require(isinstance(rows, list) and rows, "rows must be a non-empty list")
    covered_rows = 0
    total_weight = covered_weight = 0.0
    regret_weighted = delta_weighted = tv_weighted = 0.0
    for index, row in enumerate(rows):
        _require(isinstance(row, dict), f"rows[{index}] must be an object")
        row_context = row.get("context_sha256")
        _require(isinstance(row_context, str),
                 f"rows[{index}].context_sha256 must be a string")
        if _context_digest(row_context, f"rows[{index}].context_sha256") != target_context:
            raise UnsupportedTransferError(
                "held-out target row context differs from declared target context"
            )
        weight = row.get("reach_weight")
        _require(_is_finite_number(weight) and weight >= 0.0,
                 f"rows[{index}].reach_weight must be finite and nonnegative")
        total_weight += float(weight)
        row_actions = row.get("legal_actions")
        _require(isinstance(row_actions, list) and
                 all(_is_int(action) for action in row_actions) and
                 len(row_actions) == len(set(row_actions)) and
                 set(row_actions) == target_actions,
                 f"rows[{index}] legal action support differs from held-out target context")
        features = row.get("features")
        _require(isinstance(features, dict), f"rows[{index}].features must be an object")
        selected_source = select_candidate_action(model, features)
        if selected_source is None:
            continue
        selected_target = mapping[selected_source]
        action_ev = row.get("conditional_action_ev")
        source_probabilities = row.get("source_probabilities")
        _require(isinstance(action_ev, dict) and isinstance(source_probabilities, dict),
                 f"rows[{index}] requires source action probabilities and conditional EVs")
        expected_action_keys = {str(action) for action in target_actions}
        _require(set(action_ev) == expected_action_keys and
                 set(source_probabilities) == expected_action_keys,
                 f"rows[{index}] must exactly cover every legal target action")
        raw_ev = [action_ev[str(action)] for action in target_actions]
        raw_source = [source_probabilities[str(action)] for action in target_actions]
        _require(all(_is_finite_number(value) for value in raw_ev + raw_source),
                 f"rows[{index}] action EVs and probabilities must be finite JSON numbers")
        ev = {action: float(action_ev[str(action)]) for action in target_actions}
        source = {action: float(source_probabilities[str(action)])
                  for action in target_actions}
        _require(all(0.0 <= probability <= 1.0 for probability in source.values()) and
                 abs(sum(source.values()) - 1.0) <= 1e-9,
                 f"rows[{index}] source probabilities are invalid")
        candidate_ev = ev[selected_target]
        source_ev = sum(source[action] * ev[action] for action in target_actions)
        best_ev = max(ev.values())
        covered_weight += float(weight)
        regret_weighted += float(weight) * (best_ev - candidate_ev)
        delta_weighted += float(weight) * (candidate_ev - source_ev)
        tv_weighted += float(weight) * (1.0 - source[selected_target])
        covered_rows += 1
    _require(total_weight > 0.0, "held-out rows have no positive reach weight")
    _require(covered_weight > 0.0,
             "candidate abstained on all positive-reach held-out rows")
    computed = {
        "coverage": covered_weight / total_weight,
        "mean_local_regret_when_covered": regret_weighted / covered_weight,
        "signed_ev_delta_vs_source_when_covered": delta_weighted / covered_weight,
        "mean_total_variation_vs_source_when_covered": tv_weighted / covered_weight,
        "mean_transfer_loss_vs_target_baseline_when_covered": -delta_weighted / covered_weight,
    }
    claims = candidate["claims"]
    false_claims, unsupported_claims = verify_candidate_claims(claims, computed)
    return {
        "schema": HELDOUT_REPORT_SCHEMA,
        "candidate": model["name"],
        "mapping_id": manifest["mapping_id"],
        "transfer_kind": "held_out_context",
        "source_context_sha256": manifest["source"]["context_sha256"],
        "target_context_sha256": target_context,
        "changed_families": manifest["changed_families"],
        "source_legal_actions": list(manifest["source"]["legal_actions"]),
        "target_legal_actions": list(manifest["target"]["legal_actions"]),
        "action_mapping": {str(source): target
                           for source, target in sorted(mapping.items())},
        "action_mapping_hash": manifest["action_mapping_hash"],
        "source_claims_sha256": model["submitted_claims_sha256"],
        "claims_checked": sorted(claims),
        "false_claims": false_claims,
        "unsupported_claims": unsupported_claims,
        "claims_verified": bool(claims) and not false_claims and not unsupported_claims,
        "certificate": "none",
        "numerical_claims_trusted": False,
        "independent_best_response": "unsupported",
        "rows": len(rows),
        "covered_rows": covered_rows,
        **computed,
        "baseline_definition": "row source_probabilities on the held-out target context",
        "uncertainty": "not_estimated_for_finite_fixture",
    }


def evaluate_cross_context_fixture(fixture: Any) -> dict[str, Any]:
    """Evaluate one in-domain and one action-mapped held-out context."""
    _require(isinstance(fixture, dict) and set(fixture) == _FIXTURE_FIELDS,
             "fixture has missing or unsupported fields")
    _require(fixture.get("schema") == FIXTURE_SCHEMA,
             f"fixture schema must be {FIXTURE_SCHEMA}")
    allowed = fixture.get("allowed_features")
    _require(isinstance(allowed, list) and allowed and
             all(isinstance(item, str) and item.strip() for item in allowed) and
             len(allowed) == len(set(allowed)),
             "allowed_features must contain unique non-empty strings")
    allowed_features = set(allowed)
    manifest = validate_transfer_manifest(fixture.get("transfer"))
    source_actions = set(manifest["source"]["legal_actions"])
    in_domain = evaluate_candidate(
        fixture.get("candidate"),
        fixture.get("source_rows"),
        expected_context_sha256=manifest["source"]["context_sha256"],
        allowed_features=allowed_features,
        legal_actions=source_actions,
    )
    held_out = evaluate_heldout_transfer(
        fixture.get("candidate"),
        fixture.get("transfer"),
        fixture.get("target_rows"),
        allowed_features=allowed_features,
    )
    degradation = {
        "scope": "descriptive difference between distinct finite fixture "
                 "contexts; not a causal effect or population estimate",
        "local_regret_heldout_minus_in_domain": (
            held_out["mean_local_regret_when_covered"] -
            in_domain["mean_local_regret_when_covered"]
        ),
        "coverage_heldout_minus_in_domain": (
            held_out["coverage"] - in_domain["coverage"]
        ),
        "signed_ev_delta_heldout_minus_in_domain": (
            held_out["signed_ev_delta_vs_source_when_covered"] -
            in_domain["signed_ev_delta_vs_source_when_covered"]
        ),
        "mean_total_variation_heldout_minus_in_domain": (
            held_out["mean_total_variation_vs_source_when_covered"] -
            in_domain["mean_total_variation_vs_source_when_covered"]
        ),
    }
    return {
        "schema": REPORT_SCHEMA,
        "candidate": held_out["candidate"],
        "mapping_id": manifest["mapping_id"],
        "contexts": {
            "source": _context_summary(manifest["source"]),
            "target": _context_summary(manifest["target"]),
            "changed_families": manifest["changed_families"],
        },
        "action_mapping": held_out["action_mapping"],
        "action_mapping_hash": manifest["action_mapping_hash"],
        "in_domain": in_domain,
        "held_out_context": held_out,
        "degradation": degradation,
        "certificate": "none",
        "numerical_claims_trusted": False,
        "independent_best_response": "unsupported",
        "uncertainty": "not_estimated_for_finite_fixture",
        "scope": "finite synthetic context-transfer fixture; explicit action mapping "
                 "is hash-bound but its semantic equivalence is not proven",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        fixture = json.loads(args.fixture.resolve().read_text(encoding="utf-8"))
        report = evaluate_cross_context_fixture(fixture)
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (TransferError, CandidateError, OSError, UnicodeError,
            json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"strategy-cross-context-transfer: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
