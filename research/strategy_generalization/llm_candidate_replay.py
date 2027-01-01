#!/usr/bin/env python3
"""Replay recorded LLM-style candidate proposals offline for issue #555.

This adapter has no model client and makes no live calls. It replays versioned
recorded proposals through the typed candidate grammar, recomputes every
numeric metric from the held-out rows, preserves rejected and abstaining runs,
and compares valid proposals with deterministic baselines under shared feature
and complexity budgets.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import splits
from candidate_replay import (
    CandidateError,
    UnsupportedTransferError,
    evaluate_candidate,
    evaluate_deterministic_baselines,
    select_candidate_action,
    validate_candidate,
)

FIXTURE_SCHEMA = "pe-strategy-generalization-llm-replay-fixture/v1"
GROUPED_FIXTURE_SCHEMA = "pe-strategy-generalization-llm-replay-fixture/v2"
REPORT_SCHEMA = "pe-strategy-generalization-llm-replay-report/v1"

_FIXTURE_FIELDS = {
    "schema", "context", "allowed_features", "budget", "training_rows",
    "heldout_rows", "recorded_runs",
}
_CONTEXT_FIELDS = {
    "context_sha256", "variant_id", "street", "acting_seat", "seat_count",
    "legal_actions", "board_family", "range_family", "tree_family",
}
_BUDGET_FIELDS = {"max_rules", "max_features"}
_RUN_FIELDS = {
    "run_id", "model_id", "prompt_version", "settings", "license", "tokens_in",
    "tokens_out", "wall_time_ms", "cost_usd", "candidate", "candidate_sha256",
}
_SETTINGS_FIELDS = {"temperature", "max_tokens", "seed"}
_FAMILY_FIELDS = ("board_family", "range_family", "tree_family")

REJECTION_REASONS = (
    "fabricated_feature",
    "illegal_action",
    "missing_or_mismatched_context",
    "contradictory_predicates",
    "unbounded_program",
    "provenance_mismatch",
    "malformed_candidate",
)


class ReplayError(ValueError):
    """Malformed or inconsistent replay fixture."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ReplayError(message)


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _is_finite_number(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _digest(value: Any, label: str) -> str:
    _require(isinstance(value, str) and len(value) == 64 and
             all(char in "0123456789abcdef" for char in value),
             f"{label} must be a lowercase SHA-256 digest")
    return value


def canonical_json_hash(value: Any) -> str:
    """Return the SHA-256 of canonical JSON content."""
    try:
        encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                             ensure_ascii=False, allow_nan=False).encode("utf-8")
    except (TypeError, ValueError) as error:
        raise ReplayError(f"content must be finite JSON data: {error}") from error
    return hashlib.sha256(encoded).hexdigest()


def _validate_context(context: Any) -> dict[str, Any]:
    _require(isinstance(context, dict) and set(context) == _CONTEXT_FIELDS,
             "context has missing or unsupported fields")
    context_sha256 = _digest(context.get("context_sha256"), "context.context_sha256")
    variant_id = context.get("variant_id")
    _require(_is_int(variant_id) and variant_id > 0,
             "context.variant_id must be a positive integer")
    street = context.get("street")
    _require(isinstance(street, str) and street.strip(),
             "context.street must be a non-empty string")
    acting_seat = context.get("acting_seat")
    _require(_is_int(acting_seat) and acting_seat >= 0,
             "context.acting_seat must be a nonnegative integer")
    seat_count = context.get("seat_count")
    _require(_is_int(seat_count) and seat_count >= 2,
             "context.seat_count must be an integer of at least two")
    actions = context.get("legal_actions")
    _require(isinstance(actions, list) and actions and
             all(_is_int(action) and action >= 0 for action in actions) and
             len(actions) == len(set(actions)),
             "context.legal_actions must contain unique nonnegative integers")
    families: dict[str, str] = {}
    for field in _FAMILY_FIELDS:
        value = context.get(field)
        _require(isinstance(value, str) and value.strip(),
                 f"context.{field} must be a non-empty string")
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


