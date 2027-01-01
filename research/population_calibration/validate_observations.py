#!/usr/bin/env python3
"""Validate versioned aggregate observations for population calibration (#460).

This is an offline input adapter. It validates provenance shape, legal-action
ordering, counts and optional non-identifiability witnesses; calibration math
remains in the solver-domain C API.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any


SCHEMA = "pe-population-observations/v1"
HASH_RE = re.compile(r"^sha256:[0-9a-f]{64}$")
DEFAULT_FIXTURE = Path(__file__).with_name("synthetic_observations_v1.json")
TOLERANCE = 1e-10
MAX_EXACT_COUNT = 9007199254740991
ACTION_ID_BYTES = 97


class ObservationError(ValueError):
    pass


def fail(message: str) -> None:
    raise ObservationError(message)


def exact_keys(value: Any, required: set[str], allowed: set[str], label: str) -> None:
    if not isinstance(value, dict):
        fail(f"{label} must be an object")
    missing = required - set(value)
    extra = set(value) - allowed
    if missing:
        fail(f"{label} is missing keys: {', '.join(sorted(missing))}")
    if extra:
        fail(f"{label} has unsupported keys: {', '.join(sorted(extra))}")


def finite_number(value: Any) -> bool:
    return (not isinstance(value, bool) and isinstance(value, (int, float))
            and math.isfinite(value))


def iso_utc(value: Any, label: str) -> datetime:
    if not isinstance(value, str):
        fail(f"{label} must be an ISO-8601 UTC timestamp")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ObservationError(f"{label} is not a valid timestamp") from exc
    if parsed.tzinfo is None or parsed.utcoffset() != timezone.utc.utcoffset(parsed):
        fail(f"{label} must include a UTC offset")
    return parsed


def context_hash(context: dict[str, Any]) -> str:
    payload = json.dumps(context, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def normalized_input(dataset: dict[str, Any]) -> str:
    uncertainty = dataset["uncertainty"]
    lines = [
        "pe-population-calibration-input/v1",
        f"dataset_id\t{dataset['dataset_id']}",
        f"prior_per_action\t{uncertainty['prior_per_action']:.17g}",
        f"confidence_level\t{uncertainty['confidence_level']:.17g}",
    ]
    for observation in dataset["observations"]:
        actions = observation["legal_actions"]
        identifiers = "|".join(action["id"] for action in actions)
        counts = "|".join(str(observation["observed_counts"][action["id"]]) for action in actions)
        lines.append("\t".join((
            "row", observation["context_sha256"], observation["context"]["variant"],
            str(observation["opportunities"]), str(len(actions)), identifiers, counts,
        )))
    return "\n".join(lines) + "\n"


def validate_witness(witness: Any, observation: dict[str, Any], index: int) -> None:
    exact_keys(witness, {"observation_index", "hand_classes", "latent_policies"},
               {"observation_index", "hand_classes", "latent_policies"},
               "non_identifiability_witness")
    if not isinstance(witness, dict) or witness.get("observation_index") != index:
        fail("non_identifiability_witness must target an existing observation")
    actions = [item["id"] for item in observation["legal_actions"]]
    classes = witness.get("hand_classes")
    policies = witness.get("latent_policies")
    if not isinstance(classes, list) or len(classes) < 2 or not isinstance(policies, list) or len(policies) < 2:
        fail("non-identifiability witness requires at least two classes and policies")
    class_ids: list[str] = []
    class_weights: list[float] = []
    for row in classes:
        exact_keys(row, {"id", "weight"}, {"id", "weight"}, "hand class")
        if not isinstance(row, dict) or not isinstance(row.get("id"), str) or row["id"] in class_ids:
            fail("hand-class ids must be unique strings")
        weight = row.get("weight")
        if not finite_number(weight) or weight < 0.0:
            fail("hand-class weights must be finite and non-negative")
        class_ids.append(row["id"])
        class_weights.append(float(weight))
    if abs(sum(class_weights) - 1.0) > TOLERANCE:
        fail("hand-class weights must sum to one")

    aggregates: list[dict[str, float]] = []
    normalized_policies: list[list[float]] = []
    policy_ids: set[str] = set()
    for policy in policies:
        exact_keys(policy, {"id", "by_hand_class"}, {"id", "by_hand_class"}, "latent policy")
        if not isinstance(policy, dict) or not isinstance(policy.get("id"), str) or policy["id"] in policy_ids:
            fail("latent policy ids must be unique strings")
        policy_ids.add(policy["id"])
        by_class = policy.get("by_hand_class")
        if not isinstance(by_class, dict) or set(by_class) != set(class_ids):
            fail("each latent policy must define every hand class exactly once")
        aggregate = {action: 0.0 for action in actions}
        normalized_policy: list[float] = []
        for class_id, weight in zip(class_ids, class_weights):
            distribution = by_class[class_id]
            if not isinstance(distribution, dict) or set(distribution) != set(actions):
                fail("latent policy distributions must use the complete legal action vocabulary")
            values = [distribution[action] for action in actions]
            if any(not finite_number(value) or value < 0.0 for value in values):
                fail("latent policy frequencies must be finite and non-negative")
            if abs(sum(values) - 1.0) > TOLERANCE:
                fail("each hand-conditional policy must sum to one")
            normalized_policy.extend(float(value) for value in values)
            for action, value in zip(actions, values):
                aggregate[action] += weight * float(value)
        aggregates.append(aggregate)
        normalized_policies.append(normalized_policy)

    first = aggregates[0]
    for aggregate in aggregates[1:]:
        if any(abs(aggregate[action] - first[action]) > TOLERANCE for action in actions):
            fail("latent policies do not share the same aggregate frequencies")
    opportunities = observation["opportunities"]
    counts = observation["observed_counts"]
    if opportunities == 0:
        fail("a non-identifiability witness needs positive observed opportunities")
    for action in actions:
        observed_frequency = counts[action] / opportunities
        if abs(first[action] - observed_frequency) > TOLERANCE:
            fail("latent aggregate does not match the observed action frequency")
    first_policy = normalized_policies[0]
    if not any(
        any(abs(value - first_value) > TOLERANCE
            for value, first_value in zip(policy, first_policy))
        for policy in normalized_policies[1:]
    ):
        fail("witness policies must be distinct at the hand-class level")


def validate_dataset(dataset: Any) -> dict[str, Any]:
    if not isinstance(dataset, dict) or dataset.get("schema") != SCHEMA:
        fail(f"schema must be {SCHEMA}")
    exact_keys(dataset,
               {"schema", "dataset_id", "source", "sampling_window", "selection", "uncertainty", "observations"},
               {"schema", "dataset_id", "source", "sampling_window", "selection", "uncertainty", "observations", "non_identifiability_witness"},
               "dataset")
    if (not isinstance(dataset.get("dataset_id"), str) or not dataset["dataset_id"] or
            len(dataset["dataset_id"].encode("utf-8")) >= 257 or
            any(ord(character) < 0x20 for character in dataset["dataset_id"])):
        fail("dataset_id must be a non-empty string")

    source = dataset.get("source")
    exact_keys(source, {"kind", "reference", "artifact_sha256"},
               {"kind", "reference", "artifact_sha256"}, "source")
    if not isinstance(source, dict) or not isinstance(source.get("kind"), str) or source.get("kind") not in {
        "synthetic", "manual_aggregate", "imported_aggregate"
    } or not isinstance(source.get("reference"), str) or not source["reference"]:
        fail("source kind/reference are required")
    artifact_hash = source.get("artifact_sha256")
    if source["kind"] == "imported_aggregate" and not (isinstance(artifact_hash, str) and HASH_RE.fullmatch(artifact_hash)):
        fail("imported aggregate sources require a SHA-256 artifact hash")
    if artifact_hash is not None and (not isinstance(artifact_hash, str) or not HASH_RE.fullmatch(artifact_hash)):
        fail("artifact_sha256 must be null or a lowercase SHA-256 reference")

    window = dataset.get("sampling_window")
    exact_keys(window, {"start_utc", "end_utc"}, {"start_utc", "end_utc"}, "sampling_window")
    if iso_utc(window.get("start_utc"), "sampling_window.start_utc") >= iso_utc(window.get("end_utc"), "sampling_window.end_utc"):
        fail("sampling window end must be later than start")

    selection = dataset.get("selection")
    exact_keys(selection,
               {"private_cards_observed", "showdown_only", "censoring", "selection_bias_corrected"},
               {"private_cards_observed", "showdown_only", "censoring", "selection_bias_corrected"},
               "selection")
    if (not isinstance(selection, dict) or not isinstance(selection.get("private_cards_observed"), bool)
            or not isinstance(selection.get("showdown_only"), bool)
            or not isinstance(selection.get("censoring"), str) or not selection["censoring"]
            or selection.get("selection_bias_corrected") is not False):
        fail("selection metadata must declare card visibility, showdown selection, censoring and no bias correction")
    uncertainty = dataset.get("uncertainty")
    exact_keys(uncertainty, {"method", "confidence_level", "prior_per_action"},
               {"method", "confidence_level", "prior_per_action"}, "uncertainty")
    if not isinstance(uncertainty, dict) or uncertainty.get("method") != "wilson-marginal-dirichlet-symmetric-v1":
        fail("uncertainty method must be wilson-marginal-dirichlet-symmetric-v1")
    confidence = uncertainty.get("confidence_level")
    prior = uncertainty.get("prior_per_action")
    if not finite_number(confidence) or not 0.0 < confidence < 1.0:
        fail("confidence_level must be in (0, 1)")
    if not finite_number(prior) or prior <= 0.0:
        fail("prior_per_action must be positive and finite")

    observations = dataset.get("observations")
    if not isinstance(observations, list) or not observations or len(observations) > 100000:
        fail("observations must contain between 1 and 100000 contexts")
    seen_contexts: set[str] = set()
    total_actions = 0
    for index, observation in enumerate(observations):
        observation_label = f"observation[{index}]"
        exact_keys(observation,
                   {"context", "context_sha256", "opportunity_definition", "opportunities", "legal_actions", "observed_counts"},
                   {"context", "context_sha256", "opportunity_definition", "opportunities", "legal_actions", "observed_counts", "solver_decision_context_sha256"},
                   observation_label)
        solver_context_hash = observation.get("solver_decision_context_sha256")
        if solver_context_hash is not None and not (
                isinstance(solver_context_hash, str) and HASH_RE.fullmatch(solver_context_hash)):
            fail(f"observation[{index}] solver_decision_context_sha256 is invalid")
        context = observation.get("context")
        exact_keys(context,
                   {"variant", "stakes_bb", "rake_pct", "rake_cap_bb", "table_size", "actor_position", "ordered_history"},
                   {"variant", "stakes_bb", "rake_pct", "rake_cap_bb", "table_size", "actor_position", "ordered_history"},
                   f"{observation_label}.context")
        expected_hash = context_hash(context)
        if observation.get("context_sha256") != expected_hash:
            fail(f"observation[{index}] context_sha256 does not match its canonical context")
        if expected_hash in seen_contexts:
            fail("duplicate context identity")
        seen_contexts.add(expected_hash)
        variant = context.get("variant")
        if not isinstance(variant, str) or variant not in {"holdem", "plo4", "plo5", "plo6"}:
            fail(f"observation[{index}] has an unsupported variant")
        stakes = context.get("stakes_bb")
        rake_pct = context.get("rake_pct")
        rake_cap = context.get("rake_cap_bb")
        seats = context.get("table_size")
        if not finite_number(stakes) or stakes <= 0.0:
            fail(f"observation[{index}] stakes_bb must be positive")
        if not finite_number(rake_pct) or not 0.0 <= rake_pct <= 100.0:
            fail(f"observation[{index}] rake_pct must be in [0, 100]")
        if not finite_number(rake_cap) or rake_cap < 0.0:
            fail(f"observation[{index}] rake_cap_bb must be non-negative")
        if not isinstance(seats, int) or isinstance(seats, bool) or not 2 <= seats <= 10:
            fail(f"observation[{index}] table_size must be in [2, 10]")
        if not isinstance(context.get("actor_position"), str) or not context["actor_position"]:
            fail(f"observation[{index}] actor_position is required")
        history = context.get("ordered_history")
        if not isinstance(history, list) or any(not isinstance(item, dict) for item in history):
            fail(f"observation[{index}] ordered_history must be an ordered array of action records")
        for item in history:
            if not {"seat", "position", "action"}.issubset(item) or set(item) - {"seat", "position", "action", "size_bb"}:
                fail(f"observation[{index}] history records require seat, position and action")
        prior_seats = [item.get("seat") for item in history]
        if any(not isinstance(seat, int) or isinstance(seat, bool) or not 0 <= seat < seats for seat in prior_seats):
            fail(f"observation[{index}] history seats must be valid")
        for item in history:
            if not isinstance(item.get("position"), str) or not item["position"] or not isinstance(item.get("action"), str) or not item["action"]:
                fail(f"observation[{index}] history positions/actions must be non-empty strings")
            if "size_bb" in item and item["size_bb"] is not None and (not finite_number(item["size_bb"]) or item["size_bb"] < 0.0):
                fail(f"observation[{index}] history size_bb must be non-negative or null")
        if not isinstance(observation.get("opportunity_definition"), str) or not observation["opportunity_definition"]:
            fail(f"observation[{index}] opportunity_definition is required")
        opportunities = observation.get("opportunities")
        if not isinstance(opportunities, int) or isinstance(opportunities, bool) or not 0 <= opportunities <= MAX_EXACT_COUNT:
            fail(f"observation[{index}] opportunities is outside the exact count bound")
        actions = observation.get("legal_actions")
        if not isinstance(actions, list) or not 1 <= len(actions) <= 256:
            fail(f"observation[{index}] legal_actions must contain between 1 and 256 actions")
        action_ids: list[str] = []
        for action in actions:
            exact_keys(action, {"id", "kind", "size_bb"},
                       {"id", "kind", "size_bb", "solver_descriptor"},
                       f"observation[{index}] legal action")
            if (not isinstance(action, dict) or not isinstance(action.get("id"), str) or
                    not action["id"] or len(action["id"].encode("utf-8")) >= ACTION_ID_BYTES or
                    "|" in action["id"] or any(ord(character) < 0x20 for character in action["id"])):
                fail(f"observation[{index}] each legal action needs an id")
            action_id, kind, size = action["id"], action.get("kind"), action.get("size_bb")
            if action_id in action_ids or not isinstance(kind, str) or kind not in {"fold", "check", "call", "limp", "raise", "bet", "all_in"}:
                fail(f"observation[{index}] action ids must be unique and kinds recognized")
            solver_descriptor = action.get("solver_descriptor")
            if solver_descriptor is not None and (
                    not isinstance(solver_descriptor, str) or not solver_descriptor or
                    len(solver_descriptor.encode("utf-8")) >= ACTION_ID_BYTES):
                fail(f"observation[{index}] solver_descriptor must be a bounded string")
            if kind in {"raise", "bet", "limp", "all_in"}:
                if not finite_number(size) or size <= 0.0:
                    fail(f"observation[{index}] sizing action {action_id} needs a positive size_bb")
            elif size is not None:
                fail(f"observation[{index}] non-sizing action {action_id} must have null size_bb")
            action_ids.append(action_id)
        counts = observation.get("observed_counts")
        if not isinstance(counts, dict) or set(counts) != set(action_ids):
            fail(f"observation[{index}] observed_counts must name every legal action exactly once")
        total = 0
        for action_id in action_ids:
            count = counts[action_id]
            if not isinstance(count, int) or isinstance(count, bool) or not 0 <= count <= MAX_EXACT_COUNT:
                fail(f"observation[{index}] count for {action_id} is invalid")
            total += count
        if total > opportunities:
            fail(f"observation[{index}] action counts exceed opportunities")
        total_actions += len(actions)

    witness = dataset.get("non_identifiability_witness")
    if witness is not None:
        index = witness.get("observation_index") if isinstance(witness, dict) else None
        if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < len(observations):
            fail("non_identifiability_witness observation_index is invalid")
        validate_witness(witness, observations[index], index)

    return {
        "schema": SCHEMA,
        "dataset_id": dataset["dataset_id"],
        "contexts": len(observations),
        "action_slots": total_actions,
        "hand_conditional_policy_identified": False,
        "selection_bias_corrected": False,
        "status": "valid",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", nargs="?", type=Path, default=DEFAULT_FIXTURE)
    parser.add_argument("--normalized-tsv", type=Path,
                        help="write validated count vectors for pe-population-calibrate")
    args = parser.parse_args(argv)
    try:
        dataset = json.loads(args.manifest.read_text(encoding="utf-8"))
        result = validate_dataset(dataset)
        if args.normalized_tsv:
            if args.normalized_tsv.resolve() == args.manifest.resolve():
                fail("normalized output must not overwrite the source manifest")
            args.normalized_tsv.write_text(normalized_input(dataset), encoding="utf-8")
    except (OSError, UnicodeError, json.JSONDecodeError, ObservationError) as exc:
        print(f"invalid population observation dataset: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
