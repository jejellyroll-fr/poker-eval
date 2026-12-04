#!/usr/bin/env python3
"""Run an opt-in six-seat #459 transfer campaign with active limpers.

The campaign solves one full preflop tree per variant and stack. It compares
the BTN's first-in decision after folds with the BTN decision reached after
the declared fold/limp history in that same frozen solve. Earlier limpers stay
active in the betting tree and retain their own ranges and decisions.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import subprocess
import sys
from typing import Any

from preflop_transfer_campaign import (
    action_names,
    canonical_hash,
    make_domain_input,
    raise_increments,
    run,
    sha256_file,
)
from preflop_transfer_scenarios import ScenarioError, validate_manifest


HERE = Path(__file__).resolve().parent
DEFAULT_HOLDEM_RANGES = (
    "AsKd", "AhKc", "AdKs", "AcKh", "QsJd", "QhJc",
)
DEFAULT_PLO4_RANGES = (
    "AsKdQhJc", "KsQdJhTc", "QsJdTh9c", "JsTd9h8c", "Ts9d8h7c", "9s8d7h6c",
)


def tree_nodes(tree: dict[str, Any]) -> tuple[dict[str, dict[str, Any]], dict[str, int]]:
    nodes = tree.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        raise RuntimeError("multiway tree has no nodes")
    by_id: dict[str, dict[str, Any]] = {}
    indexes: dict[str, int] = {}
    for index, node in enumerate(nodes):
        if not isinstance(node, dict) or not isinstance(node.get("id"), str):
            raise RuntimeError("multiway tree contains a malformed node")
        node_id = node["id"]
        if node_id in by_id:
            raise RuntimeError(f"multiway tree repeats node id {node_id!r}")
        by_id[node_id] = node
        indexes[node_id] = index
    return by_id, indexes


def range_profile_provenance(tree: dict[str, Any], player_count: int = 6) -> list[dict[str, Any]]:
    profiles = tree.get("rangeProfiles")
    if not isinstance(profiles, list):
        raise RuntimeError("multiway tree has no per-seat range profiles")
    by_player: dict[int, dict[str, Any]] = {}
    for profile in profiles:
        if not isinstance(profile, dict):
            raise RuntimeError("multiway tree contains a malformed range profile")
        player = profile.get("player")
        if isinstance(player, bool) or not isinstance(player, int) or not 0 <= player < player_count:
            raise RuntimeError("multiway tree contains an invalid range seat")
        if player in by_player:
            raise RuntimeError(f"multiway tree repeats range seat {player}")
        combos = profile.get("combos")
        if not isinstance(combos, list):
            raise RuntimeError(f"range profile for seat {player} has no combo list")
        complete = profile.get("complete") is True
        total_weight = 0.0
        for combo in combos:
            if not isinstance(combo, dict) or not isinstance(combo.get("hand"), str):
                raise RuntimeError(f"range profile for seat {player} has a malformed combo")
            weight = combo.get("weight")
            if (isinstance(weight, bool) or not isinstance(weight, (int, float)) or
                    not math.isfinite(weight) or weight < 0.0):
                raise RuntimeError(f"range profile for seat {player} has an invalid weight")
            total_weight += float(weight)
        if not complete and (not combos or total_weight <= 0.0):
            raise RuntimeError(f"range profile for seat {player} has no positive range mass")
        by_player[player] = {
            "player": player, "complete": complete,
            "combo_count": len(combos),
            "total_input_weight": total_weight if not complete else None,
            "combo_weights_sha256": canonical_hash(combos),
        }
    if set(by_player) != set(range(player_count)):
        raise RuntimeError("multiway tree must declare a range profile for every seat")
    return [by_player[player] for player in range(player_count)]


def decision_node_for_history(
    tree: dict[str, Any],
    history: list[dict[str, Any]],
    *,
    button_seat: int,
    expected_pot: float,
    expected_to_call: float,
    seat_count: int = 6,
    require_limp: bool = True,
) -> tuple[int, dict[str, Any]]:
    """Follow exact public actions and prove the target decision is multiway."""
    nodes, indexes = tree_nodes(tree)
    current = tree.get("root")
    if not isinstance(current, str) or current not in nodes:
        raise RuntimeError("multiway tree has an invalid root id")
    for record in history:
        if not isinstance(record, dict):
            raise RuntimeError("multiway history contains a malformed action")
        node = nodes[current]
        expected_seat = record.get("seat")
        if node.get("type") != "player" or node.get("player") != expected_seat:
            raise RuntimeError(
                f"history expects seat {expected_seat} but tree node {current} "
                f"belongs to {node.get('player')!r}"
            )
        action_type = "call" if record.get("action") == "limp" else record.get("action")
        actions = node.get("actions")
        if not isinstance(actions, list):
            raise RuntimeError(f"tree node {current} has no action list")
        matches = [action for action in actions
                   if isinstance(action, dict) and action.get("type") == action_type]
        if len(matches) != 1 or not isinstance(matches[0].get("next"), str):
            raise RuntimeError(
                f"tree node {current} does not have one {action_type!r} branch"
            )
        current = matches[0]["next"]
        if current not in nodes:
            raise RuntimeError(f"tree action points to missing node {current!r}")

    node = nodes[current]
    if node.get("type") != "player" or node.get("player") != button_seat:
        raise RuntimeError("declared history does not reach the BTN decision")
    snapshot = node.get("snapshot")
    if not isinstance(snapshot, dict):
        raise RuntimeError("BTN decision has no state snapshot")
    active = snapshot.get("active")
    if (not isinstance(active, list) or len(active) != seat_count or
            any(value not in (0, 1) for value in active)):
        raise RuntimeError("BTN snapshot has an invalid active-player mask")
    active_seats = {seat for seat, is_active in enumerate(active) if is_active}
    limpers = {row["seat"] for row in history if row.get("action") == "limp"}
    required = {0, 1, button_seat, *limpers}
    if not required.issubset(active_seats) or len(active_seats) < 3:
        raise RuntimeError("target BTN node does not retain at least three active players")
    if require_limp and not limpers:
        raise RuntimeError("active multiway target must contain a limp history")
    try:
        pot = float(snapshot["pot"])
        to_call = float(snapshot["to_call"])
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("BTN snapshot has invalid pot or to-call values") from exc
    if abs(pot - expected_pot) > 1e-8 or abs(to_call - expected_to_call) > 1e-8:
        raise RuntimeError(
            f"BTN snapshot is {pot:g} pot / {to_call:g} to call; expected "
            f"{expected_pot:g} / {expected_to_call:g}"
        )
    return indexes[current], {"active_seats": sorted(active_seats), "snapshot": snapshot}


def decision_rows(path: Path, node_index: int, actor: int) -> dict[str, dict[str, Any]]:
    rows: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8") as stream:
        for line_number, line in enumerate(stream, 1):
            record = json.loads(line)
            if (record.get("record") != "decision" or
                    record.get("tree_node_index") != node_index or
                    record.get("actor") != actor):
                continue
            hand = record.get("hand")
            if not isinstance(hand, str) or hand in rows:
                raise RuntimeError(f"invalid or duplicate hand at {path}:{line_number}")
            rows[hand] = record
    if not rows:
        raise RuntimeError(f"no rows for actor P{actor + 1} at tree node {node_index}")
    return rows


def active_context_record(
    *, variant: str, scenario_id: str, stack: float, history: list[dict[str, Any]],
    pot: float, to_call: float, tree_hash: str, policy_hash: str,
    actions: list[str], ranges: list[str], active_seats: list[int],
) -> dict[str, Any]:
    button_seat = 5
    seats = ["SB", "BB", "UTG", "HJ", "CO", "BTN"]
    base = {
        "variant": variant, "scenario_id": scenario_id, "stack_bb": stack,
        "pot_bb": pot, "to_call_bb": to_call, "actor": "BTN",
        "seats": seats, "active_seats": active_seats, "history": history,
        "tree_hash": tree_hash, "policy_hash": policy_hash,
        "actions": actions, "ranges": ranges, "rake": 0,
        "payoff": "chip_ev", "antes": 0,
    }
    game_id = 1 if variant == "holdem" else 2
    fields = {
        "version": 1, "game_id": game_id, "variant_id": game_id,
        "deck_card_count": 52, "street_id": 0,
        "acting_seat": button_seat, "seat_count": len(seats),
        "board_card_count": 0, "board_mask": 0,
        "legal_action_count": len(actions),
    }
    hashes = {
        "decision_context_hash": canonical_hash(base),
        "canonical_game_hash": canonical_hash({
            "game": variant, "seats": seats, "bb": 1, "sb": 0.5,
        }),
        "game_tree_hash": tree_hash,
        "frozen_policy_hash": policy_hash,
        "ordered_history_hash": canonical_hash(history),
        "seat_state_hash": canonical_hash({
            "actor": "BTN", "active_seats": active_seats, "stack_bb": stack,
        }),
        "pot_commitments_stacks_hash": canonical_hash({
            "pot_bb": pot, "to_call_bb": to_call, "stack_bb": stack,
        }),
        "rules_hash": canonical_hash({
            "game": variant, "betting": "no-limit" if variant == "holdem" else "pot-limit",
        }),
        "payoff_hash": canonical_hash("chip_ev"),
        "rake_hash": canonical_hash(0), "antes_hash": canonical_hash(0),
        "legal_actions_hash": canonical_hash(actions),
        "range_provenance_hash": canonical_hash(ranges),
        "chance_provenance_hash": canonical_hash({
            "seeded_solver": True, "board": "preflop", "active_seats": active_seats,
        }),
    }
    return {**fields, **hashes}


def validate_multiway_root(path: Path, *, stack: float) -> None:
    report = json.loads(path.read_text(encoding="utf-8"))
    root = report.get("root")
    if not isinstance(root, dict) or root.get("source") != "explicit-posts":
        raise RuntimeError(f"solver {path} did not use an explicit multiway root")
    expected_posts = [0.5, 1.0, 0.0, 0.0, 0.0, 0.0]
    if root.get("first_to_act") != 2 or root.get("posts") != expected_posts:
        raise RuntimeError(f"solver {path} did not preserve the six-seat blind root")
    if root.get("dead_money") != 0:
        raise RuntimeError(f"solver {path} moved player contributions to dead money")
    stacks = root.get("stacks")
    if not isinstance(stacks, list) or len(stacks) != 6:
        raise RuntimeError(f"solver {path} has invalid six-seat stacks")
    if any(abs(float(value) - stack) > 1e-8 for value in stacks):
        raise RuntimeError(f"solver {path} changed a seat's stack")


def run_six_seat_solve(
    args: argparse.Namespace, *, variant: str, stack: float,
    ranges: list[str], actions: list[str], history: list[dict[str, Any]],
    pot: float, to_call: float, run_dir: Path, require_limp: bool,
) -> dict[str, Any]:
    run_dir.mkdir(parents=True, exist_ok=True)
    tree_path = run_dir / "six-seat-tree.json"
    ev_path = run_dir / "action-ev.jsonl"
    report_path = run_dir / "solver-report.json"
    raises = raise_increments(actions, 1.0, 1.0)
    tree_command = [
        str(args.tree_builder), "--game", variant, "--players", "6",
        *(item for _ in range(6) for item in ("--stack", str(stack))),
        "--first-to-act", "2", "--pot", "1.5", "--to-call", "1",
        "--raises", raises, "--raise-cap", str(args.raise_cap),
        "--output", str(tree_path),
    ]
    for seat, range_text in enumerate(ranges):
        tree_command.extend(("--range", str(seat), range_text))
    run(tree_command, args.timeout_seconds)
    tree = json.loads(tree_path.read_text(encoding="utf-8"))
    ranges_provenance = range_profile_provenance(tree)
    node_index, state = decision_node_for_history(
        tree, history, button_seat=5, expected_pot=pot,
        expected_to_call=to_call, require_limp=require_limp,
    )
    solver_command = [
        str(args.solver), "--game", variant, "--players", "6",
        "--iterations", str(args.iterations), "--samples", "1",
        *(item for _ in range(6) for item in ("--stack", str(stack))),
        "--root-posts", "0.5,1,0,0,0,0", "--root-dead-money", "0",
        "--br-samples", "64", "--ev-samples", str(args.ev_samples),
        "--algorithm", "external-mccfr", "--backend", "cpu_ref",
        "--precision", "f64", "--threads", "1", "--target-mbb", "0",
        "--seed", str(args.seed), "--max-ram", "512", "--desc-limit", "64",
        "--report-rows", "0", "--sb", "0.5", "--bb", "1",
        "--tree", str(tree_path), "--output", str(report_path),
        "--ev-output", str(ev_path),
    ]
    for seat, range_text in enumerate(ranges):
        solver_command.extend((f"--range{seat}", range_text))
    run(solver_command, args.timeout_seconds)
    validate_multiway_root(report_path, stack=stack)
    rows = decision_rows(ev_path, node_index, 5)
    return {
        "rows": rows, "node_index": node_index, "state": state,
        "tree": tree_path, "ev": ev_path, "report": report_path,
        "tree_hash": sha256_file(tree_path), "range_provenance": ranges_provenance,
    }


def run_campaign(args: argparse.Namespace) -> int:
    validation = validate_manifest(args.manifest)
    manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    defaults = manifest["defaults"]
    results: list[dict[str, Any]] = []
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for variant, ranges in (("holdem", args.holdem_ranges), ("plo4", args.plo4_ranges)):
        variant_cases = [case for case in manifest["scenarios"] if case["variant"] == variant]
        source_actions = variant_cases[0]["source_actions"]
        range_list = list(ranges)
        for stack in variant_cases[0]["stack_sweep_bb"]:
            source_history = [
                {"seat": row["seat"], "action": "fold"}
                for row in variant_cases[0]["history"]
            ]
            source_run = run_six_seat_solve(
                args, variant=variant, stack=float(stack), ranges=range_list,
                actions=source_actions, history=source_history,
                pot=float(defaults["small_blind"] + defaults["big_blind"]),
                to_call=float(defaults["big_blind"]),
                run_dir=args.output_dir / variant / f"{stack}bb" / "source",
                require_limp=False,
            )
            source_rows = source_run["rows"]
            for case in variant_cases:
                if case["limper_count"] == 0:
                    continue
                target_run = run_six_seat_solve(
                    args, variant=variant, stack=float(stack), ranges=range_list,
                    actions=case["target_actions"], history=case["history"],
                    pot=float(case["pot"]), to_call=float(case["to_call"]),
                    run_dir=args.output_dir / variant / f"{stack}bb" / case["id"],
                    require_limp=True,
                )
                target_rows = target_run["rows"]
                if set(source_rows) != set(target_rows):
                    raise RuntimeError(
                        f"{case['id']}: source and target hero combo coverage differs"
                    )
                for hand in sorted(source_rows):
                    source_row, target_row = source_rows[hand], target_rows[hand]
                    source_names = action_names(
                        source_row, case["source_actions"],
                        float(defaults["big_blind"]), 1.0,
                    )
                    target_names = action_names(
                        target_row, case["target_actions"],
                        float(defaults["big_blind"]), float(case["to_call"]),
                    )
                    source_policy_hash = canonical_hash([
                        {"descriptor": source_names[index], "probability": action["probability"]}
                        for index, action in enumerate(source_row["actions"])
                    ])
                    target_policy_hash = canonical_hash([
                        {"descriptor": target_names[index], "probability": action["probability"]}
                        for index, action in enumerate(target_row["actions"])
                    ])
                    source_context = active_context_record(
                        variant=variant, scenario_id="first_in_btn", stack=float(stack),
                        history=source_history, pot=float(defaults["small_blind"] + defaults["big_blind"]),
                        to_call=float(defaults["big_blind"]),
                        tree_hash=source_run["tree_hash"],
                        policy_hash=source_policy_hash, actions=source_names,
                        ranges=range_list,
                        active_seats=source_run["state"]["active_seats"],
                    )
                    target_context = active_context_record(
                        variant=variant, scenario_id=case["id"], stack=float(stack),
                        history=case["history"], pot=float(case["pot"]),
                        to_call=float(case["to_call"]), tree_hash=target_run["tree_hash"],
                        policy_hash=target_policy_hash, actions=target_names,
                        ranges=range_list,
                        active_seats=target_run["state"]["active_seats"],
                    )
                    domain_input = make_domain_input(
                        case, source_row, target_row, source_names, target_names,
                        source_context, target_context,
                    )
                    run_dir = args.output_dir / variant / f"{stack}bb" / case["id"]
                    domain_input_path = run_dir / f"transfer-input-{hand}.json"
                    domain_input_path.write_text(
                        json.dumps(domain_input, sort_keys=True, indent=2) + "\n",
                        encoding="utf-8",
                    )
                    completed = subprocess.run(
                        [str(args.transfer_report), "--input", str(domain_input_path)],
                        capture_output=True, text=True, timeout=args.timeout_seconds,
                    )
                    if completed.returncode:
                        raise RuntimeError(
                            f"transfer assessment failed for {case['id']} {hand}: "
                            f"{completed.stderr.strip()}"
                        )
                    results.append({
                        "case_id": case["id"], "variant": variant,
                        "limper_count": case["limper_count"],
                        "active_player_count": len(target_run["state"]["active_seats"]),
                        "active_seats": target_run["state"]["active_seats"],
                        "stack_bb": stack, "hand": hand,
                        "source_node": source_run["node_index"],
                        "target_node": target_run["node_index"],
                        "conditional_history_reach": case["conditional_reach"],
                        "combo_reach_weight": None,
                        "range_prior_inputs": range_list,
                        "range_profile_provenance": target_run["range_provenance"],
                        "source_tree_sha256": source_run["tree_hash"],
                        "target_tree_sha256": target_run["tree_hash"],
                        "source_action_ev_sha256": sha256_file(source_run["ev"]),
                        "target_action_ev_sha256": sha256_file(target_run["ev"]),
                        "mapping_hash": case["mapping_hash"],
                        **json.loads(completed.stdout),
                    })
    output = {
        "schema": "pe-preflop-transfer-active-multiway/v1",
        "validation": validation,
        "scope": {
            "type": "six_seat_active_multiway_conditional",
            "raise_cap_per_round": args.raise_cap,
            "active_limper_counts": [1, 2],
            "active_players_include_blinds_limpers_and_btn": True,
            "source_and_target_use_six_seat_solved_trees": True,
            "variants": ["holdem", "plo4"],
            "stack_sweep_bb": [20, 40, 100],
            "range_weighted_root_reach": "unavailable; per-combo action rows only",
            "population_claim": False,
            "global_exploitability_claim": False,
        },
        "solver": {
            "iterations": args.iterations, "ev_samples_per_action": args.ev_samples,
            "seed": args.seed, "algorithm": "external-mccfr",
            "backend": "cpu_ref", "payoff": "chip_ev", "rake": 0,
            "raise_cap_per_round": args.raise_cap,
        },
        "result_count": len(results), "results": results,
    }
    output_path = args.output_dir / "active-multiway-transfer-campaign.json"
    output_path.write_text(json.dumps(output, sort_keys=True, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "complete", "result_count": len(results), "report": str(output_path)}))
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, default=HERE / "preflop_transfer_scenarios.json")
    parser.add_argument("--tree-builder", type=Path, required=True)
    parser.add_argument("--solver", type=Path, required=True)
    parser.add_argument("--transfer-report", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    parser.add_argument("--iterations", type=int, default=2000)
    parser.add_argument("--ev-samples", type=int, default=64)
    parser.add_argument("--seed", type=int, default=20261204)
    parser.add_argument("--timeout-seconds", type=int, default=900)
    parser.add_argument("--raise-cap", type=int, default=1)
    parser.add_argument("--holdem-ranges", nargs=6, default=DEFAULT_HOLDEM_RANGES)
    parser.add_argument("--plo4-ranges", nargs=6, default=DEFAULT_PLO4_RANGES)
    args = parser.parse_args(argv)
    if min(args.iterations, args.ev_samples, args.timeout_seconds) <= 0:
        parser.error("iterations, ev-samples and timeout-seconds must be positive")
    if not 1 <= args.raise_cap <= 4:
        parser.error("raise-cap must be between 1 and 4 for the bounded multiway campaign")
    args.holdem_ranges = tuple(args.holdem_ranges)
    args.plo4_ranges = tuple(args.plo4_ranges)
    try:
        return run_campaign(args)
    except (OSError, ValueError, ScenarioError, RuntimeError,
            subprocess.TimeoutExpired) as exc:
        print(f"active multiway preflop campaign failed: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
