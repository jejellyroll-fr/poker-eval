#!/usr/bin/env python3
"""Certify complete fitted PLO4 policies from solver-profile rows (#555).

This offline research adapter builds on `solver_profile_rows.py`. For each
declared solver profile it solves and certifies the source profile, exports
every decision node, fits the C scorecard/mixed-rule pipeline on those rows,
then applies the fitted artifacts to every combo of every decision node to
construct one complete frozen policy. It certifies that fitted policy with
the same exact `pe-plo4-certify` tree and ranges and reports paired NashConv,
exploitability and best-response gaps against the source profile.

The adapter adds no solver engine, runtime dependency or population claim.
A fitted policy that cannot cover every row is rejected instead of using the
source policy as a hidden fallback.
"""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
import sys
import tempfile
from pathlib import Path
from typing import Any

_HERE = Path(__file__).resolve().parent
if str(_HERE) not in sys.path:
    sys.path.insert(0, str(_HERE))

import solver_profile_rows as rows_export
from policy_artifacts import persist_policy_artifacts
from solver_profiles import (
    LEGACY_TREE_FAMILY,
    SolverProfileError,
    _certify_command,
    _lane_command,
    _require,
    _run_json,
    canonical_profile_hash,
    validate_certificate,
    validate_fixture,
    validate_lane_report,
    validate_manifest,
    validate_profile_payload,
)

REPORT_SCHEMA = "pe-strategy-generalization-solver-policy-certification/v1"
DEFAULT_TIMEOUT_SECONDS = 120
PE_HF_DIM_MADE = 1 << 0


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return abs(float(value)) != float("inf") and float(value) == float(value)
    except (OverflowError, ValueError):
        return False


def _require_probability_vector(values: Any, action_count: int,
                                label: str) -> list[float]:
    _require(isinstance(values, list) and len(values) == action_count,
             f"{label} must contain {action_count} action probabilities")
    probabilities = []
    for value in values:
        _require(_is_finite_number(value) and 0.0 <= float(value) <= 1.0,
                 f"{label} contains an invalid probability")
        probabilities.append(float(value))
    _require(abs(sum(probabilities) - 1.0) <= 1e-9,
             f"{label} must be normalized")
    return probabilities


def apply_scorecard_model(
    model: dict[str, Any],
    actions: dict[str, Any],
    predicate_key: str,
    action_count: int,
) -> list[float]:
    """Apply one validated integer scorecard to a single made feature key."""
    _require(action_count == 2,
             "scorecard models require exactly two actions")
    _require(isinstance(model, dict) and
             model.get("validation_status") == "validated" and
             model.get("version") == 1,
             "scorecard model is not validated")
    _require(isinstance(actions, dict),
             "scorecard action mapping is missing")
    low = actions.get("low_score")
    high = actions.get("high_score")
    tie = actions.get("tie")
    _require(_is_int(low) and low in (0, 1) and
             _is_int(high) and high in (0, 1) and low != high,
             "scorecard low/high actions are invalid")
    _require(_is_int(tie) and tie in (0, 1),
             "scorecard tie action is not a legal action")
    threshold = model.get("threshold")
    _require(_is_int(threshold), "scorecard threshold must be an integer")
    predicates = model.get("predicates")
    _require(isinstance(predicates, list), "scorecard predicates are invalid")
    score = 0
    for predicate in predicates:
        _require(isinstance(predicate, dict) and
                 isinstance(predicate.get("key"), str) and
                 _is_int(predicate.get("points")) and
                 predicate["points"] != 0,
                 "scorecard predicate is invalid")
        if predicate["key"].lower() == predicate_key.lower():
            score += int(predicate["points"])
    if score > threshold:
        chosen = high
    elif score < threshold:
        chosen = low
    else:
        chosen = tie
    probabilities = [0.0, 0.0]
    probabilities[chosen] = 1.0
    return probabilities