def _validate_budget(budget: Any) -> dict[str, int]:
    _require(isinstance(budget, dict) and set(budget) == _BUDGET_FIELDS,
             "budget has missing or unsupported fields")
    values: dict[str, int] = {}
    for field in ("max_rules", "max_features"):
        value = budget.get(field)
        _require(_is_int(value) and value >= 1,
                 f"budget.{field} must be a positive integer")
        values[field] = value
    return values


def _validate_run_metadata(run: Any, index: int) -> dict[str, Any]:
    _require(isinstance(run, dict) and set(run) == _RUN_FIELDS,
             f"recorded_runs[{index}] has missing or unsupported fields")
    run_id = run.get("run_id")
    _require(isinstance(run_id, str) and run_id.strip(),
             f"recorded_runs[{index}].run_id must be a non-empty string")
    for field in ("model_id", "prompt_version", "license"):
        value = run.get(field)
        _require(isinstance(value, str) and value.strip(),
                 f"recorded_runs[{index}].{field} must be a non-empty string")
    settings = run.get("settings")
    _require(isinstance(settings, dict) and set(settings) == _SETTINGS_FIELDS,
             f"recorded_runs[{index}].settings has missing or unsupported fields")
    _require(_is_finite_number(settings.get("temperature")) and
             0.0 <= float(settings["temperature"]) <= 2.0,
             f"recorded_runs[{index}].settings.temperature must be between 0 and 2")
    _require(_is_int(settings.get("max_tokens")) and settings["max_tokens"] > 0,
             f"recorded_runs[{index}].settings.max_tokens must be a positive integer")
    _require(_is_int(settings.get("seed")) and settings["seed"] >= 0,
             f"recorded_runs[{index}].settings.seed must be a nonnegative integer")
    for field in ("tokens_in", "tokens_out"):
        value = run.get(field)
        _require(_is_int(value) and value >= 0,
                 f"recorded_runs[{index}].{field} must be a nonnegative integer")
    wall_time_ms = run.get("wall_time_ms")
    _require(_is_finite_number(wall_time_ms) and float(wall_time_ms) >= 0.0,
             f"recorded_runs[{index}].wall_time_ms must be finite and nonnegative")
    cost_usd = run.get("cost_usd")
    _require(cost_usd is None or (_is_finite_number(cost_usd) and
                                  float(cost_usd) >= 0.0),
             f"recorded_runs[{index}].cost_usd must be null or finite and nonnegative")
    candidate_sha256 = _digest(run.get("candidate_sha256"),
                               f"recorded_runs[{index}].candidate_sha256")
    try:
        json.dumps(run.get("candidate"), sort_keys=True, allow_nan=False)
    except (TypeError, ValueError) as error:
        raise ReplayError(
            f"recorded_runs[{index}].candidate must be finite JSON data: {error}"
        ) from error
    return {
        "run_id": run_id,
        "model_id": run["model_id"],
        "prompt_version": run["prompt_version"],
        "settings": {
            "temperature": settings["temperature"],
            "max_tokens": settings["max_tokens"],
            "seed": settings["seed"],
        },
        "license": run["license"],
        "tokens_in": run["tokens_in"],
        "tokens_out": run["tokens_out"],
        "wall_time_ms": wall_time_ms,
        "cost_usd": cost_usd,
        "candidate": run["candidate"],
        "candidate_sha256": candidate_sha256,
    }


