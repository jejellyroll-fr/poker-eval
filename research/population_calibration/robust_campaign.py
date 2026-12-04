#!/usr/bin/env python3
"""Validate and run a finite opponent-model EV campaign through poker-eval."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess  # nosec B404 -- invokes the validated local C adapter without a shell.
import sys
import tempfile
from typing import Any


SCHEMA = "pe-population-robust-campaign/v1"
REPORT_SCHEMA = "pe-population-robust-campaign-report/v1"
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ACTION_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
MAX_SCENARIOS = 10_000
MAX_ACTIONS = 256


class CampaignError(ValueError):
    pass


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing:
        fail(f"{label} is missing keys: {', '.join(sorted(missing))}")
    if extra:
        fail(f"{label} has unsupported keys: {', '.join(sorted(extra))}")


def finite_number(value: Any, label: str, minimum: float | None = None,
                  maximum: float | None = None) -> float:
    if (isinstance(value, bool) or not isinstance(value, (int, float)) or
            not math.isfinite(value) or
            (minimum is not None and value < minimum) or
            (maximum is not None and value > maximum)):
        fail(f"{label} must be a finite number in the declared bounds")
    return float(value)


def valid_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        fail(f"{label} must be a lowercase sha256 reference")
    return value


def validate_campaign(value: Any) -> dict[str, Any]:
    required = {"schema", "campaign_id", "context_sha256", "legal_actions_sha256",
                "uncertainty_multiplier", "actions", "scenarios"}
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or len(campaign_id.encode()) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    context_hash = valid_hash(value["context_sha256"], "context_sha256")
    actions_hash = valid_hash(value["legal_actions_sha256"], "legal_actions_sha256")
    uncertainty = finite_number(value["uncertainty_multiplier"],
                                "uncertainty_multiplier", 0.0, 100.0)
    actions = value["actions"]
    if not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS:
        fail(f"actions must contain between 1 and {MAX_ACTIONS} action IDs")
    if (any(not isinstance(action, str) or not ACTION_RE.fullmatch(action)
            for action in actions) or len(set(actions)) != len(actions)):
        fail("actions must be unique bounded action IDs in canonical legal-action order")
    scenarios = value["scenarios"]
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= MAX_SCENARIOS:
        fail(f"scenarios must contain between 1 and {MAX_SCENARIOS} models")
    hashes: set[str] = set()
    normalized_scenarios: list[dict[str, Any]] = []
    for index, scenario in enumerate(scenarios):
        required_scenario = {"model_sha256", "weight", "action_ev"}
        allowed_scenario = required_scenario | {"standard_errors"}
        exact_keys(scenario, required_scenario, allowed_scenario,
                   f"scenarios[{index}]")
        model_hash = valid_hash(scenario["model_sha256"],
                                f"scenarios[{index}].model_sha256")
        if model_hash in hashes:
            fail("scenario model hashes must be unique in one finite model set")
        hashes.add(model_hash)
        weight = finite_number(scenario["weight"], f"scenarios[{index}].weight", 0.0)
        action_ev = scenario["action_ev"]
        if not isinstance(action_ev, dict) or set(action_ev) != set(actions):
            fail(f"scenarios[{index}].action_ev must provide exactly the declared legal actions")
        ev_values = [finite_number(action_ev[action],
                                   f"scenarios[{index}].action_ev.{action}")
                     for action in actions]
        standard_errors: list[float] | None = None
        if "standard_errors" in scenario:
            raw_errors = scenario["standard_errors"]
            if not isinstance(raw_errors, dict) or set(raw_errors) != set(actions):
                fail(f"scenarios[{index}].standard_errors must cover every legal action")
            standard_errors = [finite_number(raw_errors[action],
                                             f"scenarios[{index}].standard_errors.{action}", 0.0)
                               for action in actions]
        fingerprint = {
            "schema": "pe-population-robust-scenario/v1",
            "context_sha256": context_hash,
            "legal_actions_sha256": actions_hash,
            "model_sha256": model_hash,
            "weight": weight,
            "actions": actions,
            "action_ev": ev_values,
            "standard_errors": standard_errors,
        }
        canonical = json.dumps(fingerprint, sort_keys=True, separators=(",", ":"),
                               ensure_ascii=False, allow_nan=False).encode("utf-8")
        normalized_scenarios.append({
            "model_sha256": model_hash,
            "scenario_sha256": "sha256:" + hashlib.sha256(canonical).hexdigest(),
            "weight": weight,
            "action_ev": ev_values,
            "standard_errors": standard_errors,
        })
    if not any(scenario["weight"] > 0.0 for scenario in normalized_scenarios):
        fail("at least one scenario weight must be positive")
    return {
        "campaign_id": campaign_id,
        "context_sha256": context_hash,
        "legal_actions_sha256": actions_hash,
        "uncertainty_multiplier": uncertainty,
        "actions": actions,
        "scenarios": normalized_scenarios,
    }


def normalized_input(campaign: dict[str, Any]) -> str:
    lines = [
        "pe-population-robust-input/v1",
        f"context_sha256\t{campaign['context_sha256']}",
        f"legal_actions_sha256\t{campaign['legal_actions_sha256']}",
        f"uncertainty_multiplier\t{campaign['uncertainty_multiplier']:.17g}",
        f"action_ids\t{'|'.join(campaign['actions'])}",
    ]
    for scenario in campaign["scenarios"]:
        ev = "|".join(format(value, ".17g") for value in scenario["action_ev"])
        errors = scenario["standard_errors"]
        se = "none" if errors is None else "|".join(format(value, ".17g") for value in errors)
        lines.append("\t".join(("scenario", scenario["scenario_sha256"],
                                scenario["model_sha256"],
                                format(scenario["weight"], ".17g"), ev, se)))
    return "\n".join(lines) + "\n"


def run_campaign(path: Path, evaluator: Path) -> dict[str, Any]:
    try:
        source_bytes = path.read_bytes()
        raw = json.loads(source_bytes.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        fail(f"cannot read campaign manifest: {exc}")
    campaign = validate_campaign(raw)
    evaluator = evaluator.resolve()
    expected_evaluator = ("pe-population-robust.exe" if os.name == "nt"
                          else "pe-population-robust")
    if evaluator.name != expected_evaluator or not evaluator.is_file():
        fail(f"evaluator must name the built {expected_evaluator} executable")
    with tempfile.TemporaryDirectory(prefix="pe-population-robust-") as temp_dir:
        input_path = Path(temp_dir) / "normalized-input.tsv"
        input_path.write_text(normalized_input(campaign), encoding="utf-8", newline="\n")
        try:
            if os.name == "nt":
                completed = subprocess.run(  # nosec B603, B607
                    ["pe-population-robust.exe", str(input_path)],
                    executable=str(evaluator), capture_output=True, text=True,
                    timeout=60, check=False)
            else:
                completed = subprocess.run(  # nosec B603, B607
                    ["pe-population-robust", str(input_path)],
                    executable=str(evaluator), capture_output=True, text=True,
                    timeout=60, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            fail(f"cannot run robust evaluator: {exc}")
    if completed.returncode != 0:
        fail(f"robust evaluator failed: {completed.stderr.strip()}")
    try:
        core_report = json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        fail(f"robust evaluator returned invalid JSON: {exc}")
    expected_hashes = [scenario["scenario_sha256"] for scenario in campaign["scenarios"]]
    if (core_report.get("schema") != "pe-population-robust-result/v1" or
            core_report.get("context_sha256") != campaign["context_sha256"] or
            core_report.get("legal_actions_sha256") != campaign["legal_actions_sha256"] or
            core_report.get("action_count") != len(campaign["actions"]) or
            core_report.get("scenario_count") != len(campaign["scenarios"]) or
            [row.get("scenario_sha256") for row in core_report.get("scenarios", [])] != expected_hashes):
        fail("robust evaluator output did not match the validated campaign input")
    robust_index = core_report.get("robust_action_index")
    if not isinstance(robust_index, int) or not 0 <= robust_index < len(campaign["actions"]):
        fail("robust evaluator returned an invalid action index")
    return {
        "schema": REPORT_SCHEMA,
        "campaign_id": campaign["campaign_id"],
        "campaign_sha256": "sha256:" + hashlib.sha256(source_bytes).hexdigest(),
        "context_sha256": campaign["context_sha256"],
        "legal_actions_sha256": campaign["legal_actions_sha256"],
        "method": "finite-set-maximin-lower-ev-v1",
        "uncertainty_multiplier": campaign["uncertainty_multiplier"],
        "normalized_weight_sum": core_report["normalized_weight_sum"],
        "scope": {
            "opponent_model_set": "declared finite scenarios only",
            "ev_source": "caller-supplied conditional action values",
            "exact_best_response": False,
            "universal_population_robustness": False,
            "hand_conditional_policy_inferred": False,
            "hashes_are_source_attestations": False,
        },
        "robust_action": {
            "index": robust_index,
            "id": campaign["actions"][robust_index],
        },
        "actions": core_report["actions"],
        "scenarios": core_report["scenarios"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path, help="versioned finite-model EV manifest")
    parser.add_argument("--evaluator", type=Path, required=True,
                        help="path to pe-population-robust")
    parser.add_argument("--output", type=Path, help="write the report here; stdout by default")
    args = parser.parse_args(argv)
    try:
        report = run_campaign(args.campaign.resolve(), args.evaluator.resolve())
        rendered = json.dumps(report, indent=2, sort_keys=True) + "\n"
        if args.output:
            output_path = args.output.resolve()
            if output_path in {args.campaign.resolve(), args.evaluator.resolve()}:
                fail("report output must not overwrite the campaign or evaluator")
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as exc:
        print(f"robust population campaign: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