def mixed_rule_probabilities(
    candidates: list[dict[str, Any]],
    predicate_key: str,
    action_count: int,
) -> list[float] | None:
    """Apply qualifying mixed rules to one made feature key.

    This mirrors the C rule application order: the matching qualifying rule
    with the most predicate dimensions wins, and the first rule wins ties.
    Returns None when no rule matches.
    """
    _require(action_count >= 2,
             "mixed rule models require at least two actions")
    _require(isinstance(candidates, list),
             "mixed rule candidates are invalid")
    best: dict[str, Any] | None = None
    best_dimensions = -1
    for candidate in candidates:
        _require(isinstance(candidate, dict),
                 "mixed rule candidate is invalid")
        if candidate.get("qualifies") is not True:
            continue
        key = candidate.get("predicate_key")
        _require(isinstance(key, str),
                 "mixed rule candidate lacks a predicate key")
        if key.lower() != predicate_key.lower():
            continue
        dimensions = candidate.get("predicate_dimensions")
        _require(_is_int(dimensions) and dimensions > 0,
                 "mixed rule candidate has invalid predicate dimensions")
        _require(dimensions & ~PE_HF_DIM_MADE == 0,
                 "mixed rule candidate uses unsupported feature dimensions")
        popcount = int(dimensions).bit_count()
        if best is None or popcount > best_dimensions:
            best = candidate
            best_dimensions = popcount
    if best is None:
        return None
    _require(_is_finite_number(best.get("support_weight")) and
             float(best["support_weight"]) > 0.0,
             "matching mixed rule has no positive support weight")
    return _require_probability_vector(
        best.get("mean_action_probability"), action_count,
        "matching mixed rule action probabilities",
    )


def apply_fitted_policy(
    source_profile: dict[str, Any],
    node_probabilities: dict[int, list[list[float]]],
) -> dict[str, Any]:
    """Return a complete declared profile with replaced decision matrices."""
    fitted = copy.deepcopy(source_profile)
    fitted["averaging"] = "declared"
    for row in fitted["decisions"]:
        node_id = int(row["node"])
        _require(node_id in node_probabilities,
                 f"fitted policy lacks decision node {node_id}")
        matrix = node_probabilities[node_id]
        action_count = len(row["action_ids"])
        _require(isinstance(matrix, list) and len(matrix) == action_count,
                 f"fitted policy action count differs at node {node_id}")
        width = int(fitted["combo_width"])
        for action_probs in matrix:
            _require(isinstance(action_probs, list) and
                     len(action_probs) == width,
                     f"fitted policy width differs at node {node_id}")
        for combo in range(width):
            _require_probability_vector(
                [matrix[action][combo] for action in range(action_count)],
                action_count,
                f"fitted policy node {node_id} combo {combo}",
            )
        row["probabilities"] = matrix
    fitted["strategy_hash"] = canonical_profile_hash(fitted)
    return fitted


def _fit_node_raw(
    tool: Path,
    context_path: Path,
    rows_path: Path,
    rows: list[dict[str, Any]],
    provenance: str,
    fit_path: Path,
    action_count: int,
    timeout: int,
    label: str,
) -> dict[str, Any]:
    if action_count == 2:
        keys = sorted({row["made_predicate_key"] for row in rows})
        arguments = [
            "--context-csv", str(context_path),
            "--rows-csv", str(rows_path),
            "--conditional-ev-provenance", provenance,
            "--feature-dimensions", hex(PE_HF_DIM_MADE),
            "--scorecard",
            "--scorecard-predicates", ",".join(keys),
            "--scorecard-max-predicates", str(min(2, len(keys))),
            "--scorecard-max-abs-points", "2",
            "--scorecard-threshold-min", "-2",
            "--scorecard-threshold-max", "2",
            "--scorecard-min-ev-support-combos", "1",
            "--scorecard-min-ev-support-weight", "0",
            "--scorecard-min-ev-coverage", "0.5",
            "--scorecard-max-states", "10000",
            "--scorecard-tie-action", "0",
            "--json", str(fit_path),
        ]
        report = rows_export._run_fit(
            rows_export._tool_command(tool, arguments), fit_path, timeout,
            label, accepted_codes=(0, 4),
        )
        _require(report.get("schema") == "pe-strategy-scorecard/v1" and
                 report.get("status") == "complete" and
                 report.get("complete") is True,
                 f"{label} did not complete")
        _require(report.get("training_rows_sha256") == provenance,
                 f"{label} rows hash differs")
        _require(report.get("scorecard", {}).get("validation_status") ==
                 "validated",
                 f"{label} scorecard is not validated")
        return report
    arguments = [
        "--context-csv", str(context_path),
        "--rows-csv", str(rows_path),
        "--conditional-ev-provenance", provenance,
        "--feature-dimensions", hex(PE_HF_DIM_MADE),
        "--mode", "mixed",
        "--max-criteria", "2",
        "--max-rules", "64",
        "--max-candidates", "4096",
        "--minimum-support-combos", "1",
        "--minimum-support-weight", "0",
        "--minimum-weighted-probability", "0.5",
        "--json", str(fit_path),
    ]
    report = rows_export._run_fit(
        rows_export._tool_command(tool, arguments), fit_path, timeout, label,
    )
    _require(report.get("schema") == "pe-strategy-rules/v1" and
             report.get("mode") == "mixed_distribution" and
             report.get("status") == "complete" and
             report.get("complete") is True,
             f"{label} did not complete")
    _require(report.get("source_rows_sha256") == provenance,
             f"{label} rows hash differs")
    return report


