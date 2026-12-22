#!/usr/bin/env python3
"""Certify complete target PLO4 policies built by context transfer (#555).

This offline research adapter extends the local solver-profile transfer work.
For each declared source-profile to target-profile experiment it:

1. solves and exactly certifies the source and target solver profiles with
   `pe-plo4-lane-a` and `pe-plo4-certify`;
2. derives deterministic made-category action rules from selected source
   decision nodes and maps them through explicit, hash-bound node-type action
   mappings to every row of every target decision node;
3. rejects the experiment as unsupported when any target made category has no
   source rule, with no hidden fallback;
4. otherwise writes one complete `pe-plo4-frozen-strategy/v1` target policy,
   validates its canonical hash and certifies it independently with
   `pe-plo4-certify` on the exact target tree and ranges;
5. reports paired NashConv, exploitability and best-response gaps versus the
   target solver profile.

It adds no solver engine, runtime dependency or population claim.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import tempfile
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import solver_profile_rows as rows_export
from cross_context_transfer import canonical_action_mapping_hash
from policy_artifacts import persist_policy_artifacts
from solver_policy_certification import apply_fitted_policy
from solver_profiles import (
    LEGACY_TREE_FAMILY,
    SolverProfileError,
    _certify_command,
    _lane_command,
    _require,
    _run_json,
    validate_certificate,
    validate_fixture,
    validate_lane_report,
    validate_manifest,
    validate_profile_payload,
)

PLAN_SCHEMA = "pe-strategy-generalization-complete-policy-transfer-plan/v1"
REPORT_SCHEMA = "pe-strategy-generalization-complete-policy-transfer/v1"
REQUIRED_FEATURE = "made_hand_score"
DEFAULT_TIMEOUT_SECONDS = 120
_PLAN_FIELDS = {"schema", "allowed_features", "experiments"}
_EXPERIMENT_FIELDS = {
    "experiment_id", "source_fixture", "source_profile",
    "target_fixture", "target_profile", "node_type_mappings",
}
_MAPPING_FIELDS = {
    "mapping_id", "source_action_ids", "target_action_ids",
    "action_mapping", "action_mapping_hash", "source_node_by_seat",
}


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _require_sha256(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value.startswith("sha256:") and
             len(value) == 71 and
             all(char in "0123456789abcdef" for char in value[7:]),
             f"{label} must be sha256: followed by 64 lowercase hex characters")
    return value


def _require_relative_path(value: Any, label: str) -> str:
    _require(isinstance(value, str) and value.strip() and
             not Path(value).is_absolute() and ".." not in Path(value).parts,
             f"{label} must be a relative path without ..")
    return value


def _validate_action_ids(value: Any, label: str) -> list[str]:
    _require(isinstance(value, list) and value and
             all(isinstance(item, str) and item.strip() for item in value) and
             len(value) == len(set(value)),
             f"{label} must be a non-empty list of unique action identifiers")
    return list(value)


def validate_complete_transfer_plan(plan: Any) -> dict[str, Any]:
    """Validate the complete-policy transfer plan before any tool runs."""
    _require(isinstance(plan, dict) and set(plan) == _PLAN_FIELDS,
             "complete transfer plan has missing or unsupported fields")
    _require(plan.get("schema") == PLAN_SCHEMA,
             f"complete transfer plan schema must be {PLAN_SCHEMA}")
    allowed = plan.get("allowed_features")
    _require(isinstance(allowed, list) and allowed and
             all(isinstance(item, str) and item.strip() for item in allowed) and
             len(allowed) == len(set(allowed)),
             "allowed_features must contain unique non-empty strings")
    _require(REQUIRED_FEATURE in allowed,
             f"allowed_features must include {REQUIRED_FEATURE}")
    raw_experiments = plan.get("experiments")
    _require(isinstance(raw_experiments, list) and raw_experiments,
             "experiments must be a non-empty list")
    experiments: list[dict[str, Any]] = []
    seen_experiments: set[str] = set()
    for index, experiment in enumerate(raw_experiments):
        label = f"experiments[{index}]"
        _require(isinstance(experiment, dict) and
                 set(experiment) == _EXPERIMENT_FIELDS,
                 f"{label} has missing or unsupported fields")
        experiment_id = experiment.get("experiment_id")
        _require(isinstance(experiment_id, str) and experiment_id.strip(),
                 f"{label}.experiment_id must be a non-empty string")
        _require(experiment_id not in seen_experiments,
                 "experiment_id values must be unique")
        seen_experiments.add(experiment_id)
        source_fixture = _require_relative_path(
            experiment.get("source_fixture"), f"{label}.source_fixture"
        )
        target_fixture = _require_relative_path(
            experiment.get("target_fixture"), f"{label}.target_fixture"
        )
        source_profile = experiment.get("source_profile")
        target_profile = experiment.get("target_profile")
        _require(isinstance(source_profile, str) and source_profile.strip() and
                 isinstance(target_profile, str) and target_profile.strip(),
                 f"{label} profile identifiers must be non-empty strings")
        _require((source_fixture, source_profile) !=
                 (target_fixture, target_profile),
                 f"{label} must use distinct source and target profiles")
        raw_mappings = experiment.get("node_type_mappings")
        _require(isinstance(raw_mappings, list) and raw_mappings,
                 f"{label}.node_type_mappings must be a non-empty list")
        mappings: list[dict[str, Any]] = []
        seen_signatures: set[tuple[str, ...]] = set()
        seen_mapping_ids: set[str] = set()
        for mapping_index, raw in enumerate(raw_mappings):
            mapping_label = f"{label}.node_type_mappings[{mapping_index}]"
            _require(isinstance(raw, dict) and set(raw) == _MAPPING_FIELDS,
                     f"{mapping_label} has missing or unsupported fields")
            mapping_id = raw.get("mapping_id")
            _require(isinstance(mapping_id, str) and mapping_id.strip(),
                     f"{mapping_label}.mapping_id must be a non-empty string")
            _require(mapping_id not in seen_mapping_ids,
                     f"{label} repeats a mapping_id")
            seen_mapping_ids.add(mapping_id)
            source_actions = _validate_action_ids(
                raw.get("source_action_ids"),
                f"{mapping_label}.source_action_ids",
            )
            target_actions = _validate_action_ids(
                raw.get("target_action_ids"),
                f"{mapping_label}.target_action_ids",
            )
            signature = tuple(target_actions)
            _require(signature not in seen_signatures,
                     f"{label} repeats a target action signature")
            seen_signatures.add(signature)
            raw_mapping = raw.get("action_mapping")
            _require(isinstance(raw_mapping, dict) and raw_mapping,
                     f"{mapping_label}.action_mapping must be a non-empty object")
            canonical: dict[str, int] = {}
            for source_text, target_action in raw_mapping.items():
                _require(isinstance(source_text, str) and
                         source_text.isdigit() and
                         (source_text == "0" or not source_text.startswith("0")),
                         f"{mapping_label}.action_mapping keys must be decimal "
                         "action IDs")
                _require(_is_int(target_action) and target_action >= 0,
                         f"{mapping_label}.action_mapping values must be "
                         "nonnegative integers")
                canonical[source_text] = target_action
            _require(set(canonical) ==
                     {str(action) for action in range(len(source_actions))},
                     f"{mapping_label}.action_mapping must map every source "
                     "legal action exactly once")
            _require(all(value in range(len(target_actions))
                         for value in canonical.values()),
                     f"{mapping_label}.action_mapping maps to an illegal target "
                     "action")
            declared_hash = _require_sha256(
                raw.get("action_mapping_hash"),
                f"{mapping_label}.action_mapping_hash",
            )
            _require(declared_hash == canonical_action_mapping_hash(canonical),
                     f"{mapping_label}.action_mapping_hash does not match the "
                     "declared action_mapping")
            seat_nodes = raw.get("source_node_by_seat")
            _require(isinstance(seat_nodes, dict) and
                     set(seat_nodes) == {"0", "1"} and
                     all(_is_int(value) and value >= 0
                         for value in seat_nodes.values()),
                     f"{mapping_label}.source_node_by_seat must map seats 0 and "
                     "1 to nonnegative node IDs")
            mappings.append({
                "mapping_id": mapping_id,
                "source_action_ids": source_actions,
                "target_action_ids": target_actions,
                "action_mapping": canonical,
                "action_mapping_hash": declared_hash,
                "source_node_by_seat": {
                    seat: int(node_id)
                    for seat, node_id in seat_nodes.items()
                },
            })
        experiments.append({
            "experiment_id": experiment_id,
            "source_fixture": source_fixture,
            "source_profile": source_profile,
            "target_fixture": target_fixture,
            "target_profile": target_profile,
            "node_type_mappings": mappings,
        })
    return {
        "allowed_features": list(allowed),
        "experiments": experiments,
    }


def _profile_spec(fixture: dict[str, Any], profile_id: str,
                  label: str) -> dict[str, Any]:
    for spec in fixture["profiles"]:
        if spec["profile_id"] == profile_id:
            return spec
    raise SolverProfileError(f"{label} profile {profile_id} not found in fixture")


def build_category_action_map(node: dict[str, Any]) -> dict[int, int]:
    """Derive lowest-index argmax action per made category from source rows."""
    action_count = node.get("action_count")
    _require(_is_int(action_count) and action_count >= 2,
             "source node must have at least two actions")
    actions = list(range(action_count))
    by_category: dict[int, dict[int, float]] = {}
    for row in node.get("rows", []):
        category = row.get("made_category")
        _require(_is_int(category) and 0 <= category <= 8,
                 "source row has an invalid made_category")
        reach = row.get("reach_weight")
        action_ev = row.get("conditional_action_ev")
        _require(_is_finite_number(reach) and float(reach) >= 0.0,
                 "source row has an invalid reach_weight")
        _require(isinstance(action_ev, list) and len(action_ev) == action_count and
                 all(_is_finite_number(value) for value in action_ev),
                 "source row has invalid conditional EVs")
        totals = by_category.setdefault(
            int(category), {action: 0.0 for action in actions}
        )
        for action in actions:
            totals[action] += float(reach) * float(action_ev[action])
    _require(by_category, "source node has no rows for candidate generation")
    return {
        category: max(actions, key=lambda action: (
            totals[action], -action
        ))
        for category, totals in sorted(by_category.items())
    }


def _solve_profile(
    *,
    lane_a: Path,
    certify: Path,
    spec: dict[str, Any],
    temporary: Path,
    prefix: str,
    timeout: int,
) -> dict[str, Any]:
    manifest_path = temporary / f"{prefix}-manifest.json"
    profile_path = temporary / f"{prefix}-profile.json"
    lane = validate_lane_report(
        _run_json(
            _lane_command(lane_a, spec, manifest_path, profile_path),
            timeout, f"lane-a profile {spec['profile_id']}",
        ),
        spec,
    )
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        profile_document = json.loads(profile_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise SolverProfileError(
            f"cannot read solver artifacts for {spec['profile_id']}: {error}"
        ) from error
    manifest_summary = validate_manifest(manifest, lane, spec)
    profile_summary = validate_profile_payload(
        profile_document, manifest_summary, spec
    )
    certificate = validate_certificate(
        _run_json(
            _certify_command(certify, manifest_path, profile_path, spec),
            timeout, f"certify source profile {spec['profile_id']}",
        ),
        expected_tree_hash=manifest_summary["hash"],
        expected_strategy_hash=profile_summary["strategy_hash"],
        expected_range_hashes=lane["range_hashes"],
        board=spec["board"],
        label=f"source certificate {spec['profile_id']}",
    )
    _require(lane["metrics"]["nash_conv"] >= -1e-9,
             f"invalid NashConv for profile {spec['profile_id']}")
    board_cards = rows_export._board_cards_from_text(spec["board"])
    ranges = [
        rows_export.parse_weighted_range(spec["range0"], f"{spec['profile_id']}.range0"),
        rows_export.parse_weighted_range(spec["range1"], f"{spec['profile_id']}.range1"),
    ]
    reach = rows_export._forward_reach(manifest, profile_document, ranges)
    decision_nodes = sorted(
        (node for node in manifest["nodes"] if not node.get("terminal")),
        key=lambda node: int(node["id"]),
    )
    nodes: dict[int, dict[str, Any]] = {}
    for node in decision_nodes:
        node_id = int(node["id"])
        exported = rows_export.export_decision_rows(
            manifest=manifest,
            spec=spec,
            profile_document=profile_document,
            board_cards=board_cards,
            ranges=ranges,
            node_id=node_id,
            reach=reach,
        )
        action_ids = [action["id"] for action in node["actions"]]
        nodes[node_id] = {
            "node": node_id,
            "path": node["path"],
            "player": int(node["player"]),
            "action_ids": action_ids,
            "action_count": len(action_ids),
            "rows": exported["rows"],
        }
    return {
        "manifest": manifest,
        "manifest_path": manifest_path,
        "manifest_summary": manifest_summary,
        "profile_document": profile_document,
        "profile_summary": profile_summary,
        "certificate": certificate,
        "lane": lane,
        "nodes": nodes,
    }


def _profile_reference(
    *,
    fixture_path: str,
    spec: dict[str, Any],
    tree_family: str,
    solved: dict[str, Any],
) -> dict[str, Any]:
    return {
        "fixture": fixture_path,
        "profile_id": spec["profile_id"],
        "board": spec["board"],
        "tree_family": tree_family,
        "tree_hash": solved["manifest_summary"]["hash"],
        "strategy_hash": solved["profile_summary"]["strategy_hash"],
        "certificate_nashconv_chips": solved["certificate"]["nashconv_chips"],
        "ranges": solved["manifest_summary"]["ranges"],
    }


def evaluate_complete_policy_transfer(
    plan: Any,
    plan_dir: Path,
    lane_a: Path,
    certify: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    policy_artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Build and certify complete transferred target profiles (or reject)."""
    parsed = validate_complete_transfer_plan(plan)
    plan_dir = Path(plan_dir).resolve()
    lane_a = Path(lane_a)
    certify = Path(certify)
    _require(lane_a.is_file(), f"lane-a executable not found: {lane_a}")
    _require(certify.is_file(), f"certify executable not found: {certify}")
    fixture_cache: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {}
    experiment_reports: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="pe555-complete-transfer-") as directory:
        temporary = Path(directory)
        for index, experiment in enumerate(parsed["experiments"]):
            experiment_id = experiment["experiment_id"]
            fixture_info: list[dict[str, Any]] = []
            for role in ("source", "target"):
                relative = experiment[f"{role}_fixture"]
                if relative not in fixture_cache:
                    fixture_path = (plan_dir / relative).resolve()
                    _require(fixture_path.is_file(),
                             f"fixture file not found: {fixture_path}")
                    raw_fixture = json.loads(
                        fixture_path.read_text(encoding="utf-8")
                    )
                    fixture_cache[relative] = (
                        validate_fixture(raw_fixture), raw_fixture
                    )
                fixture_info.append(fixture_cache[relative][0])
            source_fixture, target_fixture = fixture_info
            source_spec = _profile_spec(
                source_fixture, experiment["source_profile"],
                f"{experiment_id} source",
            )
            target_spec = _profile_spec(
                target_fixture, experiment["target_profile"],
                f"{experiment_id} target",
            )
            prefix = f"experiment-{index}"
            source_solved = _solve_profile(
                lane_a=lane_a, certify=certify, spec=source_spec,
                temporary=temporary, prefix=f"{prefix}-source",
                timeout=timeout,
            )
            target_solved = _solve_profile(
                lane_a=lane_a, certify=certify, spec=target_spec,
                temporary=temporary, prefix=f"{prefix}-target",
                timeout=timeout,
            )
            mappings_by_signature = {
                tuple(mapping["target_action_ids"]): mapping
                for mapping in experiment["node_type_mappings"]
            }
            node_reports: list[dict[str, Any]] = []
            node_probabilities: dict[int, list[list[float]]] = {}
            all_uncovered_categories: set[int] = set()
            total_uncovered_rows = 0
            total_changed = 0
            total_columns = 0
            source_decision_rows = {
                int(row["node"]): row
                for row in target_solved["profile_document"]["decisions"]
            }
            for node_id, target_node in sorted(target_solved["nodes"].items()):
                signature = tuple(target_node["action_ids"])
                mapping = mappings_by_signature.get(signature)
                _require(mapping is not None,
                         f"{experiment_id} target node {node_id} has no declared "
                         "node-type action mapping")
                seat = str(target_node["player"])
                source_node_id = mapping["source_node_by_seat"][seat]
                source_node = source_solved["nodes"].get(source_node_id)
                _require(source_node is not None,
                         f"{experiment_id} source node {source_node_id} not found")
                _require(source_node["player"] == target_node["player"],
                         f"{experiment_id} node {node_id} source and target "
                         "acting seats differ")
                _require(source_node["action_ids"] ==
                         mapping["source_action_ids"],
                         f"{experiment_id} node {node_id} source action IDs "
                         "differ from the declared mapping")
                category_actions = build_category_action_map(source_node)
                category_rules = []
                for category, source_action in sorted(category_actions.items()):
                    target_action = mapping["action_mapping"][str(source_action)]
                    _require(0 <= target_action < target_node["action_count"],
                             f"{experiment_id} node {node_id} mapping selects an "
                             "illegal target action")
                    category_rules.append({
                        "made_category": category,
                        "source_action": source_action,
                        "target_action": target_action,
                    })
                width = len(target_node["rows"])
                matrix = [
                    [0.0] * width for _ in range(target_node["action_count"])
                ]
                uncovered_categories: set[int] = set()
                uncovered_rows = 0
                for combo, row in enumerate(target_node["rows"]):
                    category = int(row["made_category"])
                    if category not in category_actions:
                        uncovered_categories.add(category)
                        uncovered_rows += 1
                        continue
                    target_action = mapping["action_mapping"][
                        str(category_actions[category])
                    ]
                    _require(0 <= target_action < target_node["action_count"],
                             f"{experiment_id} node {node_id} selects an illegal "
                             "target action")
                    matrix[target_action][combo] = 1.0
                changed = 0
                source_row = source_decision_rows[node_id]
                if not uncovered_categories:
                    source_probs = source_row["probabilities"]
                    for combo in range(width):
                        source_vector = [
                            float(source_probs[action][combo])
                            for action in range(target_node["action_count"])
                        ]
                        target_vector = [
                            matrix[action][combo]
                            for action in range(target_node["action_count"])
                        ]
                        if any(abs(a - b) > 1e-12
                               for a, b in zip(source_vector, target_vector)):
                            changed += 1
                    node_probabilities[node_id] = matrix
                all_uncovered_categories.update(uncovered_categories)
                total_uncovered_rows += uncovered_rows
                total_changed += changed
                total_columns += width
                node_reports.append({
                    "node": node_id,
                    "path": target_node["path"],
                    "player": target_node["player"],
                    "action_ids": target_node["action_ids"],
                    "source_node": source_node_id,
                    "mapping_id": mapping["mapping_id"],
                    "action_mapping": dict(mapping["action_mapping"]),
                    "action_mapping_hash": mapping["action_mapping_hash"],
                    "category_rules": category_rules,
                    "row_count": width,
                    "uncovered_categories": sorted(uncovered_categories),
                    "uncovered_rows": uncovered_rows,
                    "changed_combo_columns": changed,
                })
            common = {
                "experiment_id": experiment_id,
                "source_profile": _profile_reference(
                    fixture_path=experiment["source_fixture"],
                    spec=source_spec,
                    tree_family=source_fixture["tree_family"],
                    solved=source_solved,
                ),
                "target_profile": {
                    **_profile_reference(
                        fixture_path=experiment["target_fixture"],
                        spec=target_spec,
                        tree_family=target_fixture["tree_family"],
                        solved=target_solved,
                    ),
                    "policy": "solver_average_policy",
                    "certificate": target_solved["certificate"],
                    "tree": {
                        "schema": target_solved["manifest_summary"]["schema"],
                        "hash": target_solved["manifest_summary"]["hash"],
                        "family": target_fixture["tree_family"],
                        "nodes": target_solved["manifest_summary"]["nodes"],
                        "decisions": target_solved["manifest_summary"]["decisions"],
                        "terminals": target_solved["manifest_summary"]["terminals"],
                        "max_actions": target_solved["manifest_summary"]["max_actions"],
                        "bet_fractions": target_solved["manifest_summary"]["bet_fractions"],
                        "raise_fractions": target_solved["manifest_summary"]["raise_fractions"],
                        "min_raise": target_solved["manifest_summary"]["min_raise"],
                        "pot_limit": True,
                        "distinct_from_legacy_fold_call": (
                            target_fixture["tree_family"] != LEGACY_TREE_FAMILY
                        ),
                    },
                    "ranges": target_solved["manifest_summary"]["ranges"],
                },
                "tree_family": target_fixture["tree_family"],
                "legacy_tree_family": LEGACY_TREE_FAMILY,
                "distinct_from_legacy_tree_family": (
                    target_fixture["tree_family"] != LEGACY_TREE_FAMILY
                ),
                "total_combo_columns": total_columns,
                "changed_combo_columns": total_changed,
                "nodes": node_reports,
            }
            if all_uncovered_categories:
                experiment_reports.append({
                    **common,
                    "status": "unsupported",
                    "unsupported_reason": "uncovered_target_made_categories",
                    "uncovered_categories": sorted(all_uncovered_categories),
                    "uncovered_rows": total_uncovered_rows,
                    "transferred_profile": None,
                    "paired_delta_transferred_minus_source": None,
                })
                continue
            transferred_document = apply_fitted_policy(
                target_solved["profile_document"], node_probabilities
            )
            transferred_summary = validate_profile_payload(
                transferred_document,
                target_solved["manifest_summary"],
                target_spec,
            )
            artifact_index = None
            transferred_path = temporary / f"{prefix}-transferred-profile.json"
            rows_export._write_lf(
                transferred_path,
                json.dumps(transferred_document, indent=2, sort_keys=True) + "\n",
            )
            transferred_certificate = validate_certificate(
                _run_json(
                    _certify_command(
                        certify, target_solved["manifest_path"],
                        transferred_path, target_spec,
                    ),
                    timeout, f"certify transferred profile {experiment_id}",
                ),
                expected_tree_hash=target_solved["manifest_summary"]["hash"],
                expected_strategy_hash=transferred_summary["strategy_hash"],
                expected_range_hashes=target_solved["lane"]["range_hashes"],
                board=target_spec["board"],
                label=f"transferred certificate {experiment_id}",
            )
            if policy_artifact_dir is not None:
                artifact_index = persist_policy_artifacts(
                    Path(policy_artifact_dir),
                    experiment_id,
                    manifest=target_solved["manifest"],
                    profiles={
                        "target_solver": target_solved["profile_document"],
                        "certified_transfer": transferred_document,
                    },
                )
            source_certificate = target_solved["certificate"]
            delta_nash = (
                transferred_certificate["nashconv_chips"] -
                source_certificate["nashconv_chips"]
            )
            delta_exploitability = (
                transferred_certificate["exploitability_chips"] -
                source_certificate["exploitability_chips"]
            )
            direction = (
                "worse" if delta_nash > 0.0
                else ("better" if delta_nash < 0.0 else "tied")
            )
            experiment_reports.append({
                **common,
                "status": "supported",
                "unsupported_reason": None,
                "uncovered_categories": [],
                "uncovered_rows": 0,
                "transferred_profile": {
                    "policy": "transferred_made_category_argmax_v1",
                    "strategy_hash": transferred_summary["strategy_hash"],
                    "averaging": transferred_summary["averaging"],
                    "quantization": transferred_summary["quantization"],
                    "combo_width": transferred_summary["combo_width"],
                    "certificate": transferred_certificate,
                    "decision_nodes": len(node_reports),
                    "total_rows": total_columns,
                    "changed_combo_columns": total_changed,
                    "total_combo_columns": total_columns,
                    "source_policy_equal": total_changed == 0,
                },
                "policy_artifact_index": artifact_index,
                "paired_delta_transferred_minus_source": {
                    "nash_conv_chips": delta_nash,
                    "exploitability_chips": delta_exploitability,
                    "br_gap_chips": [
                        transferred_certificate["br_gap_chips"][player] -
                        source_certificate["br_gap_chips"][player]
                        for player in range(2)
                    ],
                    "direction": direction,
                },
            })
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; source and target solver profiles solved and "
                    "certified by pe-plo4-lane-a/pe-plo4-certify, source "
                    "made-category argmax rules mapped explicitly to complete "
                    "target policies, and transferred policies certified "
                    "independently by pe-plo4-certify on exact target trees",
        "plan_schema": PLAN_SCHEMA,
        "experiments": experiment_reports,
        "summary": summarize_complete_policy_transfer(experiment_reports),
        "limitations": [
            "Finite declared source/target profiles only; no population or global equilibrium claim.",
            "Transferred policies use only made-category argmax rules from selected source nodes with explicit node-type action mappings; semantic equivalence is a declared assumption.",
            "Uncovered target made categories make the experiment unsupported; no hidden source-policy or default-action fallback is used.",
            "Exact certification measures exploitability on the declared target tree and ranges only, not general out-of-domain poker quality.",
        ],
        "runtime_dependencies_added": [],
    }


