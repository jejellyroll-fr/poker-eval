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
import os
from pathlib import Path
import subprocess  # nosec B404: invokes validated repository executables
import sys
import tempfile
from typing import Any

from compare_scorecard_fixture import ComparisonError, compare


REPORT_SCHEMA = "pe-strategy-generalization-bounded-study/v1"


class StudyError(ValueError):
    pass


def _read_br_report(executable: Path) -> dict[str, Any]:
    executable = executable.resolve()
    if not executable.is_file() or executable.name not in {
        "test_pe_strategy_scorecard",
        "test_pe_strategy_scorecard.exe",
    }:
        raise StudyError("--br-test must point to test_pe_strategy_scorecard")
    with tempfile.TemporaryDirectory(prefix="pe-issue555-") as temp_dir:
        report_path = Path(temp_dir) / "plo4-br.json"
        environment = os.environ.copy()
        environment["PE_STRATEGY_GENERALIZATION_BR_REPORT"] = str(report_path)
        try:
            result = subprocess.run([str(executable)], env=environment,
                                    capture_output=True, text=True, check=False,
                                    timeout=120)  # nosec B603: validated build target, no shell
        except subprocess.TimeoutExpired as error:
            raise StudyError("bounded PLO4 BR test exceeded its 120-second budget") from error
        if result.returncode != 0:
            raise StudyError(
                f"bounded PLO4 BR test failed ({result.returncode}): {result.stderr.strip()}"
            )
        try:
            report = json.loads(report_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeError, json.JSONDecodeError) as error:
            raise StudyError(f"bounded PLO4 BR test emitted no valid report: {error}") from error
    if not isinstance(report, dict) or report.get("schema") != "pe-strategy-generalization-plo4-br/v1":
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


def build_report(tool: Path, br_test: Path, root: Path) -> dict[str, Any]:
    try:
        comparison = compare(tool, root)
    except (ComparisonError, OSError, KeyError, TypeError, json.JSONDecodeError) as error:
        raise StudyError(f"held-out comparison failed: {error}") from error
    br_report = _read_br_report(br_test)
    scorecard_loss = comparison["results"]["integer_scorecard"]["mean_local_ev_loss_when_covered"]
    constant_loss = comparison["results"]["constant_action_selected_on_training_ev"][
        "mean_local_ev_loss_when_covered"
    ]
    return {
        "schema": REPORT_SCHEMA,
        "protocol": "offline; deterministic evaluators; bounded synthetic fixtures",
        "heldout_comparison": comparison,
        "same_game_best_response": br_report,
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
                "reason": "only one exact board/tree/context family is measured; no compatible transfer set exists",
            },
            "uncertainty": {
                "within_bounded_br": "zero_sampling_uncertainty_exact_deterministic_evaluation",
                "across_rows_or_contexts": "not_estimated_for_tiny_fixture_and_single_board_tree",
            },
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
            "The four-row scorecard comparison and the bounded PLO4 river BR are separate fixtures.",
            "The BR result is limited to the declared two-combo ranges, one board, one tree and one bet size.",
            "No OOD transfer or population-level exploitability claim is made.",
            "A real LLM experiment and diverse resolved PLO profiles remain outstanding.",
        ],
        "runtime_dependencies_added": [],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tool", type=Path, required=True)
    parser.add_argument("--br-test", type=Path, required=True)
    parser.add_argument("--root", type=Path, default=Path(__file__).resolve().parents[2])
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = build_report(args.tool, args.br_test, args.root)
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
