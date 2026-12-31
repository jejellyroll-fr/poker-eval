"""Paired original-game quality measurements for bounded PLO4 CGAR."""
import argparse
import gc
import json
import platform
import statistics
import time
import tracemalloc

from .plo4 import NAMES, load_game, run

MODES = ("fixed", "random", "witness", "uniform")


def benchmark(repeats=5):
    if repeats < 1:
        raise ValueError("positive repeat count required")
    cases = []
    for name in NAMES:
        tick = time.perf_counter()
        game = load_game(name)
        preprocessing = time.perf_counter() - tick
        target = float(2*game["half"])*.01
        samples = {mode: [] for mode in MODES}
        for rep in range(repeats):
            order = MODES[rep % len(MODES):] + MODES[:rep % len(MODES)]
            for mode in order:
                row = run(game, mode)
                hit = next((s for s in row["snapshots"] if s["original_nashconv_chips"] <= target), None)
                samples[mode].append({"seconds": row["seconds"],
                    "time_to_target": preprocessing + hit["seconds"] if hit else None,
                    "best_gap_chips": row["snapshots"][row["best_stage"]]["original_nashconv_chips"],
                    "bucket_count": row["snapshots"][row["best_stage"]]["bucket_count"]})
        modes = {}
        for mode in MODES:
            peaks = []
            for _ in range(repeats):
                gc.collect()
                tracemalloc.start()
                run(game, mode, target=target)
                peaks.append(tracemalloc.get_traced_memory()[1])
                tracemalloc.stop()
            peak = statistics.median(peaks)
            times = [r["time_to_target"] for r in samples[mode]]
            modes[mode] = {"samples": samples[mode], "peak_traced_bytes": peak, "peak_samples": peaks,
                           "median_time_to_target": statistics.median(times) if all(t is not None for t in times) else None}
        cases.append({"name": name, "held_out": name != NAMES[0], "target_chips": target,
                      "shared_fixture_preprocessing_seconds": preprocessing, "modes": modes})
    def passes(c):
        fixed, witness = (c["modes"][m] for m in ("uniform", "witness"))
        ft, wt = fixed["median_time_to_target"], witness["median_time_to_target"]
        return ft is not None and wt is not None and (
            wt <= .8*ft or witness["peak_traced_bytes"] <= .8*fixed["peak_traced_bytes"])
    return {"schema": "cgar-plo4-paired/v1", "platform": platform.platform(),
            "python": platform.python_version(), "repeats": repeats, "hands_per_seat": 6,
            "rounds_per_candidate": 200, "gate": "20% less time or traced memory at matched original target on both held-out boards",
            "gate_passed": all(passes(c) for c in cases if c["held_out"]), "cases": cases}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repeats", type=int, default=5)
    print(json.dumps(benchmark(parser.parse_args().repeats), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
