#!/usr/bin/env python3
"""Compare bounded Kuhn references against the same NashConv target."""

import argparse
import json
import math
import subprocess  # nosec B404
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
    # Commands are argument lists, never shell commands. The native executable
    # is explicitly selected by the operator via --lcfr-binary.
    # nosemgrep
    result = subprocess.run(command, check=True, capture_output=True, text=True)  # nosec B603
    return result.stdout, time.perf_counter() - started


def child_peak_rss():
    try:
        import resource
    except ImportError:
        return None
    rss = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss
    return int(rss if sys.platform == "darwin" else rss * 1024)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lcfr-binary", type=Path, required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    root = Path(__file__).resolve().parent
    game = pyspiel.load_game("kuhn_poker")
    binary = args.lcfr_binary.resolve(strict=True)
    if not binary.is_file():
        parser.error("--lcfr-binary must be an executable file")
    raw, elapsed = timed([str(binary), "1000"])
    native_rss = child_peak_rss()
    native = json.loads(raw)
    (args.output_dir / "lcfr.json").write_text(json.dumps(native, indent=2) + "\n")
    profile = native_profile(game, native["policy"])
    br_started = time.perf_counter()
    independent_gap = 2 * float(exploitability.exploitability(game, profile))
    br_seconds = time.perf_counter() - br_started
    if abs(independent_gap - native["nashconv"]) > 1e-8:
        raise ValueError("native and OpenSpiel NashConv disagree")
    results = [{"algorithm": "native_lcfr", "iterations": 1000,
                "nashconv": independent_gap, "process_wall_seconds": elapsed,
                "peak_process_rss_bytes": native_rss,
                "algorithm_matrix_vector_products": None, "br_seconds": br_seconds}]
    for name, iterations in (("mirror_prox", 300), ("egt", 50)):
        output = args.output_dir / (name + ".json")
        _, elapsed = timed([sys.executable, str(root / (name + ".py")), "--game",
                            "kuhn_poker", "--iterations", str(iterations),
                            "--output", str(output.resolve())])
        report = json.loads(output.read_text())
        br_nashconv = 2 * float(report["br_exploitability"])
        lp_gap = float(report["sequence_form_saddle_gap"])
        if not math.isclose(br_nashconv, lp_gap, rel_tol=0.0, abs_tol=1e-8):
            raise ValueError(f"{name} LP gap and BR NashConv disagree")
        results.append({"algorithm": name, "iterations": iterations,
                        "nashconv": br_nashconv, "lp_saddle_gap": lp_gap,
                        "process_wall_seconds": elapsed,
                        "solve_seconds": report["timing_seconds"]["additional_solve"],
                        "br_seconds": report["timing_seconds"]["br"],
                        "peak_process_rss_bytes": report["environment"]["peak_process_rss_bytes"],
                        "algorithm_matrix_vector_products": report["algorithm_matrix_vector_products"]})
    target = 0.02
    for result in results:
        result["target_met"] = result["nashconv"] <= target
    summary = {"schema": "pe-kuhn-first-order-comparison/v1", "target_nashconv": target,
               "results": results, "timing_note": "BR time includes evaluation and LP gap for "
               "the Python methods; native matrix-vector work is not measured. "
               "Process wall includes startup and reporting. "
               "Single trials at fixed iteration counts, not time-to-target distributions."}
    (args.output_dir / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    print(json.dumps(summary, indent=2))
    return 0 if all(r["target_met"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
