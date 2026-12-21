#!/usr/bin/env python3
"""Validate replayable, typed strategy candidates and recompute local metrics.

This module accepts data, not code. It has no model client and never consumes
candidate-supplied numerical results as evidence.
"""

from __future__ import annotations

import hashlib
import json
import math
from typing import Any


CANDIDATE_SCHEMA = "pe-strategy-generalization-candidate/v1"
REPORT_SCHEMA = "pe-strategy-generalization-candidate-report/v1"
SCORE_MIN, SCORE_MAX = -(2 ** 15), (2 ** 15) - 1


class CandidateError(ValueError):
    """Malformed, unsafe, or internally contradictory candidate."""


class UnsupportedTransferError(CandidateError):
    """Candidate context is not the exact context being evaluated."""


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise CandidateError(message)


def _finite_number(value: Any) -> bool:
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


def _canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _interval(operator: str, threshold: int) -> tuple[float, bool, float, bool]:
    if operator == "eq":
        return float(threshold), True, float(threshold), True
    if operator == "lt":
        return -math.inf, False, float(threshold), False
    if operator == "le":
        return -math.inf, False, float(threshold), True
    if operator == "gt":
        return float(threshold), False, math.inf, False
    return float(threshold), True, math.inf, False


def _overlap(left: tuple[float, bool, float, bool],
             right: tuple[float, bool, float, bool]) -> bool:
    low = max(left[0], right[0])
    high = min(left[2], right[2])
    if low < high:
        return True
    if low > high:
        return False
    left_includes = (left[0] < low or left[1]) and (left[2] > low or left[3])
    right_includes = (right[0] < low or right[1]) and (right[2] > low or right[3])
    return left_includes and right_includes