def _validate_grouped_split(campaign: Any, training: list, heldout: list) -> dict[str, Any]:
    """Rebuild the split and bind every consumed row to its declared case."""
    try:
        canonical_json_hash(campaign)
        raw = json.dumps(campaign, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
        metadata, cases = splits.parse_campaign(raw)
        report = splits.split_campaign(metadata, cases)
    except (splits.CampaignError, TypeError, ValueError, OverflowError) as error:
        raise ReplayError(f"invalid grouped split campaign: {error}") from error
    expected = {}
    for partition in ("train", "validation", "test"):
        for case in report[partition]:
            digest = case["rows_sha256"]
            _require(digest not in expected, "split campaign repeats a row digest")
            expected[digest] = (partition, case)
    consumed = set()
    identity_fields = ("game_context_sha256", "tree_family", "board_isomorphism_class",
                       "range_family", "trajectory_id")
    for partition, rows in (("train", training), ("test", heldout)):
        for row in rows:
            _require(isinstance(row, dict), "grouped split row must be an object")
            digest = canonical_json_hash(row)
            _require(digest in expected and expected[digest][0] == partition,
                     f"row is missing from the declared {partition} split")
            _require(digest not in consumed, "grouped split repeats a consumed row")
            consumed.add(digest)
            case = expected[digest][1]
            identity = row.get("split_identity")
            _require(isinstance(identity, dict) and set(identity) == set(identity_fields)
                     and all(identity[field] == case[field] for field in identity_fields),
                     "row split identity differs from its campaign case")
    required = {digest for digest, (partition, _) in expected.items()
                if partition in ("train", "test")}
    _require(consumed == required, "grouped split omits declared training or test rows")
    return {"campaign_sha256": metadata["campaign_sha256"],
            "grouped_split_verified": True, "validation_rows_excluded": len(report["validation"])}


def _row_identity(value: Any) -> Any:
    """Match the finite binary64 numeric values used by replay, including 1 and 1.0."""
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return [type(value).__name__, value]
    if isinstance(value, (int, float)):
        _require(_is_finite_number(value), "row numbers must be finite")
        number = float(value)
        return ["number", (0.0 if number == 0 else number).hex()]
    if isinstance(value, list):
        return ["list", [_row_identity(item) for item in value]]
    if isinstance(value, dict):
        return ["object", {key: _row_identity(item) for key, item in value.items()}]
    raise ReplayError("row must contain JSON values")


def validate_fixture(fixture: Any) -> dict[str, Any]:
    """Validate structure, budgets, run metadata and hash bindings."""
    grouped = isinstance(fixture, dict) and fixture.get("schema") == GROUPED_FIXTURE_SCHEMA
    fields = _FIXTURE_FIELDS | ({"split_campaign"} if grouped else set())
    _require(isinstance(fixture, dict) and set(fixture) == fields,
             "fixture has missing or unsupported fields")
    _require(fixture.get("schema") in (FIXTURE_SCHEMA, GROUPED_FIXTURE_SCHEMA),
             "unsupported replay fixture schema")
    context = _validate_context(fixture.get("context"))
    allowed = fixture.get("allowed_features")
    _require(isinstance(allowed, list) and allowed and
             all(isinstance(item, str) and item.strip() for item in allowed) and
             len(allowed) == len(set(allowed)),
             "allowed_features must contain unique non-empty strings")
    budget = _validate_budget(fixture.get("budget"))
    training_rows = fixture.get("training_rows")
    heldout_rows = fixture.get("heldout_rows")
    for label, rows in (("training_rows", training_rows), ("heldout_rows", heldout_rows)):
        _require(isinstance(rows, list) and rows,
                 f"{label} must be a non-empty list")
    # Exact exported rows must never cross the split, even when reordered or
    # embedded in otherwise different exports. Grouped board/trajectory
    # grouped leakage requires the campaign split manifest.
    training_hashes = {canonical_json_hash(_row_identity(row)) for row in training_rows}
    heldout_hashes = {canonical_json_hash(_row_identity(row)) for row in heldout_rows}
    _require(not training_hashes.intersection(heldout_hashes),
             "training_rows and heldout_rows share an identical exported row")
    raw_runs = fixture.get("recorded_runs")
    _require(isinstance(raw_runs, list) and raw_runs,
             "recorded_runs must be a non-empty list")
    runs: list[dict[str, Any]] = []
    seen: set[str] = set()
    for index, raw in enumerate(raw_runs):
        metadata = _validate_run_metadata(raw, index)
        _require(metadata["run_id"] not in seen,
                 f"recorded_runs[{index}].run_id is duplicated")
        seen.add(metadata["run_id"])
        runs.append(metadata)
    split_audit = _validate_grouped_split(fixture["split_campaign"], training_rows, heldout_rows) if grouped else None
    return {
        "context": context,
        "allowed_features": tuple(sorted(allowed)),
        "budget": budget,
        "training_rows": training_rows,
        "heldout_rows": heldout_rows,
        "recorded_runs": runs,
        "split_audit": split_audit,
    }


def _validate_row(row: Any, index: int, label: str, context_sha256: str,
                  legal_actions: tuple[int, ...]) -> tuple[float, dict[int, float],
                                                           dict[int, float], dict[str, Any]]:
    _require(isinstance(row, dict), f"{label}[{index}] must be an object")
    _require(_digest(row.get("context_sha256"), f"{label}[{index}].context_sha256")
             == context_sha256,
             f"{label}[{index}] context differs from the declared fixture context")
    weight = row.get("reach_weight")
    _require(_is_finite_number(weight) and float(weight) >= 0.0,
             f"{label}[{index}].reach_weight must be finite and nonnegative")
    actions = row.get("legal_actions")
    _require(isinstance(actions, list) and actions and
             all(_is_int(action) and action >= 0 for action in actions) and
             len(actions) == len(set(actions)) and
             set(actions) == set(legal_actions),
             f"{label}[{index}] legal action support differs from the fixture context")
    features = row.get("features")
    _require(isinstance(features, dict), f"{label}[{index}].features must be an object")
    ev_input = row.get("conditional_action_ev")
    source_input = row.get("source_probabilities")
    keys = {str(action) for action in legal_actions}
    _require(isinstance(ev_input, dict) and isinstance(source_input, dict) and
             set(ev_input) == keys and set(source_input) == keys,
             f"{label}[{index}] must exactly cover every legal action")
    raw_values = [*ev_input.values(), *source_input.values()]
    _require(all(_is_finite_number(value) for value in raw_values),
             f"{label}[{index}] action EVs and probabilities must be finite JSON numbers")
    ev = {action: float(ev_input[str(action)]) for action in legal_actions}
    source = {action: float(source_input[str(action)]) for action in legal_actions}
    _require(all(0.0 <= probability <= 1.0 for probability in source.values()) and
             abs(sum(source.values()) - 1.0) <= 1e-9,
             f"{label}[{index}] source probabilities are invalid")
    return float(weight), ev, source, features


def _constant_action_baseline(training_rows: list[dict[str, Any]],
                              heldout_rows: list[dict[str, Any]],
                              context_sha256: str,
                              legal_actions: tuple[int, ...]) -> dict[str, Any]:
    training_ev = {action: 0.0 for action in legal_actions}
    training_weight = 0.0
    for index, row in enumerate(training_rows):
        weight, ev, _source, _features = _validate_row(
            row, index, "training_rows", context_sha256, legal_actions)
        training_weight += weight
        for action in legal_actions:
            training_ev[action] += weight * ev[action]
    _require(training_weight > 0.0, "training_rows have no positive reach weight")
    selected = max(legal_actions, key=lambda action: (training_ev[action], -action))
    total_weight = covered_weight = regret = delta = tv = 0.0
    for index, row in enumerate(heldout_rows):
        weight, ev, source, _features = _validate_row(
            row, index, "heldout_rows", context_sha256, legal_actions)
        total_weight += weight
        covered_weight += weight
        source_ev = sum(source[action] * ev[action] for action in legal_actions)
        best_ev = max(ev.values())
        regret += weight * (best_ev - ev[selected])
        delta += weight * (ev[selected] - source_ev)
        tv += weight * (1.0 - source[selected])
    _require(total_weight > 0.0, "heldout_rows have no positive reach weight")
    return {
        "policy": "constant_action_selected_by_training_conditional_ev",
        "action_id": selected,
        "coverage": covered_weight / total_weight,
        "mean_local_regret": regret / covered_weight,
        "signed_ev_delta_vs_source": delta / covered_weight,
        "mean_total_variation_vs_source": tv / covered_weight,
        "rows": len(heldout_rows),
        "training_rows": len(training_rows),
        "training_conditional_action_ev": {
            str(action): training_ev[action] / training_weight
            for action in legal_actions
        },
    }


def _exceeds_budget(candidate: Any, budget: dict[str, int]) -> str | None:
    if not isinstance(candidate, dict):
        return None
    rules = candidate.get("rules")
    features = candidate.get("features")
    if isinstance(rules, list) and len(rules) > budget["max_rules"]:
        return (f"rule count {len(rules)} exceeds shared budget "
                f"max_rules={budget['max_rules']}")
    if isinstance(features, list) and len(features) > budget["max_features"]:
        return (f"feature count {len(features)} exceeds shared budget "
                f"max_features={budget['max_features']}")
    return None


def _classify_candidate_error(error: Exception) -> str:
    message = str(error)
    if isinstance(error, UnsupportedTransferError):
        return "missing_or_mismatched_context"
    if "context_sha256" in message:
        return "missing_or_mismatched_context"
    if "outside the allowlist" in message or "unavailable feature" in message:
        return "fabricated_feature"
    if "illegal action" in message:
        return "illegal_action"
    if "duplicate predicates" in message or "contradictory" in message:
        return "contradictory_predicates"
    return "malformed_candidate"


def paired_baseline_metrics(model: dict[str, Any], rows: list[dict[str, Any]], *,
                            context_sha256: str, legal_actions: tuple[int, ...],
                            constant_action: int) -> dict[str, Any]:
    """Compare each baseline on exactly the candidate's positive-reach support."""
    totals = {name: 0.0 for name in (
        "uniform_legal_action", "lowest_action_id",
        "constant_action_selected_by_training_ev")}
    total_weight = covered_weight = candidate_regret = 0.0
    covered_rows = 0
    for index, row in enumerate(rows):
        weight, ev, _source, features = _validate_row(
            row, index, "heldout_rows", context_sha256, legal_actions)
        total_weight += weight
        action = select_candidate_action(model, features)
        if action is None or weight <= 0.0:
            continue
        covered_rows += 1
        covered_weight += weight
        best = max(ev.values())
        candidate_regret += weight * (best - ev[action])
        baseline_values = {
            "uniform_legal_action": sum(ev.values()) / len(legal_actions),
            "lowest_action_id": ev[min(legal_actions)],
            "constant_action_selected_by_training_ev": ev[constant_action],
        }
        for name, value in baseline_values.items():
            totals[name] += weight * (best - value)
    _require(total_weight > 0.0, "heldout_rows have no positive reach weight")
    return {
        "support": "candidate_selected_positive_reach_rows",
        "coverage": covered_weight / total_weight,
        "covered_rows": covered_rows,
        "candidate_mean_regret": candidate_regret / covered_weight if covered_weight else None,
        "baselines": {
            name: {
                "mean_regret": value / covered_weight if covered_weight else None,
                "candidate_minus_baseline_regret": (
                    (candidate_regret - value) / covered_weight if covered_weight else None),
            }
            for name, value in totals.items()
        },
    }


def _replay_run(metadata: dict[str, Any], *, context_sha256: str,
                allowed_features: set[str], legal_actions: tuple[int, ...],
                heldout_rows: list[dict[str, Any]],
                budget: dict[str, int], constant_action: int) -> dict[str, Any]:
    base = {
        key: metadata[key] for key in (
            "run_id", "model_id", "prompt_version", "settings", "license",
            "tokens_in", "tokens_out", "wall_time_ms", "cost_usd",
        )
    }
    base["certificate"] = "none"
    base["numerical_claims_trusted"] = False
    base["independent_best_response"] = "unsupported"
    candidate = metadata["candidate"]
    declared_hash = metadata["candidate_sha256"]
    computed_hash = canonical_json_hash(candidate)
    if computed_hash != declared_hash:
        return {
            **base,
            "status": "rejected",
            "reason": "provenance_mismatch",
            "detail": "declared candidate_sha256 does not match canonical candidate content",
            "declared_candidate_sha256": declared_hash,
            "computed_candidate_sha256": computed_hash,
        }
    try:
        model = validate_candidate(
            candidate,
            expected_context_sha256=context_sha256,
            allowed_features=allowed_features,
            legal_actions=set(legal_actions),
        )
    except (CandidateError, UnsupportedTransferError) as error:
        return {
            **base,
            "status": "rejected",
            "reason": _classify_candidate_error(error),
            "detail": str(error),
            "candidate_sha256": declared_hash,
        }
    over_budget = _exceeds_budget(candidate, budget)
    if over_budget is not None:
        return {
            **base,
            "status": "rejected",
            "reason": "unbounded_program",
            "detail": over_budget,
            "candidate_sha256": declared_hash,
        }

    covered_rows = 0
    covered_weight = 0.0
    for index, row in enumerate(heldout_rows):
        weight, _ev, _source, features = _validate_row(
            row, index, "heldout_rows", context_sha256, legal_actions)
        try:
            selected = select_candidate_action(model, features)
        except CandidateError as error:
            raise ReplayError(
                f"heldout_rows[{index}] cannot supply feature for {metadata['run_id']}: "
                f"{error}"
            ) from error
        if selected is not None and weight > 0.0:
            covered_rows += 1
            covered_weight += weight
    claims_checked = sorted(candidate["claims"])
    if covered_weight <= 0.0:
        return {
            **base,
            "status": "abstained",
            "candidate_sha256": declared_hash,
            "coverage": 0.0,
            "covered_rows": 0,
            "rows": len(heldout_rows),
            "claims_checked": claims_checked,
            "claims_evaluated": False,
            "source_claims_sha256": model["submitted_claims_sha256"],
        }
    report = evaluate_candidate(
        candidate,
        heldout_rows,
        expected_context_sha256=context_sha256,
        allowed_features=allowed_features,
        legal_actions=set(legal_actions),
    )
    return {
        **base,
        "status": "evaluated",
        "candidate_sha256": declared_hash,
        "rows": report["rows"],
        "covered_rows": report["covered_rows"],
        "coverage": report["coverage"],
        "mean_local_regret_when_covered": report["mean_local_regret_when_covered"],
        "signed_ev_delta_vs_source_when_covered":
            report["signed_ev_delta_vs_source_when_covered"],
        "mean_total_variation_vs_source_when_covered":
            report["mean_total_variation_vs_source_when_covered"],
        "source_claims_sha256": report["source_claims_sha256"],
        "claims_checked": report["claims_checked"],
        "claims_evaluated": True,
        "false_claims": report["false_claims"],
        "unsupported_claims": report["unsupported_claims"],
        "claims_verified": report["claims_verified"],
        "paired_baseline_metrics": paired_baseline_metrics(
            model, heldout_rows, context_sha256=context_sha256,
            legal_actions=legal_actions, constant_action=constant_action),
    }


def _repeated_run_groups(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[tuple[str, str], list[str]] = {}
    for run in runs:
        key = (run["model_id"], run["prompt_version"])
        grouped.setdefault(key, []).append(run["run_id"])
    return [
        {"model_id": model_id, "prompt_version": prompt_version,
         "run_ids": sorted(run_ids)}
        for (model_id, prompt_version), run_ids in sorted(grouped.items())
    ]


def evaluate_replay_fixture(fixture: Any) -> dict[str, Any]:
    """Replay all recorded proposals and compare with deterministic baselines."""
    parsed = validate_fixture(fixture)
    context = parsed["context"]
    context_sha256 = context["context_sha256"]
    legal_actions = context["legal_actions"]
    allowed_features = set(parsed["allowed_features"])
    budget = parsed["budget"]
    training_rows = parsed["training_rows"]
    heldout_rows = parsed["heldout_rows"]

    baseline_report = evaluate_deterministic_baselines(
        heldout_rows,
        expected_context_sha256=context_sha256,
        legal_actions=set(legal_actions),
    )
    baselines = dict(baseline_report["baselines"])
    baselines["constant_action_selected_by_training_ev"] = _constant_action_baseline(
        training_rows, heldout_rows, context_sha256, legal_actions)

    runs = [
        _replay_run(
            metadata,
            context_sha256=context_sha256,
            allowed_features=allowed_features,
            legal_actions=legal_actions,
            heldout_rows=heldout_rows,
            budget=budget,
            constant_action=baselines["constant_action_selected_by_training_ev"]["action_id"],
        )
        for metadata in parsed["recorded_runs"]
    ]
    evaluated = [run for run in runs if run["status"] == "evaluated"]
    rejected = [run for run in runs if run["status"] == "rejected"]
    abstained = [run for run in runs if run["status"] == "abstained"]
    rejection_counts = Counter(run["reason"] for run in rejected)

    best_baseline_name = min(
        sorted(baselines),
        key=lambda name: (baselines[name]["mean_local_regret"], name),
    )
    best_baseline_regret = float(baselines[best_baseline_name]["mean_local_regret"])
    required_coverage = max(float(baselines[name]["coverage"])
                            for name in baselines)
    constant_name = "constant_action_selected_by_training_ev"
    constant_regret = float(baselines[constant_name]["mean_local_regret"])
    below_best_by_regret = [
        run["run_id"] for run in evaluated
        if run["mean_local_regret_when_covered"] < best_baseline_regret - 1e-12
    ]
    insufficient_coverage = [
        run["run_id"] for run in evaluated
        if run["run_id"] in set(below_best_by_regret) and
        run["coverage"] < required_coverage - 1e-12
    ]
    below_best = [
        run["run_id"] for run in evaluated
        if run["mean_local_regret_when_covered"] < best_baseline_regret - 1e-12 and
        run["coverage"] >= required_coverage - 1e-12
    ]
    improving_constant = [
        run["run_id"] for run in evaluated
        if run["mean_local_regret_when_covered"] < constant_regret - 1e-12 and
        run["coverage"] >= required_coverage - 1e-12
    ]
    false_claim_runs = [
        run["run_id"] for run in evaluated if run["false_claims"]
    ]
    unsupported_claim_runs = [
        run["run_id"] for run in evaluated if run["unsupported_claims"]
    ]
    claim_clean = [
        run["run_id"] for run in evaluated
        if not run["false_claims"] and not run["unsupported_claims"]
    ]
    qualifying = [run_id for run_id in below_best if run_id in set(claim_clean)]
    decision = "GO" if qualifying else "NO-GO"
    reasons: list[str] = []
    if not evaluated:
        reasons.append("no recorded run produced a valid evaluated proposal")
    elif not below_best:
        reasons.append(
            f"{len(evaluated)} evaluated proposal(s); none has local regret below "
            f"the best deterministic baseline {best_baseline_name}="
            f"{best_baseline_regret} at coverage {required_coverage}"
        )
    if insufficient_coverage:
        reasons.append(
            "at least one low-regret proposal has coverage below the best baseline"
        )
    if below_best and qualifying != below_best:
        reasons.append(
            "at least one improving proposal carries false or unsupported claims"
        )
    if rejected:
        reasons.append(
            f"{len(rejected)} recorded run(s) rejected and preserved"
        )
    if abstained:
        reasons.append(
            f"{len(abstained)} recorded run(s) abstained and preserved"
        )
    if decision == "NO-GO":
        reasons.append(
            "runtime use of LLM candidate generation stays disabled; this is "
            "recorded mock replay, not a live model experiment"
        )

    return {
        "schema": REPORT_SCHEMA,
        **({"split_audit": parsed["split_audit"]} if parsed["split_audit"] else {}),
        "replay_input_sha256": canonical_json_hash(fixture),
        "context": {
            "context_sha256": context_sha256,
            "variant_id": context["variant_id"],
            "street": context["street"],
            "acting_seat": context["acting_seat"],
            "seat_count": context["seat_count"],
            "legal_actions": list(legal_actions),
            "board_family": context["board_family"],
            "range_family": context["range_family"],
            "tree_family": context["tree_family"],
        },
        "allowed_features": list(parsed["allowed_features"]),
        "shared_budget": dict(budget),
        "rows": {
            "training_rows": len(training_rows),
            "heldout_rows": len(heldout_rows),
            "training_rows_sha256": canonical_json_hash(training_rows),
            "heldout_rows_sha256": canonical_json_hash(heldout_rows),
        },
        "baselines": baselines,
        "runs": runs,
        "repeated_run_groups": _repeated_run_groups(runs),
        "summary": {
            "recorded_runs": len(runs),
            "evaluated_runs": len(evaluated),
            "rejected_runs": len(rejected),
            "abstained_runs": len(abstained),
            "rejection_counts": {
                reason: rejection_counts[reason]
                for reason in REJECTION_REASONS if rejection_counts[reason]
            },
            "evaluated_run_ids": sorted(run["run_id"] for run in evaluated),
            "rejected_run_ids": sorted(run["run_id"] for run in rejected),
            "abstained_run_ids": sorted(run["run_id"] for run in abstained),
            "license_metadata_present": all(bool(run["license"]) for run in runs),
            "all_runs_carry_cost_token_time_metadata": True,
        },
        "go_no_go": {
            "decision": decision,
            "decision_rule": (
                "GO only if at least one evaluated recorded proposal covers at "
                "least the best deterministic baseline coverage, has local regret "
                "strictly below every deterministic baseline on the same held-out "
                "rows, and has no false or unsupported claims; otherwise NO-GO"
            ),
            "scope": "offline replay of versioned recorded proposals; no live "
                     "model client and no real-model result",
            "reasoning": reasons,
            "minimum_required_coverage": required_coverage,
            "qualifying_run_ids": sorted(qualifying),
            "evaluated_run_ids_below_best_baseline_by_regret":
                sorted(below_best_by_regret),
            "evaluated_run_ids_below_best_baseline_with_insufficient_coverage":
                sorted(insufficient_coverage),
            "evaluated_run_ids_improving_over_constant_baseline":
                sorted(improving_constant),
            "evaluated_run_ids_with_false_claims": sorted(false_claim_runs),
            "evaluated_run_ids_with_unsupported_claims": sorted(unsupported_claim_runs),
            "best_deterministic_baseline": {
                "name": best_baseline_name,
                "mean_local_regret": best_baseline_regret,
            },
            "training_selected_constant_baseline_mean_local_regret": constant_regret,
            "runtime_dependency_added": False,
            "live_model_calls_made": False,
            "real_model_experiment": "not_included_in_this_offline_replay",
        },
        "certificate": "none",
        "numerical_claims_trusted": False,
        "independent_best_response": "unsupported",
        "uncertainty": "not_estimated_for_finite_fixture",
        "scope": "finite synthetic rows with recorded mock proposals; candidate "
                 "claims are hashed and recomputed, never trusted, and the "
                 "replay does not establish population validity or transfer",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("fixture", type=Path)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        fixture = json.loads(args.fixture.resolve().read_text(encoding="utf-8"))
        report = evaluate_replay_fixture(fixture)
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (ReplayError, CandidateError, OSError, UnicodeError,
            json.JSONDecodeError, TypeError, ValueError) as error:
        print(f"strategy-llm-candidate-replay: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