def evaluate_fitted_policy_certification(
    fixture: Any,
    lane_a: Path,
    certify: Path,
    strategy_rules: Path,
    *,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
    policy_artifact_dir: Path | None = None,
) -> dict[str, Any]:
    """Build and exactly certify complete fitted policies for each profile."""
    parsed = validate_fixture(fixture)
    lane_a = Path(lane_a)
    certify = Path(certify)
    strategy_rules = Path(strategy_rules)
    _require(lane_a.is_file(), f"lane-a executable not found: {lane_a}")
    _require(certify.is_file(), f"certify executable not found: {certify}")
    _require(strategy_rules.is_file(),
             f"strategy-rules executable not found: {strategy_rules}")
    tree_family = parsed["tree_family"]
    profile_reports: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory(prefix="pe555-fitted-certify-") as directory:
        temporary = Path(directory)
        for profile_index, spec in enumerate(parsed["profiles"]):
            profile_id = spec["profile_id"]
            prefix = f"profile-{profile_index}"
            manifest_path = temporary / f"{prefix}-manifest.json"
            profile_path = temporary / f"{prefix}-profile.json"
            lane = validate_lane_report(
                _run_json(
                    _lane_command(lane_a, spec, manifest_path, profile_path),
                    timeout, f"lane-a profile {profile_id}",
                ),
                spec,
            )
            try:
                manifest = json.loads(
                    manifest_path.read_text(encoding="utf-8")
                )
                profile_document = json.loads(
                    profile_path.read_text(encoding="utf-8")
                )
            except (OSError, UnicodeError, json.JSONDecodeError) as error:
                raise SolverProfileError(
                    f"cannot read solver artifacts for {profile_id}: {error}"
                ) from error
            manifest_summary = validate_manifest(manifest, lane, spec)
            profile_summary = validate_profile_payload(
                profile_document, manifest_summary, spec
            )
            source_certificate = validate_certificate(
                _run_json(
                    _certify_command(
                        certify, manifest_path, profile_path, spec
                    ),
                    timeout, f"certify source profile {profile_id}",
                ),
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=profile_summary["strategy_hash"],
                expected_range_hashes=lane["range_hashes"],
                board=spec["board"],
                label=f"source certificate {profile_id}",
            )
            _require(lane["metrics"]["nash_conv"] >= -1e-9,
                     f"invalid NashConv for profile {profile_id}")
            board_cards = rows_export._board_cards_from_text(spec["board"])
            ranges = [
                rows_export.parse_weighted_range(
                    spec["range0"], f"{profile_id}.range0"
                ),
                rows_export.parse_weighted_range(
                    spec["range1"], f"{profile_id}.range1"
                ),
            ]
            reach = rows_export._forward_reach(
                manifest, profile_document, ranges
            )
            decision_nodes = sorted(
                (
                    node for node in manifest["nodes"]
                    if not node.get("terminal")
                ),
                key=lambda node: int(node["id"]),
            )
            node_probabilities: dict[int, list[list[float]]] = {}
            node_reports: list[dict[str, Any]] = []
            decision_by_node = {
                int(row["node"]): row
                for row in profile_document["decisions"]
            }
            for node in decision_nodes:
                node_id = int(node["id"])
                action_count = len(node["actions"])
                _require(action_count >= 2,
                         f"node {node_id} has unsupported action count")
                exported = rows_export.export_decision_rows(
                    manifest=manifest,
                    spec=spec,
                    profile_document=profile_document,
                    board_cards=board_cards,
                    ranges=ranges,
                    node_id=node_id,
                    reach=reach,
                )
                rows = exported["rows"]
                player = int(node["player"])
                _require(
                    [int(row["hand_mask"]) for row in rows] ==
                    [int(entry["mask"]) for entry in ranges[player]],
                    f"node {node_id} exported row order differs from combos",
                )
                context_fields = rows_export.build_context_record(
                    profile_index=profile_index,
                    manifest=manifest,
                    spec=spec,
                    profile_document=profile_document,
                    node=node,
                )
                context_text = rows_export.context_csv_text(context_fields)
                rows_text = rows_export.rows_csv_text(rows)
                context_hash = "sha256:" + hashlib.sha256(
                    context_text.encode("utf-8")
                ).hexdigest()
                rows_hash = "sha256:" + hashlib.sha256(
                    rows_text.encode("utf-8")
                ).hexdigest()
                context_path = (
                    temporary / f"{prefix}-node-{node_id}-context.csv"
                )
                rows_path = temporary / f"{prefix}-node-{node_id}-rows.csv"
                fit_path = temporary / f"{prefix}-node-{node_id}-fit.json"
                rows_export._write_lf(context_path, context_text)
                rows_export._write_lf(rows_path, rows_text)
                raw_fit = _fit_node_raw(
                    strategy_rules, context_path, rows_path, rows, rows_hash,
                    fit_path, action_count, timeout,
                    f"fit {profile_id} node {node_id}",
                )
                if action_count == 2:
                    model = raw_fit["scorecard"]
                    actions = raw_fit.get("actions")
                    _require(isinstance(actions, dict) and
                             actions.get("low_score") == 0 and
                             actions.get("high_score") == 1,
                             f"scorecard actions are unexpected at node "
                             f"{node_id}")
                    combo_probabilities = [
                        apply_scorecard_model(
                            model, actions, row["made_predicate_key"],
                            action_count,
                        )
                        for row in rows
                    ]
                    fit_kind = "scorecard"
                    fit_metadata = {
                        "threshold": int(model["threshold"]),
                        "predicate_count": len(model["predicates"]),
                        "complexity": model.get("complexity"),
                    }
                else:
                    context = raw_fit.get("context", {})
                    _require(
                        context.get("decision_context_hash") ==
                        context_fields["decision_context_hash"],
                        f"rule fit context differs at node {node_id}",
                    )
                    candidates = raw_fit.get("candidates")
                    _require(isinstance(candidates, list),
                             f"rule fit candidates are missing at node "
                             f"{node_id}")
                    combo_probabilities = []
                    for row in rows:
                        probabilities = mixed_rule_probabilities(
                            candidates, row["made_predicate_key"], action_count
                        )
                        _require(
                            probabilities is not None,
                            f"fitted rules leave node {node_id} combo "
                            f"{row['hand']} uncovered",
                        )
                        combo_probabilities.append(probabilities)
                    fit_kind = "rules_mixed_distribution"
                    fit_metadata = {
                        "qualifying_rules": int(
                            raw_fit.get("qualifying_rules") or 0
                        ),
                        "candidate_count": int(
                            raw_fit.get("candidate_count") or 0
                        ),
                    }
                width = len(ranges[player])
                matrix = [
                    [0.0] * width for _ in range(action_count)
                ]
                for combo, probabilities in enumerate(combo_probabilities):
                    _require_probability_vector(
                        probabilities, action_count,
                        f"node {node_id} combo {combo} fitted probabilities",
                    )
                    for action in range(action_count):
                        matrix[action][combo] = probabilities[action]
                source_row = decision_by_node[node_id]
                changed = 0
                for combo in range(width):
                    source_probs = [
                        float(source_row["probabilities"][action][combo])
                        for action in range(action_count)
                    ]
                    fitted_probs = [
                        matrix[action][combo] for action in range(action_count)
                    ]
                    if any(abs(a - b) > 1e-12
                           for a, b in zip(source_probs, fitted_probs)):
                        changed += 1
                node_probabilities[node_id] = matrix
                node_reports.append({
                    "node": node_id,
                    "path": node["path"],
                    "player": player,
                    "action_ids": [action["id"] for action in node["actions"]],
                    "action_count": action_count,
                    "decision_context_hash":
                        context_fields["decision_context_hash"],
                    "context_csv_sha256": context_hash,
                    "rows_csv_sha256": rows_hash,
                    "row_count": len(rows),
                    "fit_kind": fit_kind,
                    "fit_status": raw_fit.get("status"),
                    "fit_complete": raw_fit.get("complete") is True,
                    "fit_metadata": fit_metadata,
                    "uncovered_rows": 0,
                    "changed_combo_columns": changed,
                    "fitted_equals_source_policy": changed == 0,
                })
            fitted_document = apply_fitted_policy(
                profile_document, node_probabilities
            )
            fitted_summary = validate_profile_payload(
                fitted_document, manifest_summary, spec
            )
            artifact_index = None
            if policy_artifact_dir is not None:
                artifact_index = persist_policy_artifacts(
                    Path(policy_artifact_dir),
                    profile_id,
                    manifest=manifest,
                    profiles={"source": profile_document, "fitted": fitted_document},
                )
            fitted_path = temporary / f"{prefix}-fitted-profile.json"
            rows_export._write_lf(
                fitted_path,
                json.dumps(fitted_document, indent=2, sort_keys=True) + "\n",
            )
            fitted_certificate = validate_certificate(
                _run_json(
                    _certify_command(certify, manifest_path, fitted_path, spec),
                    timeout, f"certify fitted profile {profile_id}",
                ),
                expected_tree_hash=manifest_summary["hash"],
                expected_strategy_hash=fitted_summary["strategy_hash"],
                expected_range_hashes=lane["range_hashes"],
                board=spec["board"],
                label=f"fitted certificate {profile_id}",
            )
            delta_nash = (
                fitted_certificate["nashconv_chips"] -
                source_certificate["nashconv_chips"]
            )
            delta_exploitability = (
                fitted_certificate["exploitability_chips"] -
                source_certificate["exploitability_chips"]
            )
            direction = (
                "worse" if delta_nash > 0.0
                else ("better" if delta_nash < 0.0 else "tied")
            )
            profile_reports.append({
                "profile_id": profile_id,
                "board": spec["board"],
                "tree_family": tree_family,
                "legacy_tree_family": LEGACY_TREE_FAMILY,
                "tree": {
                    "schema": manifest_summary["schema"],
                    "hash": manifest_summary["hash"],
                    "family": tree_family,
                    "nodes": manifest_summary["nodes"],
                    "decisions": manifest_summary["decisions"],
                    "terminals": manifest_summary["terminals"],
                    "max_actions": manifest_summary["max_actions"],
                    "bet_fractions": manifest_summary["bet_fractions"],
                    "raise_fractions": manifest_summary["raise_fractions"],
                    "min_raise": manifest_summary["min_raise"],
                    "distinct_from_legacy_fold_call": (
                        tree_family != LEGACY_TREE_FAMILY
                    ),
                },
                "ranges": manifest_summary["ranges"],
                "source_profile": {
                    "policy": "solver_average_policy",
                    "strategy_hash": profile_summary["strategy_hash"],
                    "averaging": profile_summary["averaging"],
                    "quantization": profile_summary["quantization"],
                    "combo_width": profile_summary["combo_width"],
                    "certificate": source_certificate,
                },
                "fitted_profile": {
                    "policy": "fitted_scorecard_and_mixed_rules_v1",
                    "strategy_hash": fitted_summary["strategy_hash"],
                    "averaging": fitted_summary["averaging"],
                    "quantization": fitted_summary["quantization"],
                    "combo_width": fitted_summary["combo_width"],
                    "certificate": fitted_certificate,
                    "decision_nodes": len(node_reports),
                    "total_rows": sum(
                        node["row_count"] for node in node_reports
                    ),
                    "changed_combo_columns": sum(
                        node["changed_combo_columns"]
                        for node in node_reports
                    ),
                    "total_combo_columns": sum(
                        node["row_count"] for node in node_reports
                    ),
                    "source_policy_equal": all(
                        node["fitted_equals_source_policy"]
                        for node in node_reports
                    ),
                },
                "paired_delta_fitted_minus_source": {
                    "nash_conv_chips": delta_nash,
                    "exploitability_chips": delta_exploitability,
                    "br_gap_chips": [
                        fitted_certificate["br_gap_chips"][player] -
                        source_certificate["br_gap_chips"][player]
                        for player in range(2)
                    ],
                    "direction": direction,
                },
                "policy_artifact_index": artifact_index,
                "nodes": node_reports,
            })
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; solver-resolved bounded PLO4 river profiles "
                    "fitted by pe-strategy-rules, converted into complete "
                    "frozen policies and independently certified by "
                    "pe-plo4-certify on the exact same tree and ranges",
        "tree_family": tree_family,
        "legacy_tree_family": LEGACY_TREE_FAMILY,
        "distinct_from_legacy_tree_family": tree_family != LEGACY_TREE_FAMILY,
        "profiles": profile_reports,
        "summary": summarize_fitted_policy_certification(profile_reports),
        "limitations": [
            "Finite bounded profiles only; no population or global equilibrium claim.",
            "The fitted policy is derived from scorecard models on two-action nodes and matching mixed-distribution rules on nodes with three or more actions; no hidden source fallback is used.",
            "One declared tree family and two weighted-range profiles per fixture; broader tree and range coverage is not claimed.",
            "Fitted-policy certification measures exact exploitability on the declared tree, not strategic transfer to other boards, contexts or models.",
        ],
        "runtime_dependencies_added": [],
    }


