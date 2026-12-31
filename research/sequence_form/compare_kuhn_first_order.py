#!/usr/bin/env python3
"""Compare bounded Kuhn references against the same NashConv target."""

import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

import pyspiel
from open_spiel.python.algorithms import exploitability

from solve import _ProfilePolicy


def native_profile(game, rows):
    strategies = [{}, {}]
    histories = ("", "p", "b", "pb")
    for row in rows:
        card, tag = divmod(row["key"], 16)
        if card not in range(3) or tag not in range(4):
            raise ValueError("unexpected Kuhn information set")
        player = 0 if tag in (0, 3) else 1
        actions = row["actions"]
        if len(actions) != 2 or abs(sum(actions) - 1) > 1e-8 or min(actions) < 0:
            raise ValueError("invalid native policy")
        strategies[player][str(card) + histories[tag]] = dict(enumerate(actions))
    if sum(map(len, strategies)) != 12:
        raise ValueError("incomplete native Kuhn policy")
    return _ProfilePolicy(game, strategies)


def timed(command):
    started = time.perf_counter()
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return result.stdout, time.perf_counter() - started


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lcfr-binary", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parent
    game = pyspiel.load_game("kuhn_poker")
    raw, elapsed = timed([str(args.lcfr_binary.resolve()), "1000"])
    native = json.loads(raw)
    (args.output_dir / "lcfr.json").write_text(json.dumps(native, indent=2) + "\n")
    profile = native_profile(game, native["policy"])
    independent_gap = 2 * float(exploitability.exploitability(game, profile))
    if abs(independent_gap - native["nashconv"]) > 1e-8:
        raise ValueError("native and OpenSpiel NashConv disagree")
    results = [{"algorithm": "native_lcfr", "iterations": 1000,
                "nashconv": independent_gap, "process_wall_seconds": elapsed}]
    for name, iterations in (("mirror_prox", 300), ("egt", 50)):
        output = args.output_dir / (name + ".json")
        _, elapsed = timed([sys.executable, str(root / (name + ".py")), "--game",
                            "kuhn_poker", "--iterations", str(iterations),
                            "--output", str(output.resolve())])
        report = json.loads(output.read_text())
        results.append({"algorithm": name, "iterations": iterations,
                        "nashconv": report["sequence_form_saddle_gap"],
                        "process_wall_seconds": elapsed,
                        "solve_seconds": report["timing_seconds"]["additional_solve"],
                        "br_seconds": report["timing_seconds"]["br"]})
    target = 0.02
    for result in results:
        result["target_met"] = result["nashconv"] <= target
    summary = {"schema": "pe-kuhn-first-order-comparison/v1", "target_nashconv": target,
               "results": results, "timing_note": "Process wall includes startup and reporting. "
               "Single trials at fixed iteration counts, not time-to-target distributions."}
    (args.output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0 if all(r["target_met"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