def _summarize(values: list[float]) -> dict[str, float]:
    return {
        "minimum": min(values),
        "maximum": max(values),
        "mean": sum(values) / len(values),
    }


def summarize_complete_policy_transfer(
    experiments: list[dict[str, Any]],
) -> dict[str, Any]:
    """Summarize supported certifications and explicit unsupported results."""
    _require(isinstance(experiments, list) and experiments,
             "at least one complete-policy experiment is required")
    supported = [item for item in experiments if item["status"] == "supported"]
    unsupported = [item for item in experiments if item["status"] == "unsupported"]
    summary: dict[str, Any] = {
        "experiment_count": len(experiments),
        "supported_count": len(supported),
        "unsupported_count": len(unsupported),
        "certified_transferred_profile_count": len(supported),
        "source_fixture_count": len({
            item["source_profile"]["fixture"] for item in experiments
        }),
        "target_fixture_count": len({
            item["target_profile"]["fixture"] for item in experiments
        }),
        "source_profile_ids": sorted({
            item["source_profile"]["profile_id"] for item in experiments
        }),
        "target_profile_ids": sorted({
            item["target_profile"]["profile_id"] for item in experiments
        }),
        "unsupported_experiments": [
            {
                "experiment_id": item["experiment_id"],
                "reason": item["unsupported_reason"],
                "uncovered_categories": item["uncovered_categories"],
                "uncovered_rows": item["uncovered_rows"],
            }
            for item in unsupported
        ],
        "all_experiment_rows_covered": all(
            item["uncovered_rows"] == 0 for item in experiments
        ),
        "uncertainty": (
            "descriptive counts and min/max/mean across the declared finite "
            "experiments; not a confidence interval or population estimate"
        ),
    }
    if supported:
        transferred_nash = [
            float(item["transferred_profile"]["certificate"]["nashconv_chips"])
            for item in supported
        ]
        source_nash = [
            float(item["target_profile"]["certificate"]["nashconv_chips"])
            for item in supported
        ]
        deltas = [
            float(item["paired_delta_transferred_minus_source"]
                  ["nash_conv_chips"])
            for item in supported
        ]
        summary.update({
            "transferred_nash_conv_chips": _summarize(transferred_nash),
            "target_source_nash_conv_chips": _summarize(source_nash),
            "paired_delta_transferred_minus_source_nash_conv_chips":
                _summarize(deltas),
            "profiles_where_transferred_is_worse": sum(
                1 for delta in deltas if delta > 0.0
            ),
            "profiles_where_transferred_is_better": sum(
                1 for delta in deltas if delta < 0.0
            ),
            "profiles_where_transferred_is_tied": sum(
                1 for delta in deltas if delta == 0.0
            ),
            "all_supported_rows_covered": all(
                item["uncovered_rows"] == 0 for item in supported
            ),
            "changed_combo_columns": sum(
                item["changed_combo_columns"] for item in supported
            ),
            "total_combo_columns": sum(
                item["total_combo_columns"] for item in supported
            ),
        })
    else:
        summary.update({
            "transferred_nash_conv_chips": None,
            "target_source_nash_conv_chips": None,
            "paired_delta_transferred_minus_source_nash_conv_chips": None,
            "profiles_where_transferred_is_worse": 0,
            "profiles_where_transferred_is_better": 0,
            "profiles_where_transferred_is_tied": 0,
            "all_supported_rows_covered": False,
            "changed_combo_columns": 0,
            "total_combo_columns": 0,
        })
    return summary


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path)
    parser.add_argument("--lane-a", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--policy-artifact-dir", type=Path,
        help="opt-in directory for hash-indexed complete target/transfer policy documents",
    )
    args = parser.parse_args(argv)
    try:
        plan_path = args.plan.resolve()
        plan = json.loads(plan_path.read_text(encoding="utf-8"))
        report = evaluate_complete_policy_transfer(
            plan, plan_path.parent, args.lane_a, args.certify,
            timeout=args.timeout,
            policy_artifact_dir=args.policy_artifact_dir,
        )
        encoded = json.dumps(
            report, indent=2, sort_keys=True, allow_nan=False
        ) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (SolverProfileError, OSError, UnicodeError,
            json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"strategy-complete-policy-transfer: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
