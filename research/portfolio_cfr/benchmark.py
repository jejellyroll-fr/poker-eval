"""Paired, reproducible small-game measurements for #357."""
import argparse
import gc
import json
import platform
import resource
import statistics
import time
import tracemalloc

try:
    from .kuhn import MODES, equal_time, run
except ImportError:
    from kuhn import MODES, equal_time, run

def benchmark(repeats=7):
    horizon, interval, target, budget = 3000, 100, 0.02, 0.05
    cases = []
    for bet in (1., 0.5, 2.):
        # Warm up each path. Rotate order to reduce systematic ordering effects.
        for mode in MODES:
            run(mode, 100, 1., bet, target, interval)
        samples = {mode: [] for mode in MODES}
        for rep in range(repeats):
            order = MODES[rep % 3:] + MODES[:rep % 3]
            for mode in order:
                row = run(mode, horizon, 1., bet, target, interval)
                last = row["checkpoints"][-1]
                samples[mode].append({"seconds": row["seconds"],
                                      "certification_seconds": row["certification_seconds"],
                                      "rounds": last["round"], "nashconv": last["nashconv"],
                                      "reached": row["reached"]})
        modes = {}
        for mode in MODES:
            gc.collect()
            tracemalloc.start()
            run(mode, horizon, 1., bet, target, interval)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            modes[mode] = {"samples": samples[mode],
                           "median_seconds": statistics.median(x["seconds"] for x in samples[mode]),
                           "peak_traced_bytes": peak,
                           "process_peak_rss_bytes": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * (1 if platform.system() == "Darwin" else 1024),
                           "equal_solve_time": equal_time(mode, horizon, 1., bet, budget)}
        ratio = modes["rmplus"]["median_seconds"] / modes["portfolio"]["median_seconds"]
        cases.append({"bet": bet, "held_out": bet != 1., "modes": modes,
                      "rmplus_over_portfolio_time": ratio})
    passed = all(c["rmplus_over_portfolio_time"] >= 1.25 and
                 all(x["reached"] for mode in ("rmplus", "portfolio") for x in c["modes"][mode]["samples"]) and
                 c["modes"]["portfolio"]["peak_traced_bytes"] <= 262144 and
                 c["modes"]["portfolio"]["process_peak_rss_bytes"] <= 134217728
                 for c in cases if c["held_out"])
    return {"schema": "portfolio-kuhn-paired/v1", "platform": platform.platform(),
            "python": platform.python_version(), "repeats": repeats, "horizon": horizon,
            "interval": interval, "target": target, "equal_solve_budget_seconds": budget,
            "memory_budget_traced_bytes": 262144, "process_rss_budget_bytes": 134217728,
            "gate": "20% less median time than preselected RM+ on both held-out cases",
            "small_game_gate_passed": passed, "cases": cases}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--repeats", type=int, default=7)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("positive repeat count required")
    print(json.dumps(benchmark(args.repeats), indent=2, allow_nan=False))

if __name__ == "__main__":
    main()
