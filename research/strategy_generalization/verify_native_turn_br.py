"""Independent bounded fixed-bet turn policy evaluation and best responses.

The oracle enumerates legal private pairs and rivers with the Python Omaha
ranker. Decisions are optimized per private hand and public action history.
"""
from __future__ import annotations

import argparse
import json
import math
from functools import lru_cache
from pathlib import Path

from native_turn_policy_adapter import adapt_native_turn_policy
from solver_profile_rows import omaha_best_value
from turn_river_chance import DECK


@lru_cache(maxsize=65536)
def _rank(board: tuple, hand: tuple, river: str) -> tuple:
    return omaha_best_value(hand, list(board) + [river])


@lru_cache(maxsize=16384)
def _equity(board: tuple, hand0: tuple, hand1: tuple) -> float | None:
    dead = set(board + hand0 + hand1)
    if len(dead) != 12:
        return None
    scores = []
    for river in DECK:
        if river not in dead:
            a, b = _rank(board, hand0, river), _rank(board, hand1, river)
            scores.append(1.0 if a > b else 0.5 if a == b else 0.0)
    if len(scores) != 40:
        raise ValueError("expected forty legal rivers")
    return math.fsum(scores) / 40


def evaluate(native: dict) -> dict:
    document = adapt_native_turn_policy(native)
    context = document["context"]
    board = tuple(context["board"])
    first = context["first_to_act"]
    pot, bet = float(context["pot"]), float(context["bet_size"])
    invested = context["invested"]
    if any(bet > stack for stack in context["stacks"]):
        raise ValueError("fixed bet exceeds a declared stack")
    ranges = [[(tuple(row["cards"][i:i + 2] for i in range(0, 8, 2)),
                float(row["weight"])) for row in seat["combos"]]
              for seat in context["ranges"]]
    nodes = {node["node_id"]: node for node in document["nodes"]}
    policy = {
        name: {frozenset(row["cards"][i:i + 2] for i in range(0, 8, 2)):
               row["action_probabilities"] for row in node["combo_policy_rows"]}
        for name, node in nodes.items()
    }
    # Children are either another public decision or a terminal descriptor.
    children = {
        "turn/root": ("turn/check", "turn/bet"),
        "turn/check": ("showdown", "turn/check/bet"),
        "turn/bet": ("fold", "called"),
        "turn/check/bet": ("fold", "called"),
    }
    actors = {"turn/root": first, "turn/check": 1 - first,
              "turn/bet": 1 - first, "turn/check/bet": first}
    if set(nodes) != set(children) or any(nodes[n]["actor"] != a for n, a in actors.items()):
        raise ValueError("unexpected fixed-bet tree")

    pairs = {}
    for i, (h0, w0) in enumerate(ranges[0]):
        for j, (h1, w1) in enumerate(ranges[1]):
            e = _equity(board, h0, h1)
            if e is not None and w0 * w1 > 0:
                pairs[i, j] = (w0 * w1, e)
    mass = math.fsum(w for w, _ in pairs.values())
    if not mass > 0:
        raise ValueError("no compatible positive joint mass")

    def value(hero: int, best_response: bool) -> float:
        results = []
        for own_index, (hand, _) in enumerate(ranges[hero]):
            # Entries carry joint prior mass and seat-zero showdown equity.
            entries = []
            for other in range(len(ranges[1 - hero])):
                key = (own_index, other) if hero == 0 else (other, own_index)
                if key in pairs:
                    weight, equity0 = pairs[key]
                    entries.append((other, weight, equity0 if hero == 0 else 1 - equity0))

            # Fold ownership is determined by the public facing-bet node.
            # Pass it through the terminal traversal without exposing private cards.
            def visit(node: str, reach: list, facing_actor: int = -1) -> float:
                total = math.fsum(w for _, w, _ in reach)
                if node == "fold":
                    return (-invested[hero] if facing_actor == hero else pot - invested[hero]) * total
                if node in ("showdown", "called"):
                    extra = bet if node == "called" else 0.0
                    return math.fsum(w * ((pot + 2 * extra) * e - invested[hero] - extra)
                                     for _, w, e in reach)
                actor = actors[node]
                if actor == hero:
                    vals = [visit(child, reach, actor) for child in children[node]]
                    if best_response:
                        return max(vals)
                    return math.fsum(p * v for p, v in zip(policy[node][frozenset(hand)], vals))
                return math.fsum(
                    visit(child, [(j, w * policy[node][frozenset(ranges[1 - hero][j][0])][a], e)
                                  for j, w, e in reach], actor)
                    for a, child in enumerate(children[node])
                )

            results.append(visit("turn/root", entries))
        return math.fsum(results) / mass

    policy_values = [value(p, False) for p in range(2)]
    br_values = [value(p, True) for p in range(2)]
    gaps = [b - v for b, v in zip(br_values, policy_values)]
    return {"schema": "pe-plo4-independent-turn-br/v1",
            "source_export_hash": document["source_native_export_hash"],
            "scope": "bounded_fixed_bet_turn_no_river_betting",
            "compatible_pairs": len(pairs), "joint_mass": mass,
            "policy_values": policy_values, "br_values": br_values, "br_gap": gaps,
            "nash_conv": math.fsum(gaps), "exploitability": math.fsum(gaps) / 2}


def compare_report(native: dict, report: dict, result: dict, tolerance: float = 1e-6) -> list:
    """Check game/run identity before comparing the two independent BR gaps."""
    if not math.isfinite(tolerance) or tolerance < 0:
        raise ValueError("tolerance must be finite and nonnegative")
    expected = {
        "board": native["board"], "pot": native["pot"],
        "bet_size": native["bet_size"], "big_blind": native["big_blind"],
        "first_to_act": native["first_to_act"], "algorithm": native["algorithm"],
        "seed": native["solver_seed"],
        "range_hashes": [r["hash"] for r in native["ranges"]],
    }
    if any(report.get(key) != value for key, value in expected.items()):
        raise ValueError("native report and policy game/run identities differ")
    metrics = report["metrics"]
    if (metrics.get("br_mode") != "exact"
            or metrics.get("measurement_iteration") != native["solver_progress"]["iterations"]
            or report["progress"]["iteration"] != native["solver_progress"]["iterations"]
            or any(stack != report["stack"] for stack in native["stacks"])):
        raise ValueError("native report is not an exact measurement of the exported iteration")
    gaps = metrics["br_gap"]
    if (not isinstance(gaps, list) or len(gaps) != 2
            or any(type(g) not in (int, float) or not math.isfinite(g) for g in gaps)):
        raise ValueError("invalid native BR gaps")
    errors = [abs(a - b) for a, b in zip(result["br_gap"], gaps)]
    if max(errors) > tolerance:
        raise ValueError(f"native BR gaps differ: {errors}")
    return errors


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("policy", type=Path)
    parser.add_argument("--native-report", type=Path)
    parser.add_argument("--tolerance", type=float, default=1e-6)
    args = parser.parse_args()
    native = json.loads(args.policy.read_text())
    result = evaluate(native)
    if args.native_report:
        report = json.loads(args.native_report.read_text())
        result["native_br_gap_absolute_errors"] = compare_report(native, report, result, args.tolerance)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
