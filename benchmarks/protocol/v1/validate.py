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


def canonical_hash(value: Any) -> str:
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"),
                         ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"), parse_constant=lambda value: (_ for _ in ()).throw(ValueError(f"non-finite JSON number: {value}")))


def finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_manifest(manifest: Any, manifest_path: Path | None = None) -> list[str]:
    errors: list[str] = []
    if not isinstance(manifest, dict) or manifest.get("schema") != "pe-benchmark-game/v1":
        return ["schema must be pe-benchmark-game/v1"]
    required = ("game_id", "track", "rules", "players", "ranges", "state", "payoff", "action_tree", "precision", "abstraction", "normalization")
    errors.extend(f"missing field: {key}" for key in required if key not in manifest)
    if manifest.get("track") not in {"A", "B", "C"}:
        errors.append("track must be A, B, or C")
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
            if manifest.get("normalization", {}).get("range_weights") == "sum_to_one" and all(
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


def validate_report(report: Any) -> list[str]:
    errors: list[str] = []
    if not isinstance(report, dict) or report.get("schema") != "pe-benchmark-run/v1":
        return ["schema must be pe-benchmark-run/v1"]
    for key in ("run_id", "track", "game_sha256", "solver", "conditions", "quality", "resources", "stop_cause", "verification"):
        if key not in report:
            errors.append(f"missing field: {key}")
    if report.get("track") not in {"A", "B", "C"}:
        errors.append("track must be A, B, or C")
    if not valid_hash(report.get("game_sha256")):
        errors.append("game_sha256 must be a lowercase SHA-256 digest")
    if not isinstance(report.get("strategy_artifact_sha256"), str) or not valid_hash(report.get("strategy_artifact_sha256")):
        errors.append("strategy_artifact_sha256 must be a lowercase SHA-256 digest")
    solver = report.get("solver")
    if not isinstance(solver, dict) or any(not isinstance(solver.get(key), str) or not solver[key] for key in ("name", "version", "commit")):
        errors.append("solver must identify non-empty name, version, and commit")
    if not isinstance(report.get("conditions"), dict):
        errors.append("conditions must be an object containing hardware and run settings")
    verification = report.get("verification")
    if not isinstance(verification, dict) or verification.get("status") not in {"verified", "rejected", "pending"}:
        errors.append("verification.status must be verified, rejected, or pending")
    quality = report.get("quality")
    if not isinstance(quality, dict):
        errors.append("quality must be an object")
    else:
        for key in ("metric", "estimate", "method", "target"):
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
        for key in ("wall_seconds", "peak_memory_bytes", "disk_bytes"):
            if key not in resources or not finite_number(resources[key]) or resources[key] < 0:
                errors.append(f"resources.{key} must be finite and non-negative")
    return errors


def compare_reports(left: dict[str, Any], right: dict[str, Any]) -> tuple[bool, list[str]]:
    errors = validate_report(left) + validate_report(right)
    if errors:
        return False, errors
    for key in ("track", "game_sha256", "conditions"):
        if left.get(key) != right.get(key):
            errors.append(f"incomparable: {key} differs")
    for key in ("metric", "target", "method"):
        if left["quality"].get(key) != right["quality"].get(key):
            errors.append(f"incomparable: quality.{key} differs")
    if left.get("track") != "A":
        errors.append("ranking is restricted to Track A pending a separately qualified Track B/C policy")
    if left.get("verification", {}).get("status") != "verified" or right.get("verification", {}).get("status") != "verified":
        errors.append("both runs require independent verification before comparison")
    if left["quality"].get("estimate", math.inf) > left["quality"].get("target", -math.inf):
        errors.append("left run did not reach the declared quality target")
    if right["quality"].get("estimate", math.inf) > right["quality"].get("target", -math.inf):
        errors.append("right run did not reach the declared quality target")
    return not errors, errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    for name in ("manifest", "report"):
        cmd = sub.add_parser(name)
        cmd.add_argument("path", type=Path)
    compare = sub.add_parser("compare")
    compare.add_argument("left", type=Path)
    compare.add_argument("right", type=Path)
    args = parser.parse_args()
    try:
        if args.command == "manifest":
            value = load(args.path)
            errors = validate_manifest(value, args.path.resolve())
            if not errors:
                print(json.dumps({"schema": "pe-benchmark-validation/v1", "valid": True, "game_sha256": canonical_hash(value)}, sort_keys=True))
        elif args.command == "report":
            errors = validate_report(load(args.path))
            if not errors:
                print(json.dumps({"schema": "pe-benchmark-validation/v1", "valid": True}, sort_keys=True))
        else:
            left, right = load(args.left), load(args.right)
            if not isinstance(left, dict) or not isinstance(right, dict):
                errors = ["both reports must be JSON objects"]
            else:
                comparable, errors = compare_reports(left, right)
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
