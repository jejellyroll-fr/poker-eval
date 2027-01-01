#!/usr/bin/env python3
"""Validate the frozen synthetic RFI-to-limper scenario corpus for issue #459.

This checks scenario identity, ordered preflop history, reach arithmetic,
contributions, pot size, legal raise bounds over the declared stack sweep and
explicit action translations, including caller-validated many-to-one
translations. It does not run a poker solver or claim population frequencies
or EV results.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import sys
from typing import Any


SCHEMA = "pe-preflop-transfer-scenarios/v1"
DEFAULT_MANIFEST = Path(__file__).with_name("preflop_transfer_scenarios.json")
RAISE_RE = re.compile(r"^raise_to:([0-9]+(?:\.[0-9]+)?)bb$")
TOLERANCE = 1e-9


class ScenarioError(ValueError):
    pass


def fail(case_id: str, message: str) -> None:
    raise ScenarioError(f"{case_id}: {message}")


def close(left: float, right: float) -> bool:
    return math.isfinite(left) and math.isfinite(right) and abs(left - right) <= TOLERANCE


def number(case: dict[str, Any], key: str, case_id: str) -> float:
    value = case.get(key)
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        fail(case_id, f"{key} must be a finite number")
    return float(value)


def validate_raise_sizes(
    case_id: str,
    actions: list[str],
    variant: str,
    pot: float,
    to_call: float,
    stack: float,
    big_blind: float,
    vocabulary: str,
) -> None:
    pot_limit_max = pot + 2.0 * to_call
    for action in actions:
        if action in {"fold", "call"}:
            continue
        match = RAISE_RE.fullmatch(action)
        if not match:
            fail(case_id, f"unsupported {vocabulary} action descriptor {action!r}")
        raise_to = float(match.group(1))
        if raise_to + TOLERANCE < 2.0 * big_blind:
            fail(case_id, f"{vocabulary} {action} is below the minimum preflop raise-to")
        if raise_to > stack + TOLERANCE:
            fail(case_id, f"{vocabulary} {action} exceeds the BTN stack")
        if variant == "plo4" and raise_to > pot_limit_max + TOLERANCE:
            fail(case_id, f"{vocabulary} {action} exceeds the PLO pot-limit maximum {pot_limit_max:g}bb")


def validate_case(case: dict[str, Any], defaults: dict[str, Any]) -> None:
    case_id = case.get("id")
    if not isinstance(case_id, str) or not case_id:
        fail("<unknown>", "id must be a non-empty string")
    variant = case.get("variant")
    if variant not in {"holdem", "plo4"}:
        fail(case_id, "variant must be holdem or plo4")
    if case.get("actor_seat", defaults["button_seat"]) != defaults["button_seat"]:
        fail(case_id, "all matched cases must keep the BTN actor")

    history = case.get("history")
    if not isinstance(history, list) or len(history) != len(defaults["seat_order_before_button"]):
        fail(case_id, "history must contain exactly the seats before the BTN")
    previous_seat = -1
    observed_limpers = 0
    reach = 1.0
    for row, expected_seat in zip(history, defaults["seat_order_before_button"]):
        if not isinstance(row, dict) or row.get("seat") != expected_seat:
            fail(case_id, "history seats must follow the declared order")
        if row["seat"] <= previous_seat:
            fail(case_id, "history must be strictly ordered")
        previous_seat = row["seat"]
        action = row.get("action")
        if action == "fold":
            if "amount" in row:
                fail(case_id, "fold history rows cannot contribute chips")
        elif action == "limp":
            amount = number(row, "amount", case_id)
            if not close(amount, defaults["big_blind"]):
                fail(case_id, "a limp must complete exactly one big blind")
            observed_limpers += 1
        else:
            fail(case_id, "history actions must be folds or limps; raises are outside this fixture")
        probability = number(row, "probability", case_id)
        if probability < 0.0 or probability > 1.0:
            fail(case_id, "history action probabilities must be in [0, 1]")
        reach *= probability

    if case.get("limper_count") != observed_limpers:
        fail(case_id, "limper_count disagrees with the ordered history")
    if observed_limpers not in (0, 1, 2):
        fail(case_id, "only zero, one or two limpers are in scope")
    limper_seats = [row["seat"] for row in history if row["action"] == "limp"]
    expected_position_profile = (
        "rfi" if not limper_seats else "seats_" + "_".join(map(str, limper_seats))
    )
    if case.get("limper_position_profile") != expected_position_profile:
        fail(case_id, "limper_position_profile must encode the ordered limper seats")
    if not close(number(case, "conditional_reach", case_id), reach):
        fail(case_id, "conditional_reach does not equal the product of history probabilities")

    stacks = case.get("stacks")
    posts = case.get("posts")
    seats = defaults["seat_count"]
    if not isinstance(stacks, list) or len(stacks) != seats:
        fail(case_id, f"stacks must contain {seats} seats")
    if not isinstance(posts, list) or len(posts) != seats:
        fail(case_id, f"posts must contain {seats} seats")
    if any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0.0
           for v in stacks + posts):
        fail(case_id, "stacks and posts must be finite non-negative numbers")
    if any(posts[i] > stacks[i] for i in range(seats)):
        fail(case_id, "a forced post cannot exceed its stack")
    expected_posts = [defaults["small_blind"], defaults["big_blind"], 0, 0, 0, 0]
    for row in history:
        if row["action"] == "limp":
            expected_posts[row["seat"]] = defaults["big_blind"]
    if any(not close(float(posts[i]), float(expected_posts[i])) for i in range(seats)):
        fail(case_id, "posts do not match blinds and limps in history")
    pot = number(case, "pot", case_id)
    if not close(pot, sum(float(v) for v in posts)):
        fail(case_id, "pot must equal forced posts plus limp contributions")
    to_call = number(case, "to_call", case_id)
    if not close(to_call, defaults["big_blind"]):
        fail(case_id, "BTN to_call must remain one big blind in these no-raise histories")

    source = case.get("source_actions")
    target = case.get("target_actions")
    mapping = case.get("source_to_target_action")
    if (not isinstance(source, list) or not source or
            any(not isinstance(action, str) for action in source) or
            len(source) != len(set(source))):
        fail(case_id, "source_actions must be a non-empty list without duplicates")
    if (not isinstance(target, list) or not target or
            any(not isinstance(action, str) for action in target) or
            len(target) != len(set(target))):
        fail(case_id, "target_actions must be a non-empty list without duplicates")
    if "fold" not in target or "call" not in target:
        fail(case_id, "target vocabulary must include fold and call")
    if "fold" not in source or "call" not in source:
        fail(case_id, "first-in source vocabulary must include fold and call")
    if not isinstance(mapping, dict) or set(mapping) != set(source):
        fail(case_id, "every source action must have one explicit target mapping")
    mapped = list(mapping.values())
    if (any(not isinstance(action, str) for action in mapped) or
            any(action not in target for action in mapped)):
        fail(case_id, "action mappings must reference legal target actions")
    mapping_payload = {
        "variant": variant,
        "source_actions": source,
        "target_actions": target,
        "mapping": mapping,
    }
    canonical_mapping = json.dumps(
        mapping_payload, sort_keys=True, separators=(",", ":")
    ).encode("utf-8")
    expected_mapping_hash = "sha256:" + hashlib.sha256(canonical_mapping).hexdigest()
    if case.get("mapping_hash") != expected_mapping_hash:
        fail(case_id, "mapping_hash must match the canonical explicit action mapping")

    stack_sweep = case.get("stack_sweep_bb")
    if (not isinstance(stack_sweep, list) or not stack_sweep or
            any(isinstance(v, bool) or not isinstance(v, (int, float)) or
                not math.isfinite(v) or v <= defaults["big_blind"]
                for v in stack_sweep) or len(stack_sweep) != len(set(stack_sweep))):
        fail(case_id, "stack_sweep_bb must contain unique finite effective stacks above the big blind")
    if set(stack_sweep) != {20, 40, 100}:
        fail(case_id, "the frozen stack sweep must cover 20, 40 and 100bb")
    max_swept_stack = max(float(value) for value in stack_sweep)
    button_seat = defaults["button_seat"]
    if not close(float(stacks[button_seat]), max_swept_stack):
        fail(case_id, "stacks[button_seat] must equal the largest declared BTN stack variant")
    if any(float(stacks[seat]) + TOLERANCE < max_swept_stack
           for seat in range(seats) if seat != button_seat):
        fail(case_id, "opponent stacks must cover the largest declared BTN stack variant")

    source_pot = defaults["small_blind"] + defaults["big_blind"]
    for actor_stack in stack_sweep:
        validate_raise_sizes(
            case_id, source, variant, source_pot, to_call, float(actor_stack),
            defaults["big_blind"], f"source at {actor_stack:g}bb",
        )
        validate_raise_sizes(
            case_id, target, variant, pot, to_call, float(actor_stack),
            defaults["big_blind"], f"target at {actor_stack:g}bb",
        )


def validate_manifest(path: Path) -> dict[str, Any]:
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ScenarioError(f"cannot read manifest: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("schema") != SCHEMA:
        raise ScenarioError(f"manifest schema must be {SCHEMA}")
    defaults = manifest.get("defaults")
    cases = manifest.get("scenarios")
    if not isinstance(defaults, dict) or not isinstance(cases, list) or not cases:
        raise ScenarioError("manifest requires defaults and a non-empty scenarios array")
    if defaults.get("seat_count") != 6 or defaults.get("button_seat") != 5:
        raise ScenarioError("the current matched fixture requires six seats and BTN seat 5")
    if defaults.get("seat_order_before_button") != [2, 3, 4]:
        raise ScenarioError("the current fixture requires ordered pre-BTN seats [2, 3, 4]")
    for key in ("small_blind", "big_blind"):
        number(defaults, key, "defaults")
    identifiers = [case.get("id") if isinstance(case, dict) else None for case in cases]
    if any(not isinstance(value, str) or not value for value in identifiers) or len(set(identifiers)) != len(identifiers):
        raise ScenarioError("scenario ids must be unique non-empty strings")
    coverage = {(case.get("variant"), case.get("limper_count")) for case in cases if isinstance(case, dict)}
    required = {(variant, count) for variant in ("holdem", "plo4") for count in (0, 1, 2)}
    if coverage != required:
        raise ScenarioError("scenarios must cover Hold'em and PLO4 with 0, 1 and 2 limpers exactly")
    position_coverage = {
        (case.get("variant"), case.get("limper_position_profile"))
        for case in cases if isinstance(case, dict)
    }
    required_positions = {
        (variant, profile)
        for variant in ("holdem", "plo4")
        for profile in (
            "rfi", "seats_2", "seats_3", "seats_4",
            "seats_2_3", "seats_2_4", "seats_3_4",
        )
    }
    if not required_positions.issubset(position_coverage):
        raise ScenarioError(
            "scenarios must cover every pre-BTN limper-seat profile for both variants"
        )
    for case in cases:
        validate_case(case, defaults)
    stack_variants = sum(len(case["stack_sweep_bb"]) for case in cases)
    return {
        "schema": SCHEMA,
        "scenario_count": len(cases),
        "stack_variant_count": stack_variants,
        "status": "valid",
        "scope": "structural_inputs_only",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("manifest", nargs="?", type=Path, default=DEFAULT_MANIFEST)
    args = parser.parse_args(argv)
    try:
        result = validate_manifest(args.manifest)
    except ScenarioError as exc:
        print(f"invalid preflop transfer scenarios: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
