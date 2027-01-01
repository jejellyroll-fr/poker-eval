#!/usr/bin/env python3
"""Validate benchmark manifests and reports using only the Python stdlib."""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import sys
from typing import Any

SCHEMA_DIR = Path(__file__).resolve().parent


def validate_schema(value: Any, schema: dict[str, Any], path: str = "$", root: dict[str, Any] | None = None) -> list[str]:
    """Small JSON Schema subset used by these checked-in draft-2020-12 schemas."""
    root = schema if root is None else root
    if "$ref" in schema:
        target: Any = root
        reference = schema["$ref"]
        if not reference.startswith("#/$defs/"):
            raise ValueError(f"unsupported JSON Schema reference: {reference}")
        for part in reference[2:].split("/"):
            target = target[part]
        return validate_schema(value, target, path, root)
    errors: list[str] = []
    if "if" in schema:
        branch = "else" if validate_schema(value, schema["if"], path, root) else "then"
        if branch in schema:
            errors.extend(validate_schema(value, schema[branch], path, root))
    if "not" in schema and not validate_schema(value, schema["not"], path, root):
        errors.append(f"{path} matches a forbidden schema")
    expected = schema.get("type")
    types = {
        "object": lambda item: isinstance(item, dict),
        "array": lambda item: isinstance(item, list),
        "string": lambda item: isinstance(item, str),
        "integer": lambda item: isinstance(item, int) and not isinstance(item, bool),
        "number": finite_number,
        "boolean": lambda item: isinstance(item, bool),
        "null": lambda item: item is None,
    }
    if expected is not None:
        allowed = expected if isinstance(expected, list) else [expected]
        if not any(types[kind](value) for kind in allowed):
            return [f"{path} must have JSON type {' or '.join(allowed)}"]
    if "const" in schema and value != schema["const"]:
        errors.append(f"{path} must equal {schema['const']!r}")
    if "enum" in schema and value not in schema["enum"]:
        errors.append(f"{path} must be one of {schema['enum']!r}")
    if isinstance(value, dict):
        for key in schema.get("required", []):
            if key not in value:
                errors.append(f"{path}.{key} is required")
        properties = schema.get("properties", {})
        for key, item in value.items():
            if key in properties:
                errors.extend(validate_schema(item, properties[key], f"{path}.{key}", root))
            elif schema.get("additionalProperties") is False:
                errors.append(f"{path}.{key} is not allowed")
    if isinstance(value, list) and "items" in schema:
        for index, item in enumerate(value):
            errors.extend(validate_schema(item, schema["items"], f"{path}[{index}]", root))
    if isinstance(value, str) and len(value) < schema.get("minLength", 0):
        errors.append(f"{path} is shorter than minLength")
    if isinstance(value, list) and len(value) < schema.get("minItems", 0):
        errors.append(f"{path} has fewer than minItems")
    if finite_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            errors.append(f"{path} is below minimum")
        if "exclusiveMinimum" in schema and value <= schema["exclusiveMinimum"]:
            errors.append(f"{path} must be greater than exclusiveMinimum")
        if "maximum" in schema and value > schema["maximum"]:
            errors.append(f"{path} is above maximum")
    if isinstance(value, str) and "pattern" in schema:
        import re
        if re.fullmatch(schema["pattern"], value) is None:
            errors.append(f"{path} does not match required pattern")
    return errors


