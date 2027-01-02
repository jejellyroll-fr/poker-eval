#!/usr/bin/env python3
"""Export and independently certify native CFR on the neural pilot's river game."""

import argparse
import hashlib
import json
import math
import platform
import resource
import subprocess  # nosec B404
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research/sequence_form"))
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.strategy_interop.verify_neural_policies import verify


def card_mask(cards):
    ranks, suits = "23456789TJQKA", "cdhs"
    if len(set(cards)) != len(cards):
        raise ValueError("duplicate card")
    return sum(1 << (ranks.index(card[0]) + 13 * suits.index(card[1])) for card in cards)


def build_identity(binary):
    """Hash project libraries and CMake configuration for a standard build tree."""
    root = binary.resolve().parent.parent
    cache = root / "CMakeCache.txt"
    if not cache.is_file():
        return None
    libraries = {}
    for pattern in ("libpoker*.so*", "libpoker*.dylib", "poker*.dll"):
        for path in root.rglob(pattern):
            resolved = path.resolve()
            if resolved.is_file() and resolved.is_relative_to(root):
                libraries[str(resolved.relative_to(root))] = hashlib.sha256(resolved.read_bytes()).hexdigest()
    return {"cmake_cache_sha256": hashlib.sha256(cache.read_bytes()).hexdigest(),
            "project_libraries": dict(sorted(libraries.items()))}


def native_ranges(scenario):
    ranges = []
    for rows in scenario["weighted_ranges"]:
        if not rows or len(rows) > 64:
            raise ValueError("native bridge supports 1 to 64 hands per range")
        hands = sorted((card_mask(row["cards"]), float(row["weight"])) for row in rows)
        if len({mask for mask, _ in hands}) != len(hands) or any(
                not math.isfinite(w) or w <= 0 for _, w in hands):
            raise ValueError("native bridge requires unique positive-weight hands")
        ranges.append(hands)
    if len(ranges) != 2:
        raise ValueError("requires two ranges")
    return ranges


def native_export(game, ranges, result):
    rows = result["rows"]
    if [row["key"] for row in rows] != list(range(4)):
        raise ValueError("native export must contain four ordered infosets")
    indices = [{mask: index for index, (mask, _) in enumerate(r)} for r in ranges]
    stack, exported = [game.new_initial_state()], {}
    while stack:
        state = stack.pop()
        if state.is_terminal():
            continue
        if state.is_chance_node():
            stack.extend(state.child(a) for a, p in state.chance_outcomes() if p > 0)
            continue
        player = state.current_player()
        facing = bool(state.history_actions and state.history_actions[-1] == 1)
        key = 2 * player + int(facing)
        hand = game.outcomes[state.outcome_index][f"player_{player}_cards"]
        index = indices[player][card_mask(hand)]
        probabilities = rows[key]["action0"]
        if len(probabilities) != len(ranges[player]):
            raise ValueError("native export width differs from declared range")
        p = probabilities[index]
        if not math.isfinite(p) or not 0 <= p <= 1:
            raise ValueError("invalid native probability")
        info = state.information_state_string(player)
        legal = state.legal_actions()
        if len(legal) != 2:
            raise ValueError("unexpected legal actions")
        row = {"player": player, "information_state": info,
               "actions": [{"action": legal[0], "probability": p},
                           {"action": legal[1], "probability": 1 - p}]}
        if (player, info) in exported and exported[player, info] != row:
            raise ValueError("native policy varies within an information set")
        exported[player, info] = row
        stack.extend(state.child(a) for a in legal)
    return [exported[key] for key in sorted(exported)]


