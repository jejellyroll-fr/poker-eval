#!/usr/bin/env python3
"""Reproduce the bounded scorecard/rule/constant baseline comparison (#554).

The poker-eval CLI remains the authoritative evaluator. This offline script
orchestrates its held-out scorecard and dominance-rule reports, then computes
a train-selected constant-action baseline from the same versioned CSV rows.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
from pathlib import Path
import subprocess  # nosec B404: a fixed repository CLI is invoked without a shell
import sys
from typing import Any


REPORT_SCHEMA = "pe-strategy-scorecard-comparison/v1"
EV_PROVENANCE = "sha256:0000000000000000000000000000000000000000000000000000000000000014"
SCORECARD_PREDICATES = "0x0400000400000000"


class ComparisonError(ValueError):
    pass


def _read_versioned_csv(path: Path) -> tuple[str, list[dict[str, str]]]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise ComparisonError(f"cannot read {path}: {error}") from error
    if len(lines) < 3:
        raise ComparisonError(f"{path} is not a versioned CSV")
    version = next(csv.reader([lines[0]]))
    if len(version) != 2 or version[0] != "schema":
        raise ComparisonError(f"{path} has no schema marker")
    return version[1], list(csv.DictReader(lines[1:]))


def _sha256(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def _finite(value: str, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ComparisonError(f"{label} must be a finite number") from error
    if not math.isfinite(number):
        raise ComparisonError(f"{label} must be a finite number")
    return number


def _vector(value: str, label: str) -> list[float]:
    if not isinstance(value, str) or not value:
        raise ComparisonError(f"{label} is missing")
    return [_finite(item, label) for item in value.split("|")]


def _rows(path: Path) -> list[dict[str, Any]]:
    schema, raw_rows = _read_versioned_csv(path)
    if schema != "pe-strategy-rule-rows/v1" or not raw_rows:
        raise ComparisonError(f"{path} must contain pe-strategy-rule-rows/v1 rows")
    rows = []
    for index, row in enumerate(raw_rows):
        reach = _finite(row.get("reach_weight", ""), f"{path} row {index} reach_weight")
        if reach < 0.0:
            raise ComparisonError(f"{path} row {index} reach_weight must be nonnegative")
        probabilities = _vector(row.get("action_probabilities", ""),
                                f"{path} row {index} action_probabilities")
        ev = _vector(row.get("conditional_action_ev", ""),
                     f"{path} row {index} conditional_action_ev")
        if len(probabilities) != 2 or len(ev) != 2:
            raise ComparisonError("the bounded comparison requires exactly two actions per row")
        if (any(value < 0.0 or value > 1.0 for value in probabilities) or
                abs(sum(probabilities) - 1.0) > 1e-9):
            raise ComparisonError(f"{path} row {index} has invalid source probabilities")
        rows.append({"reach": reach, "probabilities": probabilities, "ev": ev})
    if not any(row["reach"] > 0.0 for row in rows):
        raise ComparisonError(f"{path} has no positive-reach support")
    return rows


def _constant_baseline(training: list[dict[str, Any]], heldout: list[dict[str, Any]]) -> dict[str, Any]:
    action_mass = [0.0, 0.0]
    source_action_mass = [0.0, 0.0]
    training_weight = sum(row["reach"] for row in training)
    if training_weight <= 0.0:
        raise ComparisonError("training rows have no positive reach")
    for row in training:
        for action in (0, 1):
            action_mass[action] += row["reach"] * row["ev"][action]
            source_action_mass[action] += row["reach"] * row["probabilities"][action]
    action = 0 if action_mass[0] >= action_mass[1] else 1

    total_weight = covered_weight = regret = delta = tv = 0.0
    for row in heldout:
        reach = row["reach"]
        source_ev = sum(row["probabilities"][a] * row["ev"][a] for a in (0, 1))
        chosen_ev = row["ev"][action]
        total_weight += reach
        covered_weight += reach
        regret += reach * (max(row["ev"]) - chosen_ev)
        delta += reach * (chosen_ev - source_ev)
        tv += reach * (1.0 - row["probabilities"][action])
    if total_weight <= 0.0:
        raise ComparisonError("held-out rows have no positive reach")
    return {
        "policy": "constant_action_selected_by_training_conditional_ev",
        "action_id": action,
        "coverage": covered_weight / total_weight,
        "mean_local_ev_loss_when_covered": regret / covered_weight,
        "signed_policy_minus_source_ev_when_covered": delta / covered_weight,
        "frequency_total_variation_when_covered": tv / covered_weight,
        "training_action_mean_ev": [value / training_weight for value in action_mass],
        "training_source_action_mass": source_action_mass,
        "training_source_majority_action": (
            0 if source_action_mass[0] >= source_action_mass[1] else 1
        ),
    }


def _run_json(tool: Path, arguments: list[str], label: str) -> dict[str, Any]:
    try:
        # All CLI options are constructed above from fixed choices and trusted
        # fixture paths; shell parsing is deliberately disabled.
        result = subprocess.run(["pe-strategy-rules", *arguments], executable=str(tool),
                                capture_output=True, text=True, check=False,
                                timeout=60)  # nosec B603, B607: executable is an absolute validated build path
    except subprocess.TimeoutExpired as error:
        raise ComparisonError(f"{label} command exceeded its 60-second budget") from error
    if result.returncode != 0:
        raise ComparisonError(f"{label} command failed ({result.returncode}): {result.stderr.strip()}")
    try:
        report = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise ComparisonError(f"{label} did not emit JSON: {error}") from error
    if not isinstance(report, dict):
        raise ComparisonError(f"{label} output must be a JSON object")
    return report


def compare(tool: Path, root: Path) -> dict[str, Any]:
    tool = tool.resolve()
    if tool.name not in {"pe-strategy-rules", "pe-strategy-rules.exe"} or not tool.is_file():
        raise ComparisonError("--tool must point to the built pe-strategy-rules executable")
    root = root.resolve()
    fixtures = root / "tests" / "fixtures"
    context = fixtures / "strategy_scorecard_context.csv"
    training_path = fixtures / "strategy_scorecard_rows.csv"
    heldout_path = fixtures / "strategy_scorecard_heldout_rows.csv"
    _, context_rows = _read_versioned_csv(context)
    if len(context_rows) != 1:
        raise ComparisonError("bounded scorecard comparison requires exactly one frozen context")
    context_hash = context_rows[0].get("decision_context_hash")
    training, heldout = _rows(training_path), _rows(heldout_path)
    if _sha256(training_path) == _sha256(heldout_path):
        raise ComparisonError("training and held-out rows must be distinct exports")

    common = [
        "--context-csv", str(context), "--rows-csv", str(training_path),
        "--conditional-ev-provenance", EV_PROVENANCE, "--feature-dimensions", "0x400",
    ]
    scorecard_command = common + [
        "--heldout-context-csv", str(context), "--heldout-rows-csv", str(heldout_path),
        "--heldout-split-id", "issue554-shared-context-heldout",
        "--scorecard", "--scorecard-predicates", SCORECARD_PREDICATES,
        "--scorecard-max-predicates", "1", "--scorecard-max-abs-points", "1",
        "--scorecard-max-total-point-magnitude", "1",
        "--scorecard-min-ev-support-combos", "1", "--scorecard-min-ev-support-weight", "1",
        "--scorecard-threshold-min", "-1", "--scorecard-threshold-max", "1",
        "--scorecard-tie-action", "0", "--scorecard-min-ev-coverage", "1",
        "--scorecard-max-states", "100",
    ]
    rules_command = common + [
        "--heldout-rows-csv", str(heldout_path),
        "--heldout-split-id", "issue554-shared-context-heldout",
        "--max-criteria", "1", "--max-candidates", "1000", "--max-rules", "1",
        "--mode", "dominant", "--sweep-dominance-fractions", "0.1,0.5,0.9",
        "--sweep-weight-ev-loss", "1", "--sweep-weight-uncovered", "1",
        "--sweep-weight-frequency-tv", "0", "--sweep-weight-complexity", "0.01",
        "--sweep-min-coverage", "1", "--sweep-max-total-variation", "1",
        "--sweep-max-rules", "1", "--sweep-max-rule-complexity", "1",
    ]
    scorecard_report = _run_json(tool, scorecard_command, "scorecard")
    rules_report = _run_json(tool, rules_command, "dominance rule sweep")
    if scorecard_report.get("schema") != "pe-strategy-scorecard/v1" or scorecard_report.get("status") != "complete":
        raise ComparisonError("scorecard search is incomplete")
    if rules_report.get("schema") != "pe-strategy-rule-sweep/v2" or rules_report.get("status") != "complete":
        raise ComparisonError("dominance rule sweep is incomplete")
    if scorecard_report["source"]["context_hash"] != context_hash or rules_report["decision_context_hash"] != context_hash:
        raise ComparisonError("candidate reports do not match the frozen decision context")
    scorecard_split = scorecard_report["heldout_validation"]
    if scorecard_split.get("status") != "complete":
        raise ComparisonError("held-out scorecard evaluation is incomplete")
    if rules_report["evaluation_split"].get("kind") != "held_out":
        raise ComparisonError("dominance rules were not evaluated on held-out rows")
    selected_rules = [point for point in rules_report["points"] if point.get("selected")]
    if len(selected_rules) != 1:
        raise ComparisonError("dominance sweep must select exactly one comparable rule point")
    rule_point = selected_rules[0]
    rule_comparison = rule_point["comparison_to_baseline"]
    if not rule_comparison.get("matched_coverage") or not rule_comparison.get("matched_complexity"):
        raise ComparisonError("dominance comparison is not complexity/coverage matched")

    scorecard_complexity = scorecard_report["scorecard"]["complexity"]
    scorecard_complexity_units = (scorecard_complexity["predicate_count"] +
                                  scorecard_complexity["point_magnitude"] +
                                  scorecard_complexity["exceptions"] +
                                  scorecard_complexity["priority"])
    rule_complexity_units = rule_point["qualifying_rules"] + rule_point["predicate_dimensions"]
    scorecard_coverage = scorecard_split["policy_coverage"]
    rule_coverage = rule_point["covered_reach_fraction"]
    same_heldout_rows = (
        scorecard_report["evaluation_split"]["rows_sha256"] ==
        rules_report["evaluation_split"]["rows_sha256"]
    )
    if not same_heldout_rows:
        raise ComparisonError("scorecard and dominance rule used different held-out rows")
    if (scorecard_complexity_units != rule_complexity_units or
            abs(scorecard_coverage - rule_coverage) > 1e-12):
        raise ComparisonError("scorecard and dominance rule do not have matched complexity and coverage")

    constant = _constant_baseline(training, heldout)
    scorecard_loss = scorecard_split["mean_local_ev_loss_when_covered"]
    rule_loss = rule_point["conditional_ev_rule_loss_per_reach"]
    constant_loss = constant["mean_local_ev_loss_when_covered"]
    report = {
        "schema": REPORT_SCHEMA,
        "fixture": {
            "kind": "synthetic_bounded_plo4_flop_context",
            "scope": "four weighted hand rows in one exact decision context",
            "training_rows": len(training),
            "heldout_rows": len(heldout),
            "decision_context_sha256": context_hash,
            "training_rows_sha256": scorecard_report["training_rows_sha256"],
            "heldout_rows_sha256": scorecard_report["evaluation_split"]["rows_sha256"],
            "holdout": "disjoint hand rows; board/tree/context held fixed",
            "uncertainty": "not_estimated_for_tiny_synthetic_fixture",
            "global_exploitability": "not_evaluated_in_this_CLI_comparison",
        },
        "comparison_contract": {
            "local_ev_units": "source conditional action EV units",
            "complexity_scorecard": "predicate_count + point_magnitude + exceptions + priority",
            "complexity_rules": "qualifying_rule_count + predicate_dimensions",
            "maximum_complexity_budget_units": max(scorecard_complexity_units,
                                                      rule_complexity_units),
            "constant_baseline_complexity_units": 0,
            "constant_baseline_complexity_note": (
                "the constant action is evaluated under the same complexity budget; "
                "its realized complexity is zero and therefore remains a cheaper point"
            ),
            "matched_coverage": True,
            "matched_complexity": True,
            "same_maximum_complexity_budget": True,
            "heldout_rows_sha256_equal": same_heldout_rows,
        },
        "results": {
            "integer_scorecard": {
                "complexity_units": scorecard_complexity_units,
                "coverage": scorecard_coverage,
                "mean_local_ev_loss_when_covered": scorecard_loss,
                "signed_scorecard_minus_source_when_covered":
                    scorecard_split["signed_scorecard_minus_source_when_covered"],
                "frequency_total_variation_when_covered":
                    scorecard_split["frequency_total_variation_when_covered"],
            },
            "dominance_rule_sweep": {
                "complexity_units": rule_complexity_units,
                "coverage": rule_coverage,
                "dominance_fraction": rule_point["minimum_dominant_combo_fraction"],
                "mean_local_ev_loss_when_covered": rule_loss,
                "signed_rule_minus_source_when_covered":
                    rule_point["conditional_ev_source_delta_per_reach"],
                "frequency_total_variation_when_covered":
                    rule_point["covered_weighted_total_variation"],
            },
            "constant_action_selected_on_training_ev": constant,
        },
        "findings": {
            "positive_vs_complexity_matched_dominance_rule": scorecard_loss < rule_loss,
            "loss_reduction_vs_dominance_rule": rule_loss - scorecard_loss,
            "negative_vs_training_selected_constant_action":
                abs(scorecard_loss - constant_loss) <= 1e-12,
            "scorecard_improves_over_constant_action": scorecard_loss < constant_loss - 1e-12,
        },
        "bounded_same_game_br": {
            "status": "covered_by_existing_test_fixture",
            "test": "test_pe_strategy_scorecard:check_scorecard_profile_uses_independent_plo4_br",
            "scope": "four private combos per two players; scorecard profile is evaluated by exact PLO4 best responses",
            "result_written_to_artifact": False,
        },
        "runtime_dependencies_added": [],
    }
    if report["comparison_contract"]["heldout_rows_sha256_equal"] is not True:
        raise ComparisonError("scorecard and rule reports consumed different held-out exports")
    if not report["findings"]["positive_vs_complexity_matched_dominance_rule"]:
        raise ComparisonError("scorecard did not improve over the matched dominance rule fixture")
    if not report["findings"]["negative_vs_training_selected_constant_action"]:
        raise ComparisonError("fixture should retain the negative constant-action result")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = compare(args.tool, args.root)
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (ComparisonError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        print(f"scorecard-comparison: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
