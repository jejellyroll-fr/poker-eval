#!/usr/bin/env python3
"""Validate evidence references and invoke the domain root-impact evaluator.

This adapter preserves context, action, policy, reach, opportunity and EV source
digests. Digests bind the referenced bytes; they do not establish that caller-
supplied economic inputs are truthful or that a result generalizes beyond the
declared finite model set.
"""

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

SCHEMA = "pe-population-root-impact-campaign/v1"
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
ACTION_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,96}$")
MAX_SCENARIOS = 10_000
MAX_ACTIONS = 256
MODEL_SPLITS = {"in_domain", "held_out", "misspecified", "unspecified"}


class CampaignError(ValueError):
    pass


def fail(message: str) -> None:
    raise CampaignError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing or extra:
        fail(f"{label} has missing keys {sorted(missing)} or unexpected keys {sorted(extra)}")


def valid_hash(value: Any, label: str) -> str:
    if not isinstance(value, str) or not HASH_RE.fullmatch(value):
        fail(f"{label} must be a lowercase SHA-256 reference")
    return value


def finite_number(value: Any, label: str, minimum: float | None = None,
                  maximum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        fail(f"{label} must be a finite number")
    number = float(value)
    if not math.isfinite(number) or (minimum is not None and number < minimum) or \
            (maximum is not None and number > maximum):
        fail(f"{label} is outside its supported range")
    return number


def canonical_bytes(value: Any) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False, allow_nan=False).encode("utf-8")