def run(args):
    started = time.perf_counter()
    fixture = load_weighted_plo_fixture(args.fixture)
    if fixture["hole_card_count"] != 4:
        raise ValueError("requires PLO4")
    fixture_bytes = args.fixture.read_bytes()
    if hashlib.sha256(fixture_bytes).hexdigest() != fixture["fixture_sha256"]:
        raise ValueError("fixture changed during loading")
    raw_fixture = json.loads(fixture_bytes)
    binary_hash = hashlib.sha256(args.binary.read_bytes()).hexdigest()
    build = build_identity(args.binary)
    scenario = next(s for s in raw_fixture["scenarios"] if s["street"] == "river")
    outcomes = next(s for s in fixture["scenarios"] if s["street"] == "river")["outcomes"]
    ranges = native_ranges(scenario)
    board = scenario["board_cards"]
    game = WeightedPloSubgame(board, outcomes)
    encoded = [",".join(f"{mask}:{weight:.17g}" for mask, weight in r) for r in ranges]
    setup = time.perf_counter() - started
    args.output.mkdir(parents=True, exist_ok=False)
    points = []
    for iteration in sorted(set(args.checkpoints)):
        command = [str(args.binary.resolve()), str(card_mask(board)), *encoded,
                   "2", "1", "1", "2", str(iteration), "4", "-"]
        tick = time.perf_counter()
        native = json.loads(subprocess.run(command, check=True, capture_output=True,
                                            text=True).stdout)  # nosec B603  # nosemgrep
        native_seconds = time.perf_counter() - tick
        if native["iterations"] != iteration:
            raise ValueError("native solver stopped before the requested checkpoint")
        exported = native_export(game, ranges, native)
        raw = (json.dumps(exported, sort_keys=True, indent=2) + "\n").encode()
        (args.output / f"policy-{iteration}.json").write_bytes(raw)
        tick = time.perf_counter()
        check = verify(game, exported, args.max_nodes, args.max_flow_cells)
        verify_seconds = time.perf_counter() - tick
        quality = check["sequence_form_exploitability"]
        if (abs(quality - native["unrestricted_exploitability_chips"]) > 1e-6
                or abs(check["profile_value_player_0"] - native["policy_value_chips"][0]) > 1e-6):
            raise ValueError("native and independent policy measurements disagree")
        points.append({"iteration": iteration, "pot_normalized_exploitability": quality / 2,
                       "native_process_seconds": native_seconds,
                       "independent_verification_seconds": verify_seconds,
                       "elapsed_seconds": time.perf_counter() - started,
                       "policy_sha256": hashlib.sha256(raw).hexdigest(),
                       "native_exploitability_chips": native["unrestricted_exploitability_chips"],
                       "independent_check": check})
    report = {"schema": "native-plo4-checkpoints/v1", "fixture_id": fixture["fixture_id"],
              "fixture_sha256": fixture["fixture_sha256"], "algorithm": "native default vanilla CFR",
              "initial_pot_units": 2, "bet_units": 1, "setup_seconds": setup,
              "binary_sha256": binary_hash,
              "build_identity": build,
              "platform": platform.platform(), "checkpoints": points,
              "peak_worker_rss_native": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
              "peak_child_rss_native": resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
              "peak_rss_unit": "bytes" if sys.platform == "darwin" else "KiB",
              "timing_scope": "Each native checkpoint restarts the process and includes native certification. "
                              "Elapsed includes previous checkpoints and independent verification."}
    if hashlib.sha256(args.binary.read_bytes()).hexdigest() != binary_hash or build_identity(args.binary) != build:
        raise ValueError("native build changed during execution")
    (args.output / "report.json").write_text(json.dumps(report, indent=2, sort_keys=True) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--binary", type=Path, required=True, help="pe-plo4-lock-solve")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--checkpoints", type=int, nargs="+", default=[1, 5, 10, 20])
    parser.add_argument("--max-nodes", type=int, default=200000)
    parser.add_argument("--max-flow-cells", type=int, default=10000000)
    args = parser.parse_args()
    if (any(i < 1 or i > 10000 for i in args.checkpoints)
            or len(set(args.checkpoints)) != len(args.checkpoints)
            or args.max_nodes < 1 or args.max_flow_cells < 1):
        parser.error("invalid checkpoints or limits")
    run(args)


if __name__ == "__main__":
    main()