def validate_document(value: Any, schema_name: str) -> list[str]:
    schema = json.loads((SCHEMA_DIR / schema_name).read_text(encoding="utf-8"))
    return validate_schema(value, schema)


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"non-finite JSON number: {value}")))


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_manifest(manifest: Any, manifest_path: Path | None = None) -> list[str]:
    errors: list[str] = validate_document(manifest, "game-manifest.schema.json")
    if not isinstance(manifest, dict) or manifest.get("schema") != "pe-benchmark-game/v1":
        return ["schema must be pe-benchmark-game/v1"]
    required = ("game_id", "track", "rules", "players", "ranges", "state", "payoff", "action_tree", "precision", "abstraction", "normalization")
    errors.extend(f"missing field: {key}" for key in required if key not in manifest)
    track = manifest.get("track")
    if not isinstance(track, str) or track not in {"A", "B", "C"}:
        errors.append("track must be A, B, or C")
    abstraction = manifest.get("abstraction")
    if isinstance(abstraction, dict):
        if "model_fingerprint_fnv1a64" in abstraction and not valid_fnv1a64(abstraction["model_fingerprint_fnv1a64"]):
            errors.append("abstraction.model_fingerprint_fnv1a64 must be a lowercase 64-bit fingerprint")
    players, ranges = manifest.get("players"), manifest.get("ranges")
    if not isinstance(players, list) or len(players) < 2:
        errors.append("players must contain at least two positions")
    if not isinstance(ranges, list) or len(ranges) != (len(players) if isinstance(players, list) else -1):
        errors.append("ranges must contain exactly one weighted range per player")
    elif any(not isinstance(row, list) or not row for row in ranges):
        errors.append("each player range must contain at least one hand")
    else:
        for player, row in enumerate(ranges):
            seen_hands: set[str] = set()
            for item in row:
                if not isinstance(item, dict) or not isinstance(item.get("hand"), str) or not finite_number(item.get("weight")) or item["weight"] <= 0:
                    errors.append(f"ranges[{player}] entries require hand and positive finite weight")
                    break
                if item["hand"] in seen_hands:
                    errors.append(f"ranges[{player}] contains duplicate hand {item['hand']!r}")
                    break
                seen_hands.add(item["hand"])
            normalization = manifest.get("normalization")
            if isinstance(normalization, dict) and normalization.get("range_weights") == "sum_to_one" and all(
                isinstance(item, dict) and finite_number(item.get("weight")) for item in row
            ) and not math.isclose(sum(item["weight"] for item in row), 1.0, rel_tol=0.0, abs_tol=1e-9):
                errors.append(f"ranges[{player}] weights must sum to one")
    state = manifest.get("state")
    if isinstance(state, dict) and (not finite_number(state.get("pot")) or state["pot"] < 0):
        errors.append("state.pot must be a finite non-negative number")
    payoff = manifest.get("payoff")
    if isinstance(payoff, dict) and (not finite_number(payoff.get("rake")) or payoff["rake"] < 0):
        errors.append("payoff.rake must be a finite non-negative number")
    action_tree = manifest.get("action_tree")
    if isinstance(action_tree, dict) and not valid_hash(action_tree.get("sha256")):
        errors.append("action_tree.sha256 must be a lowercase SHA-256 digest")
    elif isinstance(action_tree, dict):
        artifact = action_tree.get("artifact")
        if not isinstance(artifact, str) or not artifact:
            errors.append("action_tree.artifact must identify the hashed topology artifact")
        elif manifest_path is not None:
            artifact_path = (manifest_path.parent / artifact).resolve()
            try:
                artifact_hash = hashlib.sha256(artifact_path.read_bytes()).hexdigest()
            except OSError as error:
                errors.append(f"cannot read action_tree.artifact {artifact!r}: {error}")
            else:
                if artifact_hash != action_tree["sha256"]:
                    errors.append("action_tree.sha256 does not match the artifact bytes")
    if manifest.get("track") == "A":
        if not isinstance(manifest.get("oracle"), dict) or manifest["oracle"].get("available") is not True:
            errors.append("Track A requires oracle.available=true")
        if isinstance(manifest.get("abstraction"), dict) and manifest["abstraction"].get("kind") != "none":
            errors.append("Track A requires abstraction.kind=none")
    elif manifest.get("track") == "B":
        if not valid_hash(manifest.get("original_game_sha256")):
            errors.append("Track B requires original_game_sha256")
        lift = manifest.get("lift_artifact")
        if not isinstance(lift, dict) or not valid_hash(lift.get("sha256")):
            errors.append("Track B requires a hashed lift_artifact")
    elif manifest.get("track") == "C":
        if not valid_hash(manifest.get("original_game_sha256")):
            errors.append("Track C requires original_game_sha256")
    return errors