def validate_candidate(candidate: Any, *, expected_context_sha256: str,
                       allowed_features: set[str], legal_actions: set[int]) -> dict[str, Any]:
    """Validate a candidate against one exact context and a feature/action allowlist."""
    _require(isinstance(candidate, dict), "candidate must be an object")
    required = {"schema", "name", "context_sha256", "features", "legal_actions",
                "rules", "claims"}
    _require(set(candidate) == required, "candidate has missing or unsupported fields")
    _require(candidate["schema"] == CANDIDATE_SCHEMA,
             f"schema must be {CANDIDATE_SCHEMA}")
    if _digest(candidate["context_sha256"], "context_sha256") != _digest(
            expected_context_sha256, "expected_context_sha256"):
        raise UnsupportedTransferError("candidate context does not exactly match the evaluation context")
    _require(isinstance(candidate["name"], str) and candidate["name"].strip(),
             "name must be a non-empty string")
    features = candidate["features"]
    _require(isinstance(features, list) and all(isinstance(item, str) for item in features),
             "features must be a list of feature names")
    _require(len(features) == len(set(features)), "features must not contain duplicates")
    _require(set(features) <= allowed_features,
             "candidate declares a feature outside the allowlist")
    actions = candidate["legal_actions"]
    _require(isinstance(actions, list) and all(isinstance(item, int) and not isinstance(item, bool)
                                               for item in actions),
             "legal_actions must be integer action IDs")
    _require(len(actions) == len(set(actions)) and set(actions) == legal_actions,
             "candidate legal_actions must exactly match the evaluation context")
    _require(isinstance(candidate["claims"], dict), "claims must be an object")
    _require(all(isinstance(key, str) for key in candidate["claims"]),
             "claim names must be strings")
    try:
        claims_sha256 = _canonical_hash(candidate["claims"])
    except (TypeError, ValueError) as error:
        raise CandidateError(f"claims must be finite JSON data: {error}") from error

    raw_rules = candidate["rules"]
    _require(isinstance(raw_rules, list) and 0 < len(raw_rules) <= 256,
             "rules must contain between 1 and 256 entries")
    rules: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int]] = set()
    for index, raw in enumerate(raw_rules):
        _require(isinstance(raw, dict) and set(raw) == {"feature", "operator", "threshold", "action_scores"},
                 f"rules[{index}] has missing or unsupported fields")
        feature, operator, threshold = raw["feature"], raw["operator"], raw["threshold"]
        _require(isinstance(feature, str) and feature in allowed_features and feature in features,
                 f"rules[{index}] uses an unavailable feature")
        _require(isinstance(operator, str) and operator in {"eq", "lt", "le", "gt", "ge"},
                 f"rules[{index}] uses an unsupported operator")
        _require(isinstance(threshold, int) and not isinstance(threshold, bool),
                 f"rules[{index}].threshold must be an integer")
        _require(-(2 ** 31) <= threshold <= (2 ** 31) - 1,
                 f"rules[{index}].threshold must fit a signed 32-bit integer")
        key = (feature, operator, threshold)
        _require(key not in seen, "candidate contains duplicate predicates")
        seen.add(key)
        raw_scores = raw["action_scores"]
        _require(isinstance(raw_scores, dict), f"rules[{index}].action_scores must be an object")
        scores: dict[int, int] = {}
        for action_text, score in raw_scores.items():
            _require(isinstance(action_text, str) and action_text.isdigit(),
                     f"rules[{index}] action keys must be decimal action IDs")
            action = int(action_text)
            _require(action in legal_actions, f"rules[{index}] proposes an illegal action")
            _require(action not in scores, f"rules[{index}] repeats an action ID")
            _require(isinstance(score, int) and not isinstance(score, bool) and
                     SCORE_MIN <= score <= SCORE_MAX,
                     f"rules[{index}] scores must be bounded signed 16-bit integers")
            scores[action] = score
        _require(set(scores) == legal_actions,
                 f"rules[{index}] scores must cover every legal action")
        rules.append({"feature": feature, "operator": operator,
                      "threshold": threshold, "action_scores": scores})

    for index, left in enumerate(rules):
        left_interval = _interval(left["operator"], left["threshold"])
        for right in rules[index + 1:]:
            same_axis = left["feature"] == right["feature"]
            right_interval = _interval(right["operator"], right["threshold"])
            may_overlap = not same_axis or _overlap(left_interval, right_interval)
            if may_overlap and left["action_scores"] != right["action_scores"]:
                raise CandidateError("overlapping predicates propose contradictory action scores")
    return {"name": candidate["name"], "context_sha256": candidate["context_sha256"],
            "features": set(features), "legal_actions": legal_actions,
            "rules": rules, "submitted_claims_sha256": claims_sha256}


def _matches(rule: dict[str, Any], features: dict[str, Any]) -> bool:
    value = features.get(rule["feature"])
    if not _finite_number(value):
        raise CandidateError(f"row is missing finite feature {rule['feature']!r}")
    threshold, operator = rule["threshold"], rule["operator"]
    return {"eq": value == threshold, "lt": value < threshold, "le": value <= threshold,
            "gt": value > threshold, "ge": value >= threshold}[operator]


def select_candidate_action(model: dict[str, Any],
                            features: dict[str, Any]) -> int | None:
    """Return the selected action from a validated model, or None on abstention."""
    matched = [rule for rule in model["rules"] if _matches(rule, features)]
    if not matched:
        return None
    scores = matched[0]["action_scores"]
    return min(action for action, score in scores.items()
               if score == max(scores.values()))


def verify_candidate_claims(claims: dict[str, Any],
                            computed: dict[str, float]) -> tuple[list[str], list[str]]:
    """Compare submitted numeric claims with independently computed metrics."""
    false_claims: list[str] = []
    unsupported_claims: list[str] = []
    for key, claimed in claims.items():
        if key in {"nash_conv", "exploitability", "global_exploitability", "certificate"}:
            unsupported_claims.append(key)
            continue
        expected = computed.get(key)
        if expected is None:
            unsupported_claims.append(key)
            continue
        if (not _finite_number(claimed) or
                abs(float(claimed) - expected) > max(1e-9, abs(expected) * 1e-9)):
            false_claims.append(key)
    return sorted(false_claims), sorted(unsupported_claims)


