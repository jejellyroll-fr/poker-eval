"""Paired HS15-expert ablation on the existing bounded PLO4 fixtures."""
import argparse
import json
import platform
import resource
import statistics
import subprocess  # nosec B404
import sys
import tracemalloc

from .plo4 import NAMES, identity, load_game, run

MODES = ("rmplus", "portfolio", "portfolio_hs15")
RSS_BUDGET = 128 * 1024 * 1024


def rss_bytes(raw, system):
    """Convert getrusage's platform-specific high-water mark to bytes."""
    if system not in ("darwin", "linux"):
        raise ValueError("unsupported RSS units")
    return raw if system == "darwin" else raw * 1024


def isolated_rss(name, mode):
    if name not in NAMES or mode not in MODES:
        raise ValueError("invalid measurement case")
    # A lightweight intermediary prevents Linux fork/exec from inheriting the
    # benchmark parent's current RSS as the worker's high-water mark.
    result = subprocess.run([sys.executable, "-m", "research.portfolio_cfr.discounted_benchmark", "--launch", name, mode], check=True, capture_output=True, text=True)  # nosec B603  # nosemgrep
    return json.loads(result.stdout)["peak_rss_bytes"]


def launch(name, mode):
    if name not in NAMES or mode not in MODES:
        raise ValueError("invalid measurement case")
    return subprocess.run([sys.executable, "-m", "research.portfolio_cfr.discounted_benchmark", "--measure", name, mode], check=True, capture_output=True, text=True).stdout  # nosec B603  # nosemgrep



def gate_passes(cases):
    held_out = [case for case in cases if case["held_out"]]
    return bool(held_out) and all(
        c["rmplus_over_hs15_time"] >= 1.25 and
        c["modes"]["portfolio_hs15"]["peak_traced_bytes"] <= 262144 and
        c["modes"]["portfolio_hs15"]["isolated_peak_rss_bytes"] <= RSS_BUDGET and
        all(c["modes"][mode]["samples"] and
            all(sample["reached"] for sample in c["modes"][mode]["samples"])
            for mode in ("rmplus", "portfolio_hs15"))
        for c in held_out)


def benchmark(repeats=5):
    if type(repeats) is not int or repeats < 1:
        raise ValueError("positive repeat count required")
    cases = []
    for name in NAMES:
        game = load_game(name)
        for mode in MODES:
            run(game, mode, horizon=50)
        samples = {mode: [] for mode in MODES}
        for rep in range(repeats):
            shift = rep % len(MODES)
            for mode in MODES[shift:] + MODES[:shift]:
                result = run(game, mode)
                samples[mode].append({"seconds": result["seconds"], "reached": result["reached"],
                    "certification_seconds": result["certification_seconds"],
                    "last": result["checkpoints"][-1]})
        modes = {}
        for mode in MODES:
            tracemalloc.start()
            try:
                run(game, mode)
                peak = tracemalloc.get_traced_memory()[1]
            finally:
                tracemalloc.stop()
            modes[mode] = {"samples": samples[mode], "median_seconds":
                statistics.median(x["seconds"] for x in samples[mode]), "peak_traced_bytes": peak,
                "isolated_peak_rss_bytes": isolated_rss(name, mode)}
        cases.append({"name": name, "fixture_sha256": identity(game), "held_out": name != NAMES[0],
            "modes": modes, "rmplus_over_hs15_time":
            modes["rmplus"]["median_seconds"] / modes["portfolio_hs15"]["median_seconds"]})
    passed = gate_passes(cases)
    return {"schema": "portfolio-hs15-ablation/v2", "platform": platform.platform(),
        "python": platform.python_version(), "repeats": repeats, "horizon": 1000, "interval": 50,
        "target": "1% pot NashConv", "memory_budget_traced_bytes": 262144,
        "memory_budget_rss_bytes": RSS_BUDGET,
        "comparator": "preselected synchronous RM+", "gate_passed": passed, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--measure", nargs=2, metavar=("FIXTURE", "MODE"), help=argparse.SUPPRESS)
    parser.add_argument("--launch", nargs=2, metavar=("FIXTURE", "MODE"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.launch:
        print(launch(*args.launch), end="")
        return
    if args.measure:
        name, mode = args.measure
        if name not in NAMES or mode not in MODES:
            parser.error("invalid measurement case")
        run(load_game(name), mode)
        raw = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(json.dumps({"peak_rss_bytes": rss_bytes(raw, sys.platform)}))
        return
    print(json.dumps(benchmark(args.repeats), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
