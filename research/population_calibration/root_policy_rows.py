#!/usr/bin/env python3
"""Validate hand-conditional root-impact evidence and call the C domain API."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import subprocess  # nosec B404: invokes the validated local evaluator without a shell
import sys
import tempfile
from pathlib import Path
from typing import Any

SCHEMA = "pe-population-root-impact-rows/v1"
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
MAX_SCENARIOS = 10_000
MAX_ROWS = 100_000
MAX_ROW_ACTION_CELLS = 2_000_000
MAX_ACTIONS = 256


class CampaignError(ValueError):
    pass


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    if required - set(value) or set(value) - allowed:
        fail(f"{label} has missing or unexpected fields")


def number(value: Any, label: str, minimum: float | None = None,
           maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{label} must be a finite number")
    result = float(value)
    if (not math.isfinite(result) or
            (minimum is not None and result < minimum) or
            (maximum is not None and result > maximum)):
        fail(f"{label} is outside its supported range")
    return result


def valid_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        fail(f"{label} must be a lowercase SHA-256 reference")
    return value


def read_campaign(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read row campaign: {error}")
    required = {"schema", "campaign_id", "context_sha256", "legal_actions_sha256",
                "uncertainty_multiplier", "actions", "sources", "scenarios"}
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    if (not isinstance(value["campaign_id"], str) or not value["campaign_id"] or
            len(value["campaign_id"].encode("utf-8")) > 256):
        fail("campaign_id must be a bounded non-empty string")
    context_hash = valid_hash(value["context_sha256"], "context_sha256")
    actions_hash = valid_hash(value["legal_actions_sha256"], "legal_actions_sha256")
    uncertainty = number(value["uncertainty_multiplier"],
                         "uncertainty_multiplier", 0.0, 100.0)
    actions = value["actions"]
    if (not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS or
            any(not isinstance(item, str) or not ID_RE.fullmatch(item) for item in actions) or
            len(set(actions)) != len(actions)):
        fail("actions must be unique canonical legal-action IDs")

    sources = value["sources"]
    if not isinstance(sources, list) or not sources:
        fail("sources must bind row evidence")
    source_ids: set[str] = set()
    source_roles: dict[str, str] = {}
    source_artifacts: list[dict[str, str]] = []
    for index, source in enumerate(sources):
        exact_keys(source, {"id", "role", "path", "sha256"},
                   {"id", "role", "path", "sha256"}, f"sources[{index}]")
        source_id = source["id"]
        role = source["role"]
        if (not isinstance(source_id, str) or not ID_RE.fullmatch(source_id) or
                source_id in source_ids or not isinstance(role, str) or role not in {
                    "decision_context", "population_observations", "baseline_policy",
                    "candidate_policy", "range_reach", "conditional_ev",
                    "solver_profile", "solver_reach", "native_analysis_rows",
                    "strategy_rows"} or
                not isinstance(source["path"], str) or not source["path"]):
            fail(f"sources[{index}] has invalid identity or path")
        expected = valid_hash(source["sha256"], f"sources[{index}].sha256")
        resolved = (path.parent / source["path"]).resolve()
        try:
            content = resolved.read_bytes()
        except OSError as error:
            fail(f"cannot read source {source_id}: {error}")
        actual = "sha256:" + hashlib.sha256(content).hexdigest()
        if actual != expected:
            fail(f"source digest mismatch for {source_id}")
        source_ids.add(source_id)
        source_roles[source_id] = role
        source_artifacts.append({"id": source_id, "role": role,
                                 "path": source["path"], "sha256": actual})
    required_roles = {"decision_context", "baseline_policy", "candidate_policy",
                      "conditional_ev"}
    if not required_roles.issubset(set(source_roles.values())):
        fail("sources must bind context, policies, and conditional EV")
    if not {"population_observations", "solver_reach", "range_reach"}.intersection(
            source_roles.values()):
        fail(
            "sources must identify population observation, solver traversal reach, "
            "or declared range reach"
        )

    scenarios = value["scenarios"]
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= MAX_SCENARIOS:
        fail("scenarios must be a non-empty bounded finite model set")
    normalized_scenarios: list[dict[str, Any]] = []
    models: set[str] = set()
    scenario_hashes: set[str] = set()
    common_rows: tuple[str, ...] | None = None
    total_rows = 0
    for scenario_index, scenario in enumerate(scenarios):
        exact_keys(scenario, {"model_sha256", "weight", "opportunity_mass", "rows"},
                   {"model_sha256", "weight", "opportunity_mass", "model_split", "rows"},
                   f"scenarios[{scenario_index}]")
        model_hash = valid_hash(scenario["model_sha256"], "model_sha256")
        split = scenario.get("model_split", "unspecified")
        if (not isinstance(split, str) or
                split not in {"in_domain", "held_out", "misspecified", "unspecified"}):
            fail("model_split is unsupported")
        if model_hash in models:
            fail("model hashes must be unique")
        models.add(model_hash)
        weight = number(scenario["weight"], "scenario weight", 0.0)
        opportunity = number(scenario["opportunity_mass"], "opportunity_mass", 0.0)
        raw_rows = scenario["rows"]
        if not isinstance(raw_rows, list) or not raw_rows:
            fail("each scenario requires row-level policy and value evidence")
        total_rows += len(raw_rows)
        if total_rows > MAX_ROWS or total_rows * len(actions) > MAX_ROW_ACTION_CELLS:
            fail("row/action evidence exceeds the configured resource budget")
        rows: list[dict[str, Any]] = []
        row_ids: list[str] = []
        for row_index, row in enumerate(raw_rows):
            required_row = {"row_id", "range_weight", "baseline_root_reach",
                            "candidate_root_reach", "baseline_policy",
                            "candidate_policy", "action_ev", "source_ids"}
            exact_keys(row, required_row, required_row | {"standard_errors"},
                       f"scenarios[{scenario_index}].rows[{row_index}]")
            row_id = row["row_id"]
            if not isinstance(row_id, str) or not ID_RE.fullmatch(row_id):
                fail("row_id must be a stable bounded identifier")
            row_ids.append(row_id)

            def vector(field: str, lower: float, upper: float | None = None,
                       row: dict[str, Any] = row,
                       row_id: str = row_id) -> list[float]:
                raw_vector = row[field]
                if not isinstance(raw_vector, dict) or set(raw_vector) != set(actions):
                    fail(f"row {row_id} {field} must cover the ordered legal actions")
                result = [number(raw_vector[action], f"{row_id}.{field}.{action}",
                                 lower, upper) for action in actions]
                if field in {"baseline_policy", "candidate_policy"} and \
                        abs(sum(result) - 1.0) > 1e-9:
                    fail(f"row {row_id} {field} must be normalized")
                return result

            baseline = vector("baseline_policy", 0.0, 1.0)
            candidate = vector("candidate_policy", 0.0, 1.0)
            evs = vector("action_ev", -math.inf)
            errors = vector("standard_errors", 0.0) if "standard_errors" in row else None
            row_sources = row["source_ids"]
            if (not isinstance(row_sources, list) or not row_sources or
                    any(not isinstance(item, str) or item not in source_ids
                        for item in row_sources) or
                    len(set(row_sources)) != len(row_sources) or
                    not any(source_roles[item] == "conditional_ev" for item in row_sources)):
                fail(f"row {row_id} must reference its conditional EV source")
            rows.append({
                "row_id": row_id,
                "range_weight": number(row["range_weight"], "range_weight", 0.0),
                "baseline_root_reach": number(row["baseline_root_reach"],
                                               "baseline_root_reach", 0.0, 1.0),
                "candidate_root_reach": number(row["candidate_root_reach"],
                                                "candidate_root_reach", 0.0, 1.0),
                "baseline_policy": baseline, "candidate_policy": candidate,
                "action_ev": evs, "standard_errors": errors,
            })
        if len(set(row_ids)) != len(row_ids):
            fail("row IDs must be unique within a scenario")
        current_ids = tuple(row_ids)
        if common_rows is None:
            common_rows = current_ids
        elif current_ids != common_rows:
            fail("every finite model must preserve identical ordered row IDs")
        fingerprint = {
            "schema": "pe-population-root-impact-row-scenario/v1",
            "context_sha256": context_hash, "legal_actions_sha256": actions_hash,
            "model_sha256": model_hash, "model_split": split, "weight": weight,
            "opportunity_mass": opportunity, "actions": actions, "rows": rows,
            "sources": source_artifacts,
        }
        digest = "sha256:" + hashlib.sha256(json.dumps(
            fingerprint, sort_keys=True, separators=(",", ":"),
            ensure_ascii=False, allow_nan=False).encode("utf-8")).hexdigest()
        if digest in scenario_hashes:
            fail("scenario fingerprints must be unique")
        scenario_hashes.add(digest)
        normalized_scenarios.append({"scenario_sha256": digest,
                                     "model_sha256": model_hash,
                                     "model_split": split, "weight": weight,
                                     "opportunity_mass": opportunity, "rows": rows})
    if not any(scenario["weight"] > 0.0 for scenario in normalized_scenarios):
        fail("at least one model weight must be positive")
    return ({"campaign_id": value["campaign_id"], "context_sha256": context_hash,
             "legal_actions_sha256": actions_hash, "uncertainty_multiplier": uncertainty,
             "actions": actions, "sources": source_artifacts,
             "scenarios": normalized_scenarios, "total_rows": total_rows}, raw)


def normalized_input(campaign: dict[str, Any]) -> str:
    lines = ["pe-population-root-impact-rows-input/v1",
             f"context_sha256\t{campaign['context_sha256']}",
             f"legal_actions_sha256\t{campaign['legal_actions_sha256']}",
             f"uncertainty_multiplier\t{campaign['uncertainty_multiplier']:.17g}",
             "action_ids\t" + "|".join(campaign["actions"])]
    for scenario in campaign["scenarios"]:
        lines.append("\t".join(("scenario", scenario["scenario_sha256"],
                                  scenario["model_sha256"],
                                  f"{scenario['weight']:.17g}",
                                  f"{scenario['opportunity_mass']:.17g}",
                                  str(len(scenario["rows"])))))
        for row in scenario["rows"]:
            def encode(field: str, row: dict[str, Any] = row) -> str:
                values = row[field]
                return "none" if values is None else "|".join(f"{item:.17g}" for item in values)
            lines.append("\t".join(("row", row["row_id"], f"{row['range_weight']:.17g}",
                                      f"{row['baseline_root_reach']:.17g}",
                                      f"{row['candidate_root_reach']:.17g}",
                                      encode("baseline_policy"), encode("candidate_policy"),
                                      encode("action_ev"), encode("standard_errors"))))
    return "\n".join(lines) + "\n"


def run_campaign(path: Path, evaluator: Path) -> dict[str, Any]:
    campaign, raw = read_campaign(path)
    evaluator = evaluator.resolve()
    if not evaluator.is_file():
        fail(f"row root-impact evaluator does not exist: {evaluator}")
    with tempfile.TemporaryDirectory(prefix="pe-population-root-rows-") as temporary:
        input_path = Path(temporary) / "root-rows.tsv"
        input_path.write_text(normalized_input(campaign), encoding="utf-8")
        try:
            completed = subprocess.run(  # nosec B603, B607: absolute validated executable
                ["pe-population-root-rows", str(input_path)], executable=str(evaluator),
                capture_output=True, text=True, check=False, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as error:
            fail(f"cannot complete row root-impact evaluation: {error}")
        if completed.returncode != 0:
            fail(f"row root-impact evaluator rejected the campaign: {completed.stderr.strip()}")
        try:
            report = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            fail(f"row root-impact evaluator returned invalid JSON: {error}")
    if (not isinstance(report, dict) or
            report.get("schema") != "pe-population-root-impact-rows-result/v1" or
            report.get("context_sha256") != campaign["context_sha256"] or
            report.get("legal_actions_sha256") != campaign["legal_actions_sha256"] or
            report.get("scenario_count") != len(campaign["scenarios"]) or
            report.get("row_count") != campaign["total_rows"]):
        fail("row evaluator output does not match the validated campaign")
    report.update({"campaign_id": campaign["campaign_id"],
                   "campaign_sha256": "sha256:" + hashlib.sha256(raw).hexdigest(),
                   "sources": campaign["sources"],
                   "scope": {"finite_model_set_only": True,
                             "global_strategy_improvement": False,
                             "caller_supplied_row_policies": True,
                             "caller_supplied_values": True}})
    split_results: dict[str, list[float]] = {}
    negatives: list[dict[str, Any]] = []
    for row, scenario in zip(report["scenarios"], campaign["scenarios"]):
        if (row.get("scenario_sha256") != scenario["scenario_sha256"] or
                row.get("model_sha256") != scenario["model_sha256"] or
                row.get("row_count") != len(scenario["rows"])):
            fail("row evaluator scenario provenance mismatch")
        delta = 0.0
        baseline = 0.0
        candidate = 0.0
        for item in scenario["rows"]:
            ev = item["action_ev"]
            base_ev = sum(p * value for p, value in zip(item["baseline_policy"], ev))
            cand_ev = sum(p * value for p, value in zip(item["candidate_policy"], ev))
            base = (item["range_weight"] * item["baseline_root_reach"] *
                    scenario["opportunity_mass"] * base_ev)
            cand = (item["range_weight"] * item["candidate_root_reach"] *
                    scenario["opportunity_mass"] * cand_ev)
            baseline += base
            candidate += cand
            delta += cand - base
        row["model_split"] = scenario["model_split"]
        row["baseline_root_ev"] = baseline
        row["candidate_root_ev"] = candidate
        row["paired_delta_root_ev"] = delta
        split_results.setdefault(scenario["model_split"], []).append(delta)
        if delta < 0.0:
            negatives.append({"model_sha256": scenario["model_sha256"],
                              "model_split": scenario["model_split"],
                              "paired_delta_root_ev": delta})
    report["validation"] = {
        "model_splits": {split: {"scenario_count": len(deltas),
                                 "worst_case_paired_delta_root_ev": min(deltas),
                                 "negative_scenario_count": sum(value < 0.0 for value in deltas)}
                         for split, deltas in sorted(split_results.items())},
        "negative_findings": negatives,
        "unsupported_cases": ["inputs are bound by byte digests but not semantically authenticated",
                              "results apply only to the declared contexts and finite models"],
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--evaluator", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        result = run_campaign(args.campaign.resolve(), args.evaluator)
        rendered = json.dumps(result, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve() or output == args.evaluator.resolve():
                fail("report output must not overwrite the input or evaluator")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as error:
        print(f"population root-policy rows: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