def evaluate_candidate(candidate: dict[str, Any], rows: list[dict[str, Any]], *,
                       expected_context_sha256: str, allowed_features: set[str],
                       legal_actions: set[int]) -> dict[str, Any]:
    """Recompute finite-fixture coverage, EV delta, local regret and TV distance."""
    model = validate_candidate(candidate, expected_context_sha256=expected_context_sha256,
                               allowed_features=allowed_features, legal_actions=legal_actions)
    _require(isinstance(rows, list) and rows, "rows must be a non-empty list")
    covered_rows = 0
    total_weight = covered_weight = regret_weighted = delta_weighted = tv_weighted = 0.0
    for index, row in enumerate(rows):
        _require(isinstance(row, dict), f"rows[{index}] must be an object")
        row_context = _digest(row.get("context_sha256"), f"rows[{index}].context_sha256")
        if row_context != expected_context_sha256:
            raise UnsupportedTransferError("held-out row context differs from the declared game context")
        weight = row.get("reach_weight")
        _require(_finite_number(weight) and weight >= 0.0,
                 f"rows[{index}].reach_weight must be finite and nonnegative")
        total_weight += float(weight)
        row_actions = row.get("legal_actions")
        _require(isinstance(row_actions, list) and
                 all(isinstance(action, int) and not isinstance(action, bool)
                     for action in row_actions) and
                 len(row_actions) == len(set(row_actions)) and set(row_actions) == legal_actions,
                 f"rows[{index}] legal action support differs from candidate context")
        features = row.get("features")
        _require(isinstance(features, dict), f"rows[{index}].features must be an object")
        selected = select_candidate_action(model, features)
        if selected is None:
            continue
        action_ev = row.get("conditional_action_ev")
        source_probabilities = row.get("source_probabilities")
        _require(isinstance(action_ev, dict) and isinstance(source_probabilities, dict),
                 f"rows[{index}] requires source action probabilities and conditional EVs")
        expected_action_keys = {str(action) for action in legal_actions}
        _require(set(action_ev) == expected_action_keys and
                 set(source_probabilities) == expected_action_keys,
                 f"rows[{index}] must exactly cover every legal action")
        raw_ev = [action_ev[str(action)] for action in legal_actions]
        raw_source = [source_probabilities[str(action)] for action in legal_actions]
        _require(all(_finite_number(value) for value in raw_ev + raw_source),
                 f"rows[{index}] action EVs and probabilities must be finite JSON numbers")
        ev = {action: float(action_ev[str(action)]) for action in legal_actions}
        source = {action: float(source_probabilities[str(action)]) for action in legal_actions}
        _require(all(math.isfinite(value) for value in ev.values()) and
                 all(math.isfinite(value) and 0.0 <= value <= 1.0 for value in source.values()) and
                 abs(sum(source.values()) - 1.0) <= 1e-9,
                 f"rows[{index}] has invalid EVs or source probabilities")
        candidate_ev = ev[selected]
        source_ev = sum(source[action] * ev[action] for action in legal_actions)
        best_ev = max(ev.values())
        covered_weight += float(weight)
        regret_weighted += float(weight) * (best_ev - candidate_ev)
        delta_weighted += float(weight) * (candidate_ev - source_ev)
        tv_weighted += float(weight) * (1.0 - source[selected])
        covered_rows += 1
    _require(total_weight > 0.0, "held-out rows have no positive reach weight")
    _require(covered_weight > 0.0, "candidate abstained on all positive-reach held-out rows")
    computed = {
        "coverage": covered_weight / total_weight,
        "mean_local_regret_when_covered": regret_weighted / covered_weight,
        "signed_ev_delta_vs_source_when_covered": delta_weighted / covered_weight,
        "mean_total_variation_vs_source_when_covered": tv_weighted / covered_weight,
    }
    claims = candidate["claims"]
    false_claims, unsupported_claims = verify_candidate_claims(claims, computed)
    return {
        "schema": REPORT_SCHEMA,
        "candidate": model["name"],
        "context_sha256": expected_context_sha256,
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
        "uncertainty": "not_estimated_for_finite_fixture",
    }


