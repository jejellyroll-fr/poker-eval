#!/usr/bin/env python3
"""Join verified native solver rows with resolved rule policies for root EV."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import subprocess  # nosec B404: invokes the validated local native evaluator without a shell
import sys
import tempfile
from pathlib import Path
from typing import Any

from research.strategy_knowledge.adapter import BundleError, load_native_inputs
from research.population_calibration.root_policy_rows import CampaignError, run_campaign
from research.population_calibration.validate_observations import validate_dataset


def fail(message: str) -> None:
    raise CampaignError(message)


def read_json(path: Path, label: str) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read {label}: {error}")
    if not isinstance(value, dict):
        fail(f"{label} must be a JSON object")
    return value, raw


def read_jsonl(path: Path, label: str) -> tuple[list[dict[str, Any]], bytes]:
    try:
        raw = path.read_bytes()
        values = [json.loads(line) for line in raw.decode("utf-8").splitlines()
                  if line.strip()]
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read {label}: {error}")
    if not values or any(not isinstance(value, dict) for value in values):
        fail(f"{label} contains no valid JSON objects")
    return values, raw


def digest(path: Path) -> str:
    return "sha256:" + hashlib.sha256(path.read_bytes()).hexdigest()


def build_observed_policy_input(campaign: dict[str, Any],
                                observations_path: Path) -> tuple[str, dict[str, Any]]:
    try:
        raw = observations_path.read_bytes()
        dataset = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read population observation dataset: {error}")
    try:
        validate_dataset(dataset)
    except ValueError as error:
        fail(f"population observation dataset failed validation: {error}")
    records = dataset.get("observations")
    if not isinstance(records, list) or len(records) != 1:
        fail("native root impact requires exactly one population observation context")
    observation = records[0]
    if observation.get("solver_decision_context_sha256") != campaign["context_sha256"]:
        fail("observation lacks an exact declared binding to the native decision context")
    actions = campaign["actions"]
    legal_actions = observation.get("legal_actions")
    if (not isinstance(legal_actions, list) or
            [action.get("id") for action in legal_actions] != actions or
            [action.get("solver_descriptor") for action in legal_actions] != actions):
        fail("observation solver descriptors/order do not match native semantic actions")
    observation_context = observation.get("context", {})
    if observation_context.get("variant") != "plo4":
        fail("native PLO4 root impact cannot join an observation from another variant")
    solver_rows_source = next(
        item for item in campaign["sources"] if item["role"] == "solver_reach")
    try:
        with Path(solver_rows_source["path"]).open(encoding="utf-8") as native_rows:
            first_native_row = json.loads(next(native_rows))
    except (OSError, UnicodeError, json.JSONDecodeError, IndexError) as error:
        fail(f"cannot verify native observation context dimensions: {error}")
    native_context = first_native_row.get("decision_context")
    if (not isinstance(native_context, dict) or
            observation_context.get("table_size") != native_context.get("seat_count")):
        fail("observation table size differs from the native decision context")

    counts = observation["observed_counts"]
    scenarios = campaign["scenarios"]
    if len(scenarios) != 1:
        fail("native observation fit currently requires one frozen native solver profile")
    rows = scenarios[0]["rows"]
    lines = [
        "pe-population-observed-policy-rows-input/v1",
        f"context_sha256\t{campaign['context_sha256']}",
        f"legal_actions_sha256\t{campaign['legal_actions_sha256']}",
        f"opportunities\t{observation['opportunities']}",
        f"prior_per_action\t{dataset['uncertainty']['prior_per_action']:.17g}",
        f"confidence_level\t{dataset['uncertainty']['confidence_level']:.17g}",
        "action_ids\t" + "|".join(actions),
        "observed_counts\t" + "|".join(str(counts[action]) for action in actions),
        f"row_count\t{len(rows)}",
    ]
    for row in rows:
        encode = lambda key: "|".join(f"{value:.17g}" for value in row[key].values())
        lines.append("\t".join((
            "row", row["row_id"], f"{row['range_weight']:.17g}",
            f"{row['baseline_root_reach']:.17g}",
            f"{row['candidate_root_reach']:.17g}",
            encode("baseline_policy"), encode("candidate_policy"),
        )))
    artifact_sha256 = "sha256:" + hashlib.sha256(raw).hexdigest()
    campaign["sources"].append({
        "id": "population_observations", "role": "population_observations",
        "path": str(observations_path.resolve()), "sha256": artifact_sha256,
    })
    metadata = {
        "dataset_id": dataset["dataset_id"],
        "artifact_sha256": artifact_sha256,
        "observation_context_sha256": observation["context_sha256"],
        "solver_decision_context_sha256": campaign["context_sha256"],
        "context_binding": "dataset_declared_native_context_hash",
        "opportunity_definition": observation["opportunity_definition"],
        "opportunities": observation["opportunities"],
        "observed_counts": counts,
        "source_kind": dataset["source"]["kind"],
        "selection": dataset["selection"],
    }
    return "\n".join(lines) + "\n", metadata


def run_observed_policy_fit(input_text: str, evaluator: Path,
                            context_hash: str, actions: list[str]) -> dict[str, Any]:
    evaluator = evaluator.resolve()
    if not evaluator.is_file():
        fail(f"observed policy-row evaluator does not exist: {evaluator}")
    with tempfile.TemporaryDirectory(prefix="pe-native-observed-policy-") as temporary:
        input_path = Path(temporary) / "observation-fit.tsv"
        input_path.write_text(input_text, encoding="utf-8")
        executable_name = ("pe-population-observed-rows.exe" if os.name == "nt"
                           else "pe-population-observed-rows")
        try:
            completed = subprocess.run(  # nosec B603, B607: absolute validated executable
                [executable_name, str(input_path)], executable=str(evaluator),
                capture_output=True, text=True, check=False, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as error:
            fail(f"cannot complete observed policy-row evaluation: {error}")
        if completed.returncode != 0:
            fail(f"observed policy-row evaluator rejected the input: {completed.stderr.strip()}")
        try:
            result = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            fail(f"observed policy-row evaluator returned invalid JSON: {error}")
    if (result.get("schema") != "pe-population-observed-policy-rows-result/v1" or
            result.get("context_sha256") != context_hash or
            result.get("action_ids") != actions):
        fail("observed policy-row output does not match the native context/actions")
    return result


def close_vector(left: Any, right: Any, label: str) -> list[float]:
    if (not isinstance(left, list) or not isinstance(right, (list, tuple)) or
            len(left) != len(right)):
        fail(f"{label} action vector is incomplete")
    result: list[float] = []
    for lhs, rhs in zip(left, right):
        if (isinstance(lhs, bool) or not isinstance(lhs, (int, float)) or
                not math.isfinite(float(lhs)) or
                not math.isclose(float(lhs), float(rhs), rel_tol=1e-12, abs_tol=1e-12)):
            fail(f"{label} does not match the frozen native solver row")
        result.append(float(lhs))
    return result


def build_native_campaign(
    source_report_path: Path, analysis_rows_path: Path,
    rule_report_path: Path, rule_rows_path: Path,
    resolved_policy_rows_path: Path, *, uncertainty_multiplier: float,
) -> dict[str, Any]:
    if (isinstance(uncertainty_multiplier, bool) or
            not isinstance(uncertainty_multiplier, (int, float)) or
            not math.isfinite(float(uncertainty_multiplier)) or
            not 0.0 <= float(uncertainty_multiplier) <= 100.0):
        fail("uncertainty_multiplier must be finite and between 0 and 100")
    report, report_bytes = read_json(source_report_path, "native solution report")
    native_lines, analysis_bytes = read_jsonl(analysis_rows_path, "native analysis rows")
    policy_lines, policy_bytes = read_jsonl(resolved_policy_rows_path,
                                             "resolved strategy policy rows")
    try:
        native = load_native_inputs(
            source_report_path, analysis_rows_path, rule_report_path,
            rule_rows_path, feature_schema_revision="native-row-v1",
            holdout_description="same-context frozen-policy paired root analysis",
        )
    except BundleError as error:
        fail(f"native solver/rule evidence failed validation: {error}")

    summary = report.get("strategy_analysis")
    if not isinstance(summary, dict) or report.get("schema") not in {
            "pe-solution-report/v9", "pe-solution-report/v10"}:
        fail("unsupported native solution report")
    exact_weight_status = "exact_traversal_for_supplied_game_and_context_artifacts_verified"
    if (native.source.weight_semantics_status != exact_weight_status or
            native.source.weight_kind == "unit_fallback_unverified"):
        fail("native root impact requires exact verified traversal reach weights")
    if native.source.rows_read == 0 or native.source.rows_read != len(native.observations):
        fail("native report and analysis-row coverage disagree")
    if native.source.rows_with_ev != native.source.rows_read or not summary.get(
            "conditional_ev_provenance_sha256"):
        fail("every native row must carry conditional action EV evidence")
    if len(native_lines) != native.source.rows_read:
        fail("native JSONL row count does not match the report")

    manifest = policy_lines[0]
    if (manifest.get("schema") != "pe-strategy-policy-rows/v1" or
            manifest.get("decision_context_hash") != native.context.decision_context_hash or
            manifest.get("source_policy_sha256") != native.source.solution_sha256 or
            manifest.get("source_rows_sha256") != native.rules.source_rows_sha256 or
            manifest.get("row_count") != len(native.observations) or
            manifest.get("action_count") != len(native.context.legal_actions) or
            manifest.get("fallback") != "source_policy" or
            len(policy_lines) != len(native.observations) + 1):
        fail("resolved policy-row manifest does not match the native rule evaluation")
    action_ids = [action.descriptor for action in native.context.legal_actions]
    source_path_digests = {
        "solver_report": digest(source_report_path),
        "native_analysis_rows": "sha256:" + hashlib.sha256(analysis_bytes).hexdigest(),
        "rule_report": digest(rule_report_path),
        "rule_source_rows": digest(rule_rows_path),
        "resolved_policy_rows": "sha256:" + hashlib.sha256(policy_bytes).hexdigest(),
    }
    source_ids = ["solver_report", "solver_profile", "solver_reach",
                  "baseline_policy", "candidate_policy", "native_analysis_rows",
                  "conditional_ev", "rule_source_rows", "rule_report"]
    sources = [
        {"id": "solver_report", "role": "decision_context",
         "path": str(source_report_path.resolve()), "sha256": source_path_digests["solver_report"]},
        {"id": "solver_profile", "role": "solver_profile",
         "path": str(source_report_path.resolve()), "sha256": source_path_digests["solver_report"]},
        {"id": "solver_reach", "role": "solver_reach",
         "path": str(analysis_rows_path.resolve()), "sha256": source_path_digests["native_analysis_rows"]},
        {"id": "baseline_policy", "role": "baseline_policy",
         "path": str(analysis_rows_path.resolve()), "sha256": source_path_digests["native_analysis_rows"]},
        {"id": "candidate_policy", "role": "candidate_policy",
         "path": str(resolved_policy_rows_path.resolve()), "sha256": source_path_digests["resolved_policy_rows"]},
        {"id": "native_analysis_rows", "role": "native_analysis_rows",
         "path": str(analysis_rows_path.resolve()), "sha256": source_path_digests["native_analysis_rows"]},
        {"id": "conditional_ev", "role": "conditional_ev",
         "path": str(analysis_rows_path.resolve()), "sha256": source_path_digests["native_analysis_rows"]},
        {"id": "rule_source_rows", "role": "range_reach",
         "path": str(rule_rows_path.resolve()), "sha256": source_path_digests["rule_source_rows"]},
        {"id": "rule_report", "role": "strategy_rows",
         "path": str(rule_report_path.resolve()), "sha256": source_path_digests["rule_report"]},
    ]
    rows = []
    total_reach = native.source.reach_weight_sum
    if not math.isfinite(total_reach) or total_reach <= 0.0:
        fail("native source has no positive verified reach mass")
    for index, (native_row, policy_row, observation) in enumerate(zip(
            native_lines, policy_lines[1:], native.observations)):
        if (native_row.get("schema") != "pe-strategy-analysis-row/v1" or
                native_row.get("context_identity_status") != "component_artifacts_verified" or
                native_row.get("weight_semantics_status") != exact_weight_status or
                native_row.get("conditional_action_ev_available") is not True or
                native_row.get("ev_source_digest_verified") is not True):
            fail(f"native row {index} lacks verified context, reach, or EV provenance")
        expected_hand_id = f"0x{observation.hand_mask:016x}"
        if (native_row.get("ordinal") != index or policy_row.get("ordinal") != index or
                policy_row.get("schema") != "pe-strategy-policy-row/v1" or
                native_row.get("hand_id") != expected_hand_id or
                policy_row.get("hand_id") != expected_hand_id or
                policy_row.get("decision_context_hash") != native.context.decision_context_hash or
                policy_row.get("source_policy_sha256") != native.source.solution_sha256 or
                policy_row.get("source_rows_sha256") != native.rules.source_rows_sha256):
            fail(f"candidate policy row {index} is not aligned with its native hand row")
        if (policy_row.get("conflict") is not False or
                not isinstance(policy_row.get("rule_applied"), bool)):
            fail(f"candidate policy row {index} has unresolved rule conflicts")
        if not math.isclose(float(policy_row.get("reach_weight", math.nan)),
                            observation.reach_weight, rel_tol=1e-12, abs_tol=1e-12):
            fail(f"candidate policy row {index} changed the native reach weight")
        source_vector = native_row["action_probabilities"]
        native_actions = [item.get("action") for item in source_vector]
        if native_actions != action_ids:
            fail("native action order differs from the resolved policy artifact")
        source_policy = close_vector(policy_row.get("source_action_probabilities"),
                                     observation.action_probabilities,
                                     f"row {index} source policy")
        candidate_policy = policy_row.get("candidate_action_probabilities")
        if (not isinstance(candidate_policy, list) or len(candidate_policy) != len(action_ids) or
                any(isinstance(item, bool) or not isinstance(item, (int, float)) or
                    not math.isfinite(float(item)) for item in candidate_policy)):
            fail(f"candidate policy row {index} has an invalid action vector")
        action_evs = close_vector(
            policy_row.get("conditional_action_ev"),
            [item.get("conditional_action_ev") for item in source_vector],
            f"row {index} conditional EV")
        if native_row.get("conditional_action_ev_provenance_sha256") != \
                summary.get("conditional_ev_provenance_sha256"):
            fail(f"native row {index} EV provenance differs from the report")
        errors: dict[str, float] = {}
        for action_row in source_vector:
            if "standard_error" in action_row:
                errors[action_row["action"]] = float(action_row["standard_error"])
        row = {
            "row_id": expected_hand_id,
            "range_weight": observation.reach_weight / total_reach,
            "baseline_root_reach": 1.0,
            "candidate_root_reach": 1.0,
            "baseline_policy": dict(zip(action_ids, source_policy)),
            "candidate_policy": dict(zip(action_ids, map(float, candidate_policy))),
            "action_ev": dict(zip(action_ids, action_evs)),
            "source_ids": source_ids,
        }
        if len(errors) == len(action_ids):
            row["standard_errors"] = errors
        rows.append(row)

    model_hash = native.source.solution_sha256
    campaign = {
        "schema": "pe-population-root-impact-rows/v1",
        "campaign_id": "native-rule-root-impact",
        "context_sha256": native.context.decision_context_hash,
        "legal_actions_sha256": native.context.hashes["legal_actions"],
        "uncertainty_multiplier": uncertainty_multiplier,
        "actions": action_ids,
        "sources": sources,
        "scenarios": [{"model_sha256": model_hash, "weight": 1.0,
                       "model_split": "in_domain", "opportunity_mass": total_reach,
                       "rows": rows}],
    }
    return campaign


def run_native_campaign(
    source_report_path: Path, analysis_rows_path: Path,
    rule_report_path: Path, rule_rows_path: Path,
    resolved_policy_rows_path: Path, evaluator: Path, *,
    uncertainty_multiplier: float,
    observations_path: Path | None = None,
    observation_evaluator: Path | None = None,
) -> dict[str, Any]:
    campaign = build_native_campaign(
        source_report_path, analysis_rows_path, rule_report_path, rule_rows_path,
        resolved_policy_rows_path, uncertainty_multiplier=uncertainty_multiplier)
    observed_fit_input = None
    observed_fit_metadata = None
    if observations_path is not None:
        if observation_evaluator is None:
            fail("--frequency-evaluator is required with --observations")
        observed_fit_input, observed_fit_metadata = build_observed_policy_input(
            campaign, observations_path)
    with tempfile.TemporaryDirectory(prefix="pe-native-root-impact-") as temporary:
        path = Path(temporary) / "campaign.json"
        path.write_text(json.dumps(campaign, allow_nan=False), encoding="utf-8")
        result = run_campaign(path, evaluator)
    if observed_fit_input is not None and observed_fit_metadata is not None:
        fit = run_observed_policy_fit(
            observed_fit_input, observation_evaluator,
            campaign["context_sha256"], campaign["actions"])
        result["population_observation_fit"] = {
            **observed_fit_metadata,
            "calibration": fit,
            "denominator_status": "count_consistent_in_digest_bound_input",
            "source_authenticated": False,
            "private_hand_policy_identified": False,
        }
    result["scope"].update({
        "native_solver_evidence": True,
        "population_observation_denominator_present": observations_path is not None,
        "reach_basis": "verified exact traversal reach for the supplied frozen game/context",
        "upstream_reach_changed": False,
        "population_validity": "unsupported",
        "global_strategy_improvement": False,
        "caller_supplied_row_policies": False,
        "candidate_policy_source": "resolved pe-strategy-rules row artifact",
        "conditional_ev_source": "native solver analysis rows",
    })
    return result


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-report", type=Path, required=True)
    parser.add_argument("--analysis-rows", type=Path, required=True)
    parser.add_argument("--rule-report", type=Path, required=True)
    parser.add_argument("--rule-rows", type=Path, required=True)
    parser.add_argument("--resolved-policy-rows", type=Path, required=True)
    parser.add_argument("--observations", type=Path,
                        help="optional versioned population aggregate observation dataset")
    parser.add_argument("--evaluator", type=Path, required=True)
    parser.add_argument("--frequency-evaluator", type=Path,
                        help="pe-population-observed-rows for --observations")
    parser.add_argument("--uncertainty-multiplier", type=float, default=1.0)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_native_campaign(
            args.source_report.resolve(), args.analysis_rows.resolve(),
            args.rule_report.resolve(), args.rule_rows.resolve(),
            args.resolved_policy_rows.resolve(),
            args.evaluator,
            uncertainty_multiplier=args.uncertainty_multiplier,
            observations_path=args.observations.resolve() if args.observations else None,
            observation_evaluator=args.frequency_evaluator)
        rendered = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            protected = {args.source_report.resolve(), args.analysis_rows.resolve(),
                         args.rule_report.resolve(), args.rule_rows.resolve(),
                         args.resolved_policy_rows.resolve(), args.evaluator.resolve()}
            if args.observations:
                protected.add(args.observations.resolve())
            if args.frequency_evaluator:
                protected.add(args.frequency_evaluator.resolve())
            if output in protected:
                fail("report output must not overwrite an evidence input or evaluator")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except (CampaignError, BundleError) as error:
        print(f"native root-policy campaign: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