def valid_hash(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 64 and all(c in "0123456789abcdef" for c in value)


def valid_fnv1a64(value: Any) -> bool:
    return isinstance(value, str) and len(value) == 16 and all(c in "0123456789abcdef" for c in value)


def validate_report(report: Any) -> list[str]:
    errors: list[str] = validate_document(report, "run-report.schema.json")
    if not isinstance(report, dict) or report.get("schema") != "pe-benchmark-run/v1":
        return ["schema must be pe-benchmark-run/v1"]
    for key in ("run_id", "track", "game_sha256", "solver", "conditions", "quality", "resources", "stop_cause", "verification"):
        if key not in report:
            errors.append(f"missing field: {key}")
    track = report.get("track")
    if not isinstance(track, str) or track not in {"A", "B", "C"}:
        errors.append("track must be A, B, or C")
    if not valid_hash(report.get("game_sha256")):
        errors.append("game_sha256 must be a lowercase SHA-256 digest")
    if not isinstance(report.get("strategy_artifact_sha256"), str) or not valid_hash(report.get("strategy_artifact_sha256")):
        errors.append("strategy_artifact_sha256 must be a lowercase SHA-256 digest")
    solver = report.get("solver")
    if not isinstance(solver, dict) or any(not isinstance(solver.get(key), str) or not solver[key] for key in ("name", "version", "commit")):
        errors.append("solver must identify non-empty name, version, and commit")
    elif "algorithm" in solver and (not isinstance(solver["algorithm"], str) or not solver["algorithm"]):
        errors.append("solver.algorithm must be a non-empty string when present")
    elif "parameters" in solver and not isinstance(solver["parameters"], dict):
        errors.append("solver.parameters must be an object when present")
    if not isinstance(report.get("conditions"), dict):
        errors.append("conditions must be an object containing hardware and run settings")
    verification = report.get("verification")
    verification_status = verification.get("status") if isinstance(verification, dict) else None
    if (not isinstance(verification_status, str) or
            verification_status not in {"verified", "rejected", "pending"}):
        errors.append("verification.status must be verified, rejected, or pending")
    quality = report.get("quality")
    if not isinstance(quality, dict):
        errors.append("quality must be an object")
    else:
        for key in ("metric", "direction", "estimate", "method", "target"):
            if key not in quality:
                errors.append(f"quality.{key} is required")
        for key in ("estimate", "target", "lower", "upper"):
            if key in quality and not finite_number(quality[key]):
                errors.append(f"quality.{key} must be finite")
        if finite_number(quality.get("lower")) and finite_number(quality.get("upper")) and quality["lower"] > quality["upper"]:
            errors.append("quality.lower must not exceed quality.upper")
    resources = report.get("resources")
    if not isinstance(resources, dict):
        errors.append("resources must be an object")
    else:
        for key in ("wall_seconds", "solver_process_seconds", "verification_seconds", "peak_memory_bytes", "disk_bytes"):
            if key not in resources or not finite_number(resources[key]) or resources[key] < 0:
                errors.append(f"resources.{key} must be finite and non-negative")
    model = report.get("abstraction_model")
    if isinstance(model, dict):
        distribution = model.get("bucket_distribution")
        if isinstance(distribution, list):
            if len(distribution) != model.get("bucket_count"):
                errors.append("abstraction_model.bucket_distribution length must equal bucket_count")
            if sum(count for count in distribution if isinstance(count, int) and not isinstance(count, bool)) != model.get("training_hand_count"):
                errors.append("abstraction_model.bucket_distribution must sum to training_hand_count")
        if isinstance(model.get("cache_entries"), int) and isinstance(model.get("cache_capacity"), int) and model["cache_entries"] > model["cache_capacity"]:
            errors.append("abstraction_model.cache_entries must not exceed cache_capacity")
        if model.get("preprocessing_timing_available") is False and model.get("preprocessing_nanoseconds") != 0:
            errors.append("abstraction_model.preprocessing_nanoseconds must be zero when timing is unavailable")
    return errors


def validate_report_manifest(report: Any, manifest: Any) -> list[str]:
    """Check abstraction provenance against the game manifest when declared."""
    errors: list[str] = []
    if not isinstance(report, dict) or not isinstance(manifest, dict):
        return errors
    abstraction = manifest.get("abstraction")
    model = report.get("abstraction_model")
    if isinstance(abstraction, dict):
        expected_policy = abstraction.get("policy_id")
        expected_fingerprint = abstraction.get("model_fingerprint_fnv1a64")
        if expected_policy is not None:
            if not isinstance(model, dict):
                errors.append("manifest declares abstraction.policy_id but report has no abstraction_model")
            else:
                if model.get("policy_id") != expected_policy:
                    errors.append("report.abstraction_model.policy_id does not match manifest")
                if model.get("provenance_available") is not True:
                    errors.append("manifest-pinned abstraction policy requires available model provenance")
        if expected_fingerprint is not None:
            if not isinstance(model, dict) or model.get("fingerprint_fnv1a64") != expected_fingerprint:
                errors.append("report.abstraction_model.fingerprint_fnv1a64 does not match manifest")
    return errors


def validate_report_for_manifest(
    report: Any,
    manifest: Any,
    manifest_path: Path | None = None,
) -> list[str]:
    errors = validate_report(report) + validate_manifest(manifest, manifest_path)
    if errors:
        return errors
    if report.get("game_sha256") != canonical_hash(manifest):
        errors.append("report.game_sha256 does not match the supplied game manifest")
    if report.get("track") != manifest.get("track"):
        errors.append("report.track does not match the supplied game manifest")
    if report.get("conditions", {}).get("precision") != manifest.get("precision"):
        errors.append("report.conditions.precision does not match the supplied game manifest")
    errors.extend(validate_report_manifest(report, manifest))
    return errors


def compare_reports(
    left: dict[str, Any],
    right: dict[str, Any],
    left_manifest: dict[str, Any] | None = None,
    right_manifest: dict[str, Any] | None = None,
    left_manifest_path: Path | None = None,
    right_manifest_path: Path | None = None,
) -> tuple[bool, list[str]]:
    if left_manifest is None or right_manifest is None:
        return False, ["both game manifests are required for a Track A comparison"]
    errors = validate_report_for_manifest(left, left_manifest, left_manifest_path)
    errors.extend(validate_report_for_manifest(right, right_manifest, right_manifest_path))
    if errors:
        return False, errors
    for key in ("track", "game_sha256", "conditions"):
        if left.get(key) != right.get(key):
            errors.append(f"incomparable: {key} differs")
    for key in ("metric", "direction", "target", "method"):
        if left["quality"].get(key) != right["quality"].get(key):
            errors.append(f"incomparable: quality.{key} differs")
    if left.get("track") != "A":
        errors.append("ranking is restricted to Track A pending a separately qualified Track B/C policy")
    if left.get("verification", {}).get("status") != "verified" or right.get("verification", {}).get("status") != "verified":
        errors.append("both runs require independent verification before comparison")
    for label, report in (("left", left), ("right", right)):
        quality = report["quality"]
        estimate, target = quality["estimate"], quality["target"]
        reached = (estimate <= target if quality["direction"] == "lower_is_better"
                   else estimate >= target)
        if not reached:
            errors.append(f"{label} run did not reach the declared quality target")
    return not errors, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "report"):
        cmd = sub.add_parser(name)
        cmd.add_argument("path", type=Path)
        if name == "report":
            cmd.add_argument("--manifest", type=Path)
    compare = sub.add_parser("compare")
    compare.add_argument("left", type=Path)
    compare.add_argument("right", type=Path)
    compare.add_argument("--left-manifest", type=Path, required=True)
    compare.add_argument("--right-manifest", type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == "manifest":
            value = load(args.path)
            errors = validate_manifest(value, args.path.resolve())
            if not errors:
                print(json.dumps({"schema": "pe-benchmark-validation/v1", "valid": True, "game_sha256": canonical_hash(value)}, sort_keys=True))
        elif args.command == "report":
            report = load(args.path)
            if args.manifest:
                manifest = load(args.manifest)
                errors = validate_report_for_manifest(report, manifest,
                                                      args.manifest.resolve())
            else:
                errors = validate_report(report)
            if not errors:
                print(json.dumps({"schema": "pe-benchmark-validation/v1", "valid": True}, sort_keys=True))
        else:
            left, right = load(args.left), load(args.right)
            left_manifest = load(args.left_manifest)
            right_manifest = load(args.right_manifest)
            if not isinstance(left, dict) or not isinstance(right, dict):
                errors = ["both reports must be JSON objects"]
            else:
                comparable, errors = compare_reports(left, right,
                                                     left_manifest, right_manifest,
                                                     args.left_manifest.resolve(),
                                                     args.right_manifest.resolve())
                if comparable:
                    print(json.dumps({"schema": "pe-benchmark-comparison/v1", "comparable": True, "left_wall_seconds": left["resources"]["wall_seconds"], "right_wall_seconds": right["resources"]["wall_seconds"], "left_peak_memory_bytes": left["resources"]["peak_memory_bytes"], "right_peak_memory_bytes": right["resources"]["peak_memory_bytes"]}, sort_keys=True))
        if errors:
            print(json.dumps({"schema": "pe-benchmark-validation/v1", "valid": False, "errors": errors}, indent=2), file=sys.stderr)
            return 1
        return 0
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"invalid benchmark input: {error}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