def read_campaign(path: Path) -> tuple[dict[str, Any], bytes]:
    try:
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as error:
        fail(f"cannot read campaign: {error}")
    required = {"schema", "campaign_id", "context_sha256", "legal_actions_sha256",
                "uncertainty_multiplier", "actions", "baseline_policy",
                "candidate_policy", "sources", "scenarios"}
    exact_keys(value, required, required, "campaign")
    if value["schema"] != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    campaign_id = value["campaign_id"]
    if (not isinstance(campaign_id, str) or not campaign_id or len(campaign_id.encode()) > 256 or
            any(ord(character) < 0x20 for character in campaign_id)):
        fail("campaign_id must be a bounded non-empty string")
    valid_hash(value["context_sha256"], "context_sha256")
    valid_hash(value["legal_actions_sha256"], "legal_actions_sha256")
    finite_number(value["uncertainty_multiplier"], "uncertainty_multiplier", 0.0, 100.0)
    actions = value["actions"]
    if (not isinstance(actions, list) or not 1 <= len(actions) <= MAX_ACTIONS or
            any(not isinstance(action, str) or not ACTION_RE.fullmatch(action)
                for action in actions) or len(set(actions)) != len(actions)):
        fail("actions must be unique legal-action IDs in canonical order")

    def policy(field: str) -> list[float]:
        raw_policy = value[field]
        if not isinstance(raw_policy, dict) or set(raw_policy) != set(actions):
            fail(f"{field} must contain exactly the declared legal actions")
        result = [finite_number(raw_policy[action], f"{field}.{action}", 0.0, 1.0)
                  for action in actions]
        if abs(sum(result) - 1.0) > 1e-9:
            fail(f"{field} must already be a normalized policy")
        return result

    baseline = policy("baseline_policy")
    candidate = policy("candidate_policy")
    source_rows = value["sources"]
    if not isinstance(source_rows, list) or not source_rows:
        fail("sources must reference at least one frozen evidence artifact")
    source_ids: set[str] = set()
    source_roles: dict[str, str] = {}
    source_by_id: dict[str, dict[str, str]] = {}
    normalized_sources: list[dict[str, str]] = []
    for index, source in enumerate(source_rows):
        exact_keys(source, {"id", "role", "path", "sha256"},
                   {"id", "role", "path", "sha256"},
                   f"sources[{index}]")
        source_id = source["id"]
        source_role = source["role"]
        relative = source["path"]
        expected = valid_hash(source["sha256"], f"sources[{index}].sha256")
        if (not isinstance(source_id, str) or not ACTION_RE.fullmatch(source_id) or
                source_id in source_ids or source_role not in {
                    "decision_context", "population_observations", "baseline_policy",
                    "candidate_policy", "range_reach", "conditional_ev"} or
                not isinstance(relative, str) or not relative):
            fail(f"sources[{index}] has an invalid or duplicate id/path")
        source_ids.add(source_id)
        resolved = (path.parent / relative).resolve()
        try:
            content = resolved.read_bytes()
        except OSError as error:
            fail(f"cannot read source {source_id}: {error}")
        actual = "sha256:" + hashlib.sha256(content).hexdigest()
        if actual != expected:
            fail(f"source digest mismatch for {source_id}")
        normalized = {"id": source_id, "role": source_role,
                      "path": relative, "sha256": actual}
        normalized_sources.append(normalized)
        source_by_id[source_id] = normalized
        source_roles[source_id] = source_role
    required_roles = {"decision_context", "population_observations", "baseline_policy",
                      "candidate_policy", "range_reach", "conditional_ev"}
    if not required_roles.issubset(set(source_roles.values())):
        fail("sources must bind context, observation denominator, both policies, reach, and EV inputs")

    scenarios = value["scenarios"]
    if not isinstance(scenarios, list) or not 1 <= len(scenarios) <= MAX_SCENARIOS:
        fail(f"scenarios must contain between 1 and {MAX_SCENARIOS} entries")
    seen_models: set[str] = set()
    normalized_scenarios: list[dict[str, Any]] = []
    for index, scenario in enumerate(scenarios):
        required_scenario = {"model_sha256", "weight", "action_ev", "baseline_root_reach",
                             "candidate_root_reach", "opportunity_mass", "source_ids"}
        allowed_scenario = required_scenario | {"standard_errors", "model_split"}
        exact_keys(scenario, required_scenario, allowed_scenario, f"scenarios[{index}]")
        model_hash = valid_hash(scenario["model_sha256"], f"scenarios[{index}].model_sha256")
        model_split = scenario.get("model_split", "unspecified")
        if not isinstance(model_split, str) or model_split not in MODEL_SPLITS:
            fail(f"scenarios[{index}].model_split is unsupported")
        if model_hash in seen_models:
            fail("model hashes must be unique within the finite model set")
        seen_models.add(model_hash)
        weight = finite_number(scenario["weight"], f"scenarios[{index}].weight", 0.0)
        action_ev = scenario["action_ev"]
        if not isinstance(action_ev, dict) or set(action_ev) != set(actions):
            fail(f"scenarios[{index}].action_ev must provide exactly the legal actions")
        evs = [finite_number(action_ev[action], f"scenarios[{index}].action_ev.{action}")
               for action in actions]
        errors: list[float] | None = None
        if "standard_errors" in scenario:
            raw_errors = scenario["standard_errors"]
            if not isinstance(raw_errors, dict) or set(raw_errors) != set(actions):
                fail(f"scenarios[{index}].standard_errors must cover every legal action")
            errors = [finite_number(raw_errors[action],
                                    f"scenarios[{index}].standard_errors.{action}", 0.0)
                      for action in actions]
        source_ids_value = scenario["source_ids"]
        if (not isinstance(source_ids_value, list) or not source_ids_value or
                any(not isinstance(item, str) or item not in source_ids for item in source_ids_value) or
                len(set(source_ids_value)) != len(source_ids_value)):
            fail(f"scenarios[{index}].source_ids must refer to distinct declared sources")
        if not any(source_roles[item] == "conditional_ev" for item in source_ids_value):
            fail(f"scenarios[{index}] must reference its conditional EV evidence")
        baseline_reach = finite_number(scenario["baseline_root_reach"],
                                       f"scenarios[{index}].baseline_root_reach", 0.0, 1.0)
        candidate_reach = finite_number(scenario["candidate_root_reach"],
                                        f"scenarios[{index}].candidate_root_reach", 0.0, 1.0)
        opportunity_mass = finite_number(scenario["opportunity_mass"],
                                         f"scenarios[{index}].opportunity_mass", 0.0)
        fingerprint = {
            "schema": "pe-population-root-impact-scenario/v1",
            "context_sha256": value["context_sha256"],
            "legal_actions_sha256": value["legal_actions_sha256"],
            "model_sha256": model_hash,
            "model_split": model_split,
            "weight": weight,
            "actions": actions,
            "action_ev": evs,
            "standard_errors": errors,
            "baseline_root_reach": baseline_reach,
            "candidate_root_reach": candidate_reach,
            "opportunity_mass": opportunity_mass,
            "source_sha256": [source_by_id[item]["sha256"] for item in source_ids_value],
        }
        scenario_hash = "sha256:" + hashlib.sha256(canonical_bytes(fingerprint)).hexdigest()
        normalized_scenarios.append({
            "scenario_sha256": scenario_hash,
            "model_sha256": model_hash,
            "model_split": model_split,
            "weight": weight,
            "action_ev": evs,
            "standard_errors": errors,
            "baseline_root_reach": baseline_reach,
            "candidate_root_reach": candidate_reach,
            "opportunity_mass": opportunity_mass,
        })
    if not any(row["weight"] > 0.0 for row in normalized_scenarios):
        fail("at least one model weight must be positive")
    return ({
        "campaign_id": campaign_id,
        "context_sha256": value["context_sha256"],
        "legal_actions_sha256": value["legal_actions_sha256"],
        "uncertainty_multiplier": float(value["uncertainty_multiplier"]),
        "actions": actions,
        "baseline_policy": baseline,
        "candidate_policy": candidate,
        "sources": normalized_sources,
        "scenarios": normalized_scenarios,
    }, raw)


