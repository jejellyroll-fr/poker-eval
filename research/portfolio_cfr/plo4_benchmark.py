"""Paired bounded PLO4 measurements for Portfolio CFR."""
import argparse
import gc
import json
import platform
import resource
import statistics
import subprocess  # nosec B404
import sys
import tracemalloc

from .kuhn import MODES
from .plo4 import NAMES, equal_time, identity, load_game, run


def benchmark(repeats=5):
    if repeats < 1:
        raise ValueError("positive repeat count required")
    cases = []
    for name in NAMES:
        game = load_game(name)
        for mode in MODES:
            run(game, mode, horizon=50)  # Warm each path before timing.
        samples = {mode: [] for mode in MODES}
        for rep in range(repeats):
            for mode in MODES[rep % 3:] + MODES[:rep % 3]:
                row = run(game, mode)
                samples[mode].append({"seconds": row["seconds"], "reached": row["reached"],
                    "certification_seconds": row["certification_seconds"],
                    "rounds": row["checkpoints"][-1]["round"],
                    "nashconv_chips": row["checkpoints"][-1]["nashconv_chips"]})
        modes = {}
        for mode in MODES:
            gc.collect()
            tracemalloc.start()
            run(game, mode)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
            # nosemgrep
            measured = subprocess.run([sys.executable, "-m", "research.portfolio_cfr.plo4_benchmark",
                                       "--measure", name, mode], check=True, capture_output=True, text=True)  # nosec B603
            modes[mode] = {"samples": samples[mode], "median_seconds":
                statistics.median(x["seconds"] for x in samples[mode]),
                "peak_traced_bytes": peak, "process_peak_rss_bytes": json.loads(measured.stdout)["peak_rss_bytes"],
                "equal_time": equal_time(game, mode)}
        ratio = min(modes[m]["median_seconds"] for m in ("rm", "rmplus"))/modes["portfolio"]["median_seconds"]
        cases.append({"name": name, "fixture_sha256": identity(game), "held_out": name != NAMES[0],
                      "modes": modes, "rmplus_over_portfolio_time": ratio})
    passed = all(c["rmplus_over_portfolio_time"] >= 1.25 and
                 c["modes"]["portfolio"]["peak_traced_bytes"] <= 262144 and
                 all(x["reached"] for m in ("rm", "rmplus", "portfolio") for x in c["modes"][m]["samples"])
                 for c in cases if c["held_out"])
    return {"schema": "portfolio-plo4-paired/v1", "platform": platform.platform(),
            "python": platform.python_version(), "repeats": repeats, "hands_per_seat": 4,
            "horizon": 1000, "interval": 50, "target": "1% of pot, NashConv chips",
            "memory_budget_traced_bytes": 262144,
            "equal_time_seconds": .05, "comparator": "faster of synchronous RM and RM+",
            "gate_passed": passed, "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--measure", nargs=2, metavar=("FIXTURE", "MODE"), help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.measure:
        name, mode = args.measure
        run(load_game(name), mode)
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        print(json.dumps({"peak_rss_bytes": rss if sys.platform == "darwin" else rss*1024}))
        return
    print(json.dumps(benchmark(args.repeats), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