def _summarize(values: list[float]) -> dict[str, float]:
    return {
        "minimum": min(values),
        "maximum": max(values),
        "mean": sum(values) / len(values),
    }


def summarize_fitted_policy_certification(
    profiles: list[dict[str, Any]],
) -> dict[str, Any]:
    """Summarize paired source/fitted exact certification results."""
    _require(isinstance(profiles, list) and profiles,
             "at least one certified profile is required for a summary")
    source = [
        float(entry["source_profile"]["certificate"]["nashconv_chips"])
        for entry in profiles
    ]
    fitted = [
        float(entry["fitted_profile"]["certificate"]["nashconv_chips"])
        for entry in profiles
    ]
    deltas = [
        float(entry["paired_delta_fitted_minus_source"]["nash_conv_chips"])
        for entry in profiles
    ]
    nodes = [node for entry in profiles for node in entry["nodes"]]
    return {
        "profile_count": len(profiles),
        "certified_fitted_profile_count": sum(
            1 for entry in profiles
            if entry["fitted_profile"]["certificate"]["verdict"] == "certified"
        ),
        "decision_node_count": len(nodes),
        "all_fit_nodes_complete": all(
            node["fit_complete"] is True for node in nodes
        ),
        "all_rows_covered": all(
            node["uncovered_rows"] == 0 for node in nodes
        ),
        "scorecard_node_count": sum(
            1 for node in nodes if node["fit_kind"] == "scorecard"
        ),
        "mixed_rule_node_count": sum(
            1 for node in nodes
            if node["fit_kind"] == "rules_mixed_distribution"
        ),
        "changed_combo_columns": sum(
            node["changed_combo_columns"] for node in nodes
        ),
        "total_combo_columns": sum(node["row_count"] for node in nodes),
        "source_nash_conv_chips": _summarize(source),
        "fitted_nash_conv_chips": _summarize(fitted),
        "paired_delta_fitted_minus_source_nash_conv_chips": _summarize(deltas),
        "profiles_where_fitted_is_worse": sum(delta > 0.0 for delta in deltas),
        "profiles_where_fitted_is_better": sum(delta < 0.0 for delta in deltas),
        "profiles_where_fitted_is_tied": sum(delta == 0.0 for delta in deltas),
        "uncertainty": (
            "descriptive min/max/mean across the declared finite solver "
            "profiles; not a confidence interval or population estimate"
        ),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--lane-a", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--strategy-rules", type=Path, required=True)
    parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_SECONDS)
    parser.add_argument("--output", type=Path)
    parser.add_argument(
        "--policy-artifact-dir", type=Path,
        help="opt-in directory for hash-indexed complete tree/source/fitted policy documents",
    )
    args = parser.parse_args(argv)
    try:
        fixture = json.loads(args.fixture.resolve().read_text(encoding="utf-8"))
        report = evaluate_fitted_policy_certification(
            fixture, args.lane_a, args.certify, args.strategy_rules,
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
        print(f"strategy-solver-policy-certification: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