def normalized_input(campaign: dict[str, Any]) -> str:
    lines = [
        "pe-population-root-impact-input/v1",
        f"context_sha256\t{campaign['context_sha256']}",
        f"legal_actions_sha256\t{campaign['legal_actions_sha256']}",
        f"uncertainty_multiplier\t{campaign['uncertainty_multiplier']:.17g}",
        "action_ids\t" + "|".join(campaign["actions"]),
        "baseline_policy\t" + "|".join(f"{value:.17g}" for value in campaign["baseline_policy"]),
        "candidate_policy\t" + "|".join(f"{value:.17g}" for value in campaign["candidate_policy"]),
    ]
    for scenario in campaign["scenarios"]:
        errors = ("none" if scenario["standard_errors"] is None else
                  "|".join(f"{value:.17g}" for value in scenario["standard_errors"]))
        lines.append("\t".join((
            "scenario", scenario["scenario_sha256"], scenario["model_sha256"],
            f"{scenario['weight']:.17g}",
            "|".join(f"{value:.17g}" for value in scenario["action_ev"]), errors,
            f"{scenario['baseline_root_reach']:.17g}",
            f"{scenario['candidate_root_reach']:.17g}",
            f"{scenario['opportunity_mass']:.17g}",
        )))
    return "\n".join(lines) + "\n"


def run_campaign(path: Path, evaluator: Path) -> dict[str, Any]:
    campaign, raw = read_campaign(path)
    evaluator = evaluator.resolve()
    if not evaluator.is_file():
        fail(f"root-impact evaluator does not exist: {evaluator}")
    with tempfile.TemporaryDirectory(prefix="pe-population-root-impact-") as temporary:
        input_path = Path(temporary) / "root-impact.tsv"
        input_path.write_bytes(normalized_input(campaign).encode("utf-8"))
        try:
            completed = subprocess.run(  # nosec B603, B607: absolute validated evaluator path
                ["pe-population-robust", str(input_path)],
                executable=str(evaluator), capture_output=True, text=True,
                check=False, timeout=120,
            )
        except (OSError, subprocess.TimeoutExpired) as error:
            fail(f"cannot complete root-impact evaluation: {error}")
        if completed.returncode != 0:
            fail(f"root-impact evaluator rejected the campaign: {completed.stderr.strip()}")
        try:
            domain = json.loads(completed.stdout)
        except json.JSONDecodeError as error:
            fail(f"root-impact evaluator returned invalid JSON: {error}")
    if (not isinstance(domain, dict) or
            domain.get("schema") != "pe-population-root-impact-result/v1" or
            domain.get("context_sha256") != campaign["context_sha256"] or
            domain.get("legal_actions_sha256") != campaign["legal_actions_sha256"] or
            domain.get("scenario_count") != len(campaign["scenarios"])):
        fail("root-impact evaluator output does not match the validated campaign")
    domain["campaign_id"] = campaign["campaign_id"]
    domain["campaign_sha256"] = "sha256:" + hashlib.sha256(raw).hexdigest()
    domain["sources"] = campaign["sources"]
    split_results: dict[str, list[float]] = {}
    negative_models: list[dict[str, str | float]] = []
    for row, scenario in zip(domain["scenarios"], campaign["scenarios"]):
        baseline_ev = sum(policy * ev for policy, ev in zip(
            campaign["baseline_policy"], scenario["action_ev"]))
        candidate_ev = sum(policy * ev for policy, ev in zip(
            campaign["candidate_policy"], scenario["action_ev"]))
        baseline_root_ev = (scenario["baseline_root_reach"] *
                            scenario["opportunity_mass"] * baseline_ev)
        candidate_root_ev = (scenario["candidate_root_reach"] *
                             scenario["opportunity_mass"] * candidate_ev)
        paired_delta = candidate_root_ev - baseline_root_ev
        model_split = scenario["model_split"]
        row["model_split"] = model_split
        row["baseline_root_ev"] = baseline_root_ev
        row["candidate_root_ev"] = candidate_root_ev
        row["paired_delta_root_ev"] = paired_delta
        split_results.setdefault(model_split, []).append(paired_delta)
        if paired_delta < 0.0:
            negative_models.append({
                "model_sha256": scenario["model_sha256"],
                "model_split": model_split,
                "paired_delta_root_ev": paired_delta,
            })
    domain["validation"] = {
        "model_splits": {
            split: {
                "scenario_count": len(deltas),
                "worst_case_paired_delta_root_ev": min(deltas),
                "negative_scenario_count": sum(delta < 0.0 for delta in deltas),
            }
            for split, deltas in sorted(split_results.items())
        },
        "negative_findings": negative_models,
        "unsupported_cases": [
            "caller-supplied EV, reach, and opportunity values are bound to source bytes but not semantically derived from them",
            "results do not transfer beyond the declared finite model splits",
        ],
    }
    domain["scope"]["source_hashes_are_attestations"] = False
    domain["scope"]["caller_supplied_values"] = True
    domain["scope"]["global_strategy_improvement"] = False
    domain["scope"]["model_set"] = "declared finite scenarios only"
    return domain


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--evaluator", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args(argv)
    try:
        report = run_campaign(args.campaign.resolve(), args.evaluator)
        rendered = json.dumps(report, indent=2, sort_keys=True, allow_nan=False) + "\n"
        if args.output:
            output = args.output.resolve()
            if output == args.campaign.resolve() or output == args.evaluator.resolve():
                fail("report output must not overwrite the campaign or evaluator")
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(rendered, encoding="utf-8")
        else:
            sys.stdout.write(rendered)
    except CampaignError as error:
        print(f"root population-impact campaign: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
