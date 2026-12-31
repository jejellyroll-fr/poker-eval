"""Paired HS15-expert ablation on the existing bounded PLO4 fixtures."""
import argparse
import json
import platform
import statistics
import tracemalloc

from .plo4 import NAMES, identity, load_game, run

MODES = ("rmplus", "portfolio", "portfolio_hs15")


def benchmark(repeats=5):
    if repeats < 1:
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
                statistics.median(x["seconds"] for x in samples[mode]), "peak_traced_bytes": peak}
        cases.append({"name": name, "fixture_sha256": identity(game), "held_out": name != NAMES[0],
            "modes": modes, "rmplus_over_hs15_time":
            modes["rmplus"]["median_seconds"] / modes["portfolio_hs15"]["median_seconds"]})
    passed = all(c["rmplus_over_hs15_time"] >= 1.25 and
        c["modes"]["portfolio_hs15"]["peak_traced_bytes"] <= 262144 and
        all(s["reached"] for s in c["modes"]["portfolio_hs15"]["samples"])
        for c in cases if c["held_out"])
    return {"schema": "portfolio-hs15-ablation/v1", "platform": platform.platform(),
        "python": platform.python_version(), "repeats": repeats, "horizon": 1000, "interval": 50,
        "target": "1% pot NashConv", "memory_budget_traced_bytes": 262144,
        "comparator": "preselected synchronous RM+", "gate_passed": passed, "cases": cases}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    print(json.dumps(benchmark(parser.parse_args().repeats), indent=2, allow_nan=False))
