#!/usr/bin/env python3
"""Build a reproducible bounded report for the #555 strategy study.

This research adapter joins the existing synthetic held-out comparison with a
same-game PLO4 best-response report emitted by the C certifier test. It keeps
the distinct fixtures and their limitations explicit.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys
from typing import Any

from compare_scorecard_fixture import ComparisonError, compare


REPORT_SCHEMA = "pe-strategy-generalization-bounded-study/v2"


class StudyError(ValueError):
    pass


def _read_br_report(report_path: Path) -> dict[str, Any]:
    report_path = report_path.resolve()
    try:
        report = json.loads(report_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        raise StudyError(f"cannot read a valid bounded PLO4 BR report at {report_path}: {error}") from error
    if not isinstance(report, dict) or report.get("schema") != "pe-strategy-generalization-plo4-br/v2":
        raise StudyError("bounded PLO4 BR report has an unsupported schema")
    if report.get("status") != "certified":
        raise StudyError("source and simplified profile must both be certified")
    game = report.get("game")
    source = report.get("source")
    simplified = report.get("simplified")
    if not isinstance(game, dict) or not isinstance(source, dict) or not isinstance(simplified, dict):
        raise StudyError("bounded PLO4 BR report is missing game or policy results")
    hashes = game.get("context_hashes")
    if not isinstance(hashes, list) or len(hashes) != 4 or len(set(hashes)) != 4:
        raise StudyError("bounded PLO4 BR report requires four distinct decision contexts")
    profile_id = report.get("profile_id")
    board_mask = game.get("board_mask")
    board_family = game.get("board_family")
    tree_family = game.get("tree_family")
    range_family = game.get("range_family")
    range_weights = game.get("range_weights")
    range_combo_masks = game.get("range_combo_masks")
    if not all(isinstance(value, str) and value for value in
               (profile_id, board_mask, board_family, tree_family, range_family)):
        raise StudyError("bounded PLO4 BR report is missing profile-family identity")
    if not isinstance(range_weights, list) or len(range_weights) != 4 or any(
        not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0
        for value in range_weights
    ):
        raise StudyError("bounded PLO4 BR range weights must contain four positive finite values")
    if not isinstance(range_combo_masks, list) or len(range_combo_masks) != 4:
        raise StudyError("bounded PLO4 BR report must retain all four concrete range combos")
    try:
        combo_masks = [int(value, 16) for value in range_combo_masks]
        board_bits = int(board_mask, 16)
    except (TypeError, ValueError) as error:
        raise StudyError("bounded PLO4 BR board and combo masks must be hexadecimal") from error
    if len(set(combo_masks)) != 4 or any(
        mask <= 0 or bin(mask).count("1") != 4 for mask in combo_masks
    ):
        raise StudyError("bounded PLO4 BR combo masks must be four distinct four-card hands")
    if any(mask & board_bits for mask in combo_masks):
        raise StudyError("bounded PLO4 BR combo masks must not overlap the board")
    if any(combo_masks[left] & combo_masks[right]
           for left in range(4) for right in range(left + 1, 4)):
        raise StudyError("bounded PLO4 BR combo masks must be card-disjoint")
    for policy in (source, simplified):
        for key in ("nash_conv_chips", "exploitability_chips"):
            value = policy.get(key)
            if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
                raise StudyError(f"bounded PLO4 BR {key} must be finite and nonnegative")
        gaps = policy.get("br_gap_chips")
        if not isinstance(gaps, list) or len(gaps) != 2 or any(
            not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0
            for value in gaps
        ):
            raise StudyError("bounded PLO4 BR gaps must contain two finite nonnegative values")
        if abs(policy["nash_conv_chips"] - sum(gaps)) > 1e-10:
            raise StudyError("bounded PLO4 BR NashConv does not equal the two player gaps")
        if abs(policy["exploitability_chips"] - policy["nash_conv_chips"] * 0.5) > 1e-10:
            raise StudyError("bounded PLO4 BR exploitability does not equal half the NashConv")
    measurement = report.get("measurement")
    if not isinstance(measurement, dict) or measurement.get("sampled") is not False:
        raise StudyError("bounded PLO4 BR must declare deterministic exact evaluation")
    delta = report.get("delta_simplified_minus_source_nash_conv_chips")
    if not isinstance(delta, (int, float)) or not math.isfinite(delta) or abs(
        delta - (simplified["nash_conv_chips"] - source["nash_conv_chips"])
    ) > 1e-10:
        raise StudyError("bounded PLO4 BR comparison delta does not match the policy results")
    return report


def _profile_summary(reports: list[dict[str, Any]]) -> dict[str, Any]:
    deltas = [report["delta_simplified_minus_source_nash_conv_chips"]
              for report in reports]
    source_nashconv = [report["source"]["nash_conv_chips"] for report in reports]
    simplified_nashconv = [report["simplified"]["nash_conv_chips"]
                           for report in reports]

    def summary(values: list[float]) -> dict[str, float]:
        return {
            "minimum": min(values),
            "maximum": max(values),
            "mean": sum(values) / len(values),
        }

    return {
        "profile_count": len(reports),
        "distinct_board_families": len({r["game"]["board_family"] for r in reports}),
        "distinct_range_families": len({r["game"]["range_family"] for r in reports}),
        "distinct_tree_families": len({r["game"]["tree_family"] for r in reports}),
        "source_nash_conv_chips": summary(source_nashconv),
        "simplified_nash_conv_chips": summary(simplified_nashconv),
        "paired_delta_simplified_minus_source_nash_conv_chips": summary(deltas),
        "profiles_where_simplified_is_worse": sum(value > 0.0 for value in deltas),
        "profiles_where_simplified_is_better": sum(value < 0.0 for value in deltas),
        "profiles_tied": sum(value == 0.0 for value in deltas),
        "uncertainty": (
            "descriptive min/max across the declared finite fixture profiles; "
            "not a confidence interval or population estimate"
        ),
    }


def build_report(tool: Path, br_report_paths: list[Path], root: Path) -> dict[str, Any]:
    try:
        comparison = compare(tool, root)
    except (ComparisonError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise StudyError(f"held-out comparison failed: {error}") from error
    br_reports = [_read_br_report(path) for path in br_report_paths]
    if len(br_reports) < 3:
        raise StudyError("at least three independent PLO4 profile reports are required")
    for field in ("profile_id",):
        values = [report[field] for report in br_reports]
        if len(set(values)) != len(values):
            raise StudyError(f"PLO4 profile reports must have distinct {field} values")
    for field in ("board_mask", "board_family", "range_family"):
        values = [report["game"][field] for report in br_reports]
        if len(set(values)) != len(values):
            raise StudyError(f"PLO4 profile reports must vary {field}")
    all_contexts = [context for report in br_reports
                    for context in report["game"]["context_hashes"]]
    if len(set(all_contexts)) != len(all_contexts):
        raise StudyError("PLO4 profile reports must have disjoint context identities")
    profile_summary = _profile_summary(br_reports)
    scorecard_loss = comparison["results"]["integer_scorecard"]["mean_local_ev_loss_when_covered"]
    constant_loss = comparison["results"]["constant_action_selected_on_training_ev"][
        "mean_local_ev_loss_when_covered"
    ]
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; deterministic evaluators; bounded synthetic fixtures",
        "heldout_comparison": comparison,
        "same_game_best_response": {
            "profiles": br_reports,
            "profile_summary": profile_summary,
            "scope": (
                "three bounded exact PLO4 river profiles with distinct board, range, "
                "and decision-context identities; same fold/call tree family"
            ),
        },
        "generalization": {
            "in_domain": {
                "status": "measured_on_synthetic_heldout_rows",
                "scope": comparison["fixture"]["scope"],
                "coverage": comparison["results"]["integer_scorecard"]["coverage"],
                "scorecard_mean_local_ev_loss": scorecard_loss,
                "simpler_constant_mean_local_ev_loss": constant_loss,
            },
            "out_of_domain": {
                "status": "unsupported",
                "reason": (
                    "the scorecard held-out comparison remains one exact flop context; "
                    "the independent river profiles do not establish cross-context transfer"
                ),
            },
            "uncertainty": {
                "within_profile_br": "zero_sampling_uncertainty_exact_deterministic_evaluation",
                "across_profile_br": profile_summary["uncertainty"],
                "across_heldout_rows": "not_estimated_for_tiny_fixture",
            },
            "bounded_profile_br": profile_summary,
        },
        "llm_candidate_generation": {
            "typed_offline_replay": "available_in_candidate_replay_module",
            "real_model_experiment": "not_run_no_model_or_user_configuration_supplied",
            "production_decision": "NO_GO",
            "reason": (
                "no real-model evidence is available, and the scorecard ties the cheaper "
                "training-selected constant baseline on this fixture"
            ),
        },
        "limitations": [
            "The four-row scorecard comparison and the bounded PLO4 river profiles are separate fixtures.",
            "The BR profiles use a shared fold/call tree family and do not test cross-context transfer.",
            "Each BR fixture has two two-combo ranges, one board and one declared bet size.",
            "No OOD transfer or population-level exploitability claim is made.",
            "A real LLM experiment and solver-generated held-out PLO profiles remain outstanding.",
        ],
        "runtime_dependencies_added": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--br-report", type=Path, nargs="+", required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = build_report(args.tool, args.br_report, args.root)
        encoded = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(encoded, encoding="utf-8")
        print(encoded, end="")
        return 0
    except (StudyError, OSError, TypeError, KeyError) as error:
        print(f"strategy-generalization-study: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