def evaluate_deterministic_baselines(rows: list[dict[str, Any]], *,
                                     expected_context_sha256: str,
                                     legal_actions: set[int]) -> dict[str, Any]:
    """Evaluate constant-uniform and lowest-action-ID policies on held-out rows."""
    expected_context_sha256 = _digest(expected_context_sha256, "expected_context_sha256")
    _require(isinstance(rows, list) and rows, "rows must be a non-empty list")
    totals = {
        "uniform_legal_action": {"reach": 0.0, "regret": 0.0, "delta": 0.0, "tv": 0.0},
        "lowest_action_id": {"reach": 0.0, "regret": 0.0, "delta": 0.0, "tv": 0.0},
    }
    for index, row in enumerate(rows):
        _require(isinstance(row, dict), f"rows[{index}] must be an object")
        if _digest(row.get("context_sha256"), f"rows[{index}].context_sha256") != expected_context_sha256:
            raise UnsupportedTransferError("held-out row context differs from the declared game context")
        actions = row.get("legal_actions")
        _require(isinstance(actions, list) and
                 all(isinstance(action, int) and not isinstance(action, bool) for action in actions) and
                 len(actions) == len(set(actions)) and set(actions) == legal_actions and actions,
                 f"rows[{index}] legal action support differs from benchmark context")
        weight = row.get("reach_weight")
        _require(_finite_number(weight) and weight >= 0.0,
                 f"rows[{index}].reach_weight must be finite and nonnegative")
        ev_input, source_input = row.get("conditional_action_ev"), row.get("source_probabilities")
        action_keys = {str(action) for action in legal_actions}
        _require(isinstance(ev_input, dict) and isinstance(source_input, dict) and
                 set(ev_input) == action_keys and set(source_input) == action_keys,
                 f"rows[{index}] must exactly cover every legal action")
        raw_values = [*ev_input.values(), *source_input.values()]
        _require(all(_finite_number(value) for value in raw_values),
                 f"rows[{index}] action EVs and probabilities must be finite JSON numbers")
        ev = {action: float(ev_input[str(action)]) for action in legal_actions}
        source = {action: float(source_input[str(action)]) for action in legal_actions}
        _require(all(0.0 <= probability <= 1.0 for probability in source.values()) and
                 abs(sum(source.values()) - 1.0) <= 1e-9,
                 f"rows[{index}] source probabilities are invalid")
        best_ev = max(ev.values())
        source_ev = sum(source[action] * ev[action] for action in legal_actions)
        policies = {
            "uniform_legal_action": {action: 1.0 / len(legal_actions) for action in legal_actions},
            "lowest_action_id": {action: float(action == min(legal_actions)) for action in legal_actions},
        }
        for name, probabilities in policies.items():
            value = sum(probabilities[action] * ev[action] for action in legal_actions)
            totals[name]["reach"] += float(weight)
            totals[name]["regret"] += float(weight) * (best_ev - value)
            totals[name]["delta"] += float(weight) * (value - source_ev)
            totals[name]["tv"] += 0.5 * float(weight) * sum(
                abs(probabilities[action] - source[action]) for action in legal_actions)

    reports = {}
    for name, metrics in totals.items():
        _require(metrics["reach"] > 0.0, "held-out rows have no positive reach weight")
        reports[name] = {
            "coverage": 1.0,
            "mean_local_regret": metrics["regret"] / metrics["reach"],
            "signed_ev_delta_vs_source": metrics["delta"] / metrics["reach"],
            "mean_total_variation_vs_source": metrics["tv"] / metrics["reach"],
            "rows": len(rows),
        }
    return {
        "schema": "pe-strategy-generalization-baselines/v1",
        "context_sha256": expected_context_sha256,
        "independent_best_response": "unsupported",
        "uncertainty": "not_estimated_for_finite_fixture",
        "baselines": reports,
    }
