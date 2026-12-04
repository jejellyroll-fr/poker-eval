#!/usr/bin/env python3
"""Run bounded paired RFI/limper solves and score transfers through the C domain API.

This is an opt-in two-player conditional campaign. Limpers are represented as
dead money in the target pot and are not active after the BTN decision. The
checked-in combo pair is exploratory and does not support population claims.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

from preflop_transfer_scenarios import ScenarioError, validate_manifest


HERE = Path(__file__).resolve().parent
DEFAULT_MANIFEST = HERE / "preflop_transfer_scenarios.json"
DEFAULT_HANDS = {
    "holdem": ("AsAh", "KcKd"),
    "plo4": ("AsAhAdAc", "KsKhKdKc"),
}


def canonical_hash(value: Any) -> str:
    payload = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return "sha256:" + hashlib.sha256(payload).hexdigest()


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return "sha256:" + digest.hexdigest()


def run(command: list[str], timeout: int) -> None:
    result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
    if result.returncode:
        raise RuntimeError(
            f"command failed ({result.returncode}): {command[0]}\n"
            f"stdout:\n{result.stdout[-3000:]}\nstderr:\n{result.stderr[-3000:]}"
        )


def raise_increments(actions: list[str], big_blind: float, to_call_bb: float) -> str:
    sizes: list[str] = []
    for action in actions:
        if action.startswith("raise_to:"):
            suffix = action.removeprefix("raise_to:").removesuffix("bb")
            increment_bb = float(suffix) - to_call_bb
            size = increment_bb * big_blind
            if not math.isfinite(size) or size <= 0:
                raise ScenarioError(f"invalid raise size in {action!r}")
            sizes.append(format(size, ".12g"))
    if not sizes:
        raise ScenarioError("solver tree needs at least one declared raise size")
    return ",".join(dict.fromkeys(sizes))


def root_rows(path: Path) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            record = json.loads(line)
            if record.get("record") != "decision":
                continue
            if record.get("tree_node_index") != 0 or record.get("actor") != 0:
                continue
            hand = record.get("hand")
            if not isinstance(hand, str) or hand in rows:
                raise RuntimeError(f"invalid or duplicate root hand at {path}:{line_number}")
            actions = record.get("actions")
            if not isinstance(actions, list) or not actions:
                raise RuntimeError(f"root decision has no actions at {path}:{line_number}")
            rows[hand] = record
    if not rows:
        raise RuntimeError(f"no BTN root decisions found in {path}")
    return rows


def require_close(actual: Any, expected: float, description: str) -> None:
    try:
        value = float(actual)
    except (TypeError, ValueError) as exc:
        raise RuntimeError(f"{description}: expected {expected:g}, got {actual!r}") from exc
    if not math.isfinite(value) or abs(value - expected) > 1e-8:
        raise RuntimeError(f"{description}: expected {expected:g}, got {value:g}")


def validate_tree_root(path: Path, *, pot: float, to_call: float, stack: float) -> None:
    tree = json.loads(path.read_text(encoding="utf-8"))
    root_id = tree.get("root")
    root = next((node for node in tree.get("nodes", []) if node.get("id") == root_id), None)
    snapshot = root.get("snapshot") if root else None
    if not isinstance(snapshot, dict):
        raise RuntimeError(f"tree {path} has no declared root snapshot")
    require_close(snapshot.get("pot"), pot, f"tree root pot in {path}")
    require_close(snapshot.get("to_call"), to_call, f"tree root to-call in {path}")
    if snapshot.get("to_act") != 0 or snapshot.get("first_to_act") != 0:
        raise RuntimeError(f"tree {path} does not place BTN at root seat 0")
    stacks = snapshot.get("stacks")
    if not isinstance(stacks, list) or len(stacks) != 2:
        raise RuntimeError(f"tree {path} has invalid root stacks")
    for seat, value in enumerate(stacks):
        require_close(value, stack, f"tree root stack seat {seat} in {path}")


def validate_solver_root(path: Path, *, pot: float, dead_money: float,
                         stack: float) -> None:
    report = json.loads(path.read_text(encoding="utf-8"))
    root = report.get("root")
    if not isinstance(root, dict) or root.get("source") != "explicit-posts":
        raise RuntimeError(f"solver {path} did not use the explicit preflop root")
    require_close(root.get("pot"), pot, f"solver root pot in {path}")
    require_close(root.get("dead_money"), dead_money,
                  f"solver root dead money in {path}")
    if root.get("first_to_act") != 0:
        raise RuntimeError(f"solver {path} does not seat BTN at root seat 0")
    for key, expected in (("posts", (0.0, 1.0)),
                          ("stacks", (stack, stack))):
        actual = root.get(key)
        if not isinstance(actual, list) or len(actual) != 2:
            raise RuntimeError(f"solver {path} has invalid root {key}")
        for seat, value in enumerate(actual):
            require_close(value, expected[seat],
                          f"solver root {key} seat {seat} in {path}")


def action_names(
    row: dict[str, Any], declared_actions: list[str], big_blind: float, to_call_bb: float,
) -> list[str]:
    names: list[str] = []
    for action in row["actions"]:
        raw = action.get("descriptor")
        if not isinstance(raw, str):
            raise RuntimeError("solver report has an invalid root action descriptor")
        lower = raw.casefold()
        if lower in {"fold", "call", "check"}:
            canonical = lower
        else:
            match = re.fullmatch(r"RAISE\s+([0-9]+(?:\.[0-9]+)?)", raw, flags=re.IGNORECASE)
            if not match:
                raise RuntimeError(f"unsupported native solver action descriptor {raw!r}")
            raise_to_bb = float(match.group(1)) / big_blind + to_call_bb
            candidates = []
            for candidate in declared_actions:
                if candidate.startswith("raise_to:"):
                    candidate_bb = float(candidate.removeprefix("raise_to:").removesuffix("bb"))
                    if abs(candidate_bb - raise_to_bb) <= 1e-8:
                        candidates.append(candidate)
            if len(candidates) != 1:
                raise RuntimeError(
                    f"native {raw!r} is an increment; its raise-to size {raise_to_bb:g}bb "
                    f"does not match one declared action"
                )
            canonical = candidates[0]
        names.append(canonical)
    if len(names) != len(set(names)) or set(names) != set(declared_actions):
        raise RuntimeError(
            f"solver root actions {names} differ from declared actions {declared_actions}"
        )
    return names


def context_record(
    *,
    variant: str,
    scenario_id: str,
    stack: float,
    history: list[dict[str, Any]],
    pot: float,
    to_call: float,
    tree_hash: str,
    policy_hash: str,
    actions: list[str],
    ranges: tuple[str, str],
    role: str,
) -> dict[str, Any]:
    game_id = 1 if variant == "holdem" else 2
    base = {
        "variant": variant,
        "scenario_id": scenario_id,
        "stack_bb": stack,
        "pot_bb": pot,
        "to_call_bb": to_call,
        "actor": "BTN",
        "seats": ["BTN", "BB"],
        "history": history,
        "tree_hash": tree_hash,
        "policy_hash": policy_hash,
        "actions": actions,
        "ranges": list(ranges),
        "rake": 0,
        "payoff": "chip_ev",
        "antes": 0,
    }
    fields = {
        "version": 1,
        "game_id": game_id,
        "variant_id": game_id,
        "deck_card_count": 52,
        "street_id": 0,
        "acting_seat": 0,
        "seat_count": 2,
        "board_card_count": 0,
        "board_mask": 0,
        "legal_action_count": len(actions),
    }
    hashes = {
        "decision_context_hash": canonical_hash({"role": role, **base}),
        "canonical_game_hash": canonical_hash({"game": variant, "seats": 2, "bb": 1, "sb": 0.5}),
        "game_tree_hash": tree_hash,
        "frozen_policy_hash": policy_hash,
        "ordered_history_hash": canonical_hash(history),
        "seat_state_hash": canonical_hash({"actor": "BTN", "seats": ["BTN", "BB"], "stack_bb": stack}),
        "pot_commitments_stacks_hash": canonical_hash({"pot_bb": pot, "to_call_bb": to_call, "stack_bb": stack}),
        "rules_hash": canonical_hash({"game": variant, "betting": "no-limit" if variant == "holdem" else "pot-limit"}),
        "payoff_hash": canonical_hash("chip_ev"),
        "rake_hash": canonical_hash(0),
        "antes_hash": canonical_hash(0),
        "legal_actions_hash": canonical_hash(actions),
        "range_provenance_hash": canonical_hash(list(ranges)),
        "chance_provenance_hash": canonical_hash({"seeded_solver": True, "board": "preflop"}),
    }
    return {**fields, **hashes}


def make_domain_input(
    case: dict[str, Any],
    source_row: dict[str, Any],
    target_row: dict[str, Any],
    source_names: list[str],
    target_names: list[str],
    source_context: dict[str, Any],
    target_context: dict[str, Any],
) -> dict[str, Any]:
    source_mapping = case["source_to_target_action"]
    if set(source_names) != set(source_mapping):
        raise RuntimeError(
            f"{case['id']}: source solver actions {source_names} differ from the explicit mapping {list(source_mapping)}"
        )
    if set(target_names) != set(case["target_actions"]):
        raise RuntimeError(
            f"{case['id']}: target solver actions {target_names} differ from declared actions {case['target_actions']}"
        )
    target_index = {name: index for index, name in enumerate(target_names)}
    mapping = []
    for name in source_names:
        target_name = source_mapping[name]
        if target_name not in target_index:
            raise RuntimeError(f"{case['id']}: unmapped target action {target_name!r}")
        mapping.append(target_index[target_name])
    source_actions = [
        {"descriptor": source_names[index], "probability": action["probability"]}
        for index, action in enumerate(source_row["actions"])
    ]
    target_actions = [
        {
            "descriptor": target_names[index],
            "probability": action["probability"],
            "ev_bb": action["ev_bb"],
            "standard_error_bb": action["standard_error_bb"],
        }
        for index, action in enumerate(target_row["actions"])
    ]
    if any(action["ev_bb"] is None or action["standard_error_bb"] is None for action in target_actions):
        raise RuntimeError(f"{case['id']}: target conditional action EV coverage is incomplete")
    return {
        "schema": "pe-preflop-transfer-input/v1",
        "source_limper_count": 0,
        "target_limper_count": case["limper_count"],
        "source_context": source_context,
        "target_context": target_context,
        "mapping_hash": case["mapping_hash"],
        "source_actions": source_actions,
        "target_actions": target_actions,
        "source_to_target_action": mapping,
        "uncertainty_multiplier": 1.96,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--tree-builder", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--transfer-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=2000)
    parser.add_argument("--ev-samples", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--holdem-hands", nargs=2, default=DEFAULT_HANDS["holdem"])
    parser.add_argument("--plo4-hands", nargs=2, default=DEFAULT_HANDS["plo4"])
    args = parser.parse_args(argv)
    if min(args.iterations, args.ev_samples, args.timeout_seconds) <= 0:
        parser.error("iterations, ev-samples and timeout-seconds must be positive")
    try:
        validation = validate_manifest(args.manifest)
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
        defaults = manifest["defaults"]
        args.output_dir.mkdir(parents=True, exist_ok=True)
        big_blind = float(defaults["big_blind"])
        small_blind = float(defaults["small_blind"])
        runs: dict[str, dict[str, Any]] = {}
        for variant in ("holdem", "plo4"):
            source_actions = next(case["source_actions"] for case in manifest["scenarios"] if case["variant"] == variant)
            raises = raise_increments(source_actions, big_blind, big_blind)
            ranges = tuple(args.holdem_hands if variant == "holdem" else args.plo4_hands)
            for stack in (20, 40, 100):
                key = f"{variant}_{stack}bb"
                run_dir = args.output_dir / "source" / key
                run_dir.mkdir(parents=True, exist_ok=True)
                tree = run_dir / "tree.json"
                ev_path = run_dir / "action-ev.jsonl"
                report_path = run_dir / "solver-report.json"
                run([
                    str(args.tree_builder), "--game", variant, "--players", "2",
                    "--stack", str(stack), "--stack", str(stack), "--first-to-act", "0",
                    "--pot", str(small_blind + big_blind), "--to-call", str(big_blind),
                    "--raises", raises, "--output", str(tree),
                ], args.timeout_seconds)
                validate_tree_root(
                    tree, pot=small_blind + big_blind,
                    to_call=big_blind, stack=float(stack))
                run([
                    str(args.solver), "--game", variant, "--players", "2",
                    "--iterations", str(args.iterations), "--samples", "1",
                    "--stack", str(stack), "--root-posts", f"0,{big_blind}",
                    "--root-dead-money", str(small_blind),
                    "--br-samples", "64", "--ev-samples", str(args.ev_samples),
                    "--algorithm", "external-mccfr", "--backend", "cpu_ref",
                    "--precision", "f64", "--threads", "1", "--target-mbb", "0",
                    "--seed", str(args.seed), "--max-ram", "512", "--desc-limit", "64",
                    "--report-rows", "0", "--sb", str(small_blind), "--bb", str(big_blind),
                    "--range0", ranges[0], "--range1", ranges[1], "--tree", str(tree),
                    "--output", str(report_path), "--ev-output", str(ev_path),
                ], args.timeout_seconds)
                validate_solver_root(
                    report_path, pot=small_blind + big_blind,
                    dead_money=small_blind, stack=float(stack))
                runs[key] = {
                    "tree": tree,
                    "ev": ev_path,
                    "rows": root_rows(ev_path),
                    "ranges": ranges,
                }

        result_rows: list[dict[str, Any]] = []
        for case in manifest["scenarios"]:
            variant = case["variant"]
            ranges = runs[f"{variant}_20bb"]["ranges"]
            for stack in case["stack_sweep_bb"]:
                key = f"{variant}_{stack}bb"
                source_run = runs[key]
                run_dir = args.output_dir / "targets" / case["id"] / key
                run_dir.mkdir(parents=True, exist_ok=True)
                tree = run_dir / "tree.json"
                ev_path = run_dir / "action-ev.jsonl"
                report_path = run_dir / "solver-report.json"
                run([
                    str(args.tree_builder), "--game", variant, "--players", "2",
                    "--stack", str(stack), "--stack", str(stack), "--first-to-act", "0",
                    "--pot", str(case["pot"]), "--to-call", str(case["to_call"]),
                    "--raises", raise_increments(
                        case["target_actions"], big_blind, float(case["to_call"])),
                    "--output", str(tree),
                ], args.timeout_seconds)
                validate_tree_root(
                    tree, pot=float(case["pot"]),
                    to_call=float(case["to_call"]), stack=float(stack))
                run([
                    str(args.solver), "--game", variant, "--players", "2",
                    "--iterations", str(args.iterations), "--samples", "1",
                    "--stack", str(stack), "--root-posts", f"0,{case['to_call']}",
                    "--root-dead-money", str(float(case["pot"]) - float(case["to_call"])),
                    "--br-samples", "64", "--ev-samples", str(args.ev_samples),
                    "--algorithm", "external-mccfr", "--backend", "cpu_ref",
                    "--precision", "f64", "--threads", "1", "--target-mbb", "0",
                    "--seed", str(args.seed), "--max-ram", "512", "--desc-limit", "64",
                    "--report-rows", "0", "--sb", str(small_blind), "--bb", str(big_blind),
                    "--range0", ranges[0], "--range1", ranges[1], "--tree", str(tree),
                    "--output", str(report_path), "--ev-output", str(ev_path),
                ], args.timeout_seconds)
                validate_solver_root(
                    report_path, pot=float(case["pot"]),
                    dead_money=float(case["pot"]) - float(case["to_call"]),
                    stack=float(stack))
                target_rows = root_rows(ev_path)
                source_rows = source_run["rows"]
                shared_hands = sorted(set(source_rows) & set(target_rows))
                if not shared_hands:
                    raise RuntimeError(f"{case['id']}: source and target have no identical root combos")
                if set(source_rows) != set(target_rows):
                    raise RuntimeError(f"{case['id']}: source and target combo coverage differs")
                for hand in shared_hands:
                    source_row, target_row = source_rows[hand], target_rows[hand]
                    source_names = action_names(
                        source_row, case["source_actions"], big_blind, big_blind)
                    target_names = action_names(
                        target_row, case["target_actions"], big_blind,
                        float(case["to_call"]))
                    source_policy_hash = canonical_hash([
                        {"descriptor": source_names[index], "probability": a["probability"]}
                        for index, a in enumerate(source_row["actions"])
                    ])
                    target_policy_hash = canonical_hash([
                        {"descriptor": target_names[index], "probability": a["probability"]}
                        for index, a in enumerate(target_row["actions"])
                    ])
                    source_history = [
                        {"seat": row["seat"], "action": "fold"}
                        for row in case["history"]
                    ]
                    source_context = context_record(
                        variant=variant, scenario_id="first_in_btn", stack=stack,
                        history=source_history, pot=small_blind + big_blind,
                        to_call=big_blind, tree_hash=sha256_file(source_run["tree"]),
                        policy_hash=source_policy_hash,
                        actions=source_names, ranges=ranges, role="source_first_in",
                    )
                    target_context = context_record(
                        variant=variant, scenario_id=case["id"], stack=stack,
                        history=case["history"], pot=case["pot"], to_call=case["to_call"],
                        tree_hash=sha256_file(tree), policy_hash=target_policy_hash,
                        actions=target_names, ranges=ranges, role="target_limped_pot",
                    )
                    domain_input = make_domain_input(
                        case, source_row, target_row, source_names, target_names,
                        source_context, target_context,
                    )
                    domain_input_path = run_dir / f"transfer-input-{hand}.json"
                    domain_input_path.write_text(
                        json.dumps(domain_input, sort_keys=True, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    scored = subprocess.run(
                        [str(args.transfer_report), "--input", str(domain_input_path)],
                        capture_output=True, text=True, timeout=args.timeout_seconds,
                    )
                    if scored.returncode:
                        raise RuntimeError(
                            f"domain transfer assessment failed for {case['id']} {hand}: "
                            f"{scored.stderr.strip()}"
                        )
                    result = json.loads(scored.stdout)
                    result_rows.append({
                        "case_id": case["id"], "variant": variant,
                        "limper_count": case["limper_count"], "stack_bb": stack,
                        "hand": hand,
                        "conditional_history_reach": case["conditional_reach"],
                        "combo_reach_weight": None,
                        "source_tree_sha256": sha256_file(source_run["tree"]),
                        "target_tree_sha256": sha256_file(tree),
                        "source_ev_artifact_sha256": sha256_file(source_run["ev"]),
                        "target_ev_artifact_sha256": sha256_file(ev_path),
                        "mapping_hash": case["mapping_hash"],
                        **result,
                    })
        output = {
            "schema": "pe-preflop-transfer-campaign/v1",
            "validation": validation,
            "scope": {
                "type": "two_player_conditional_dead_money",
                "conditional_limper_counts": [0, 1, 2],
                "variants": ["holdem", "plo4"],
                "stack_sweep_bb": [20, 40, 100],
                "selected_combo_pair_per_variant": True,
                "population_claim": False,
                "combo_reach": "unavailable; rows remain per-combo",
                "global_exploitability_claim": False,
            },
            "solver": {
                "iterations": args.iterations,
                "ev_samples_per_action": args.ev_samples,
                "seed": args.seed,
                "algorithm": "external-mccfr",
                "backend": "cpu_ref",
                "payoff": "chip_ev",
                "rake": 0,
            },
            "result_count": len(result_rows),
            "results": result_rows,
        }
        args.output_dir.mkdir(parents=True, exist_ok=True)
        (args.output_dir / "transfer-campaign.json").write_text(
            json.dumps(output, sort_keys=True, indent=2) + "\n", encoding="utf-8",
        )
        print(json.dumps({"status": "complete", "result_count": len(result_rows),
                          "report": str(args.output_dir / "transfer-campaign.json")}))
        return 0
    except (OSError, ValueError, ScenarioError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"preflop transfer campaign failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
