"""Paired centered-advantage witness ablation on bounded PLO4."""
import gc
import json
import platform
import statistics
import time
import tracemalloc

from .plo4 import NAMES, load_game, run

MODES = ("fixed", "witness", "advantage", "uniform")


def benchmark(repeats=3):
    if type(repeats) is not int or repeats < 1:
        raise ValueError("positive repeat count required")
    cases = []
    for name in NAMES:
        game = load_game(name)
        target = float(2 * game["half"]) * .01
        samples = {mode: [] for mode in MODES}
        for rep in range(repeats):
            order = MODES[rep % len(MODES):] + MODES[:rep % len(MODES)]
            for mode in order:
                result = run(game, mode, target=target)
                hit = next((s for s in result["snapshots"] if s["original_nashconv_chips"] <= target), None)
                best = result["snapshots"][result["best_stage"]]
                samples[mode].append({"seconds": result["seconds"],
                    "time_to_target": hit["seconds"] if hit else None,
                    "best_gap_chips": best["original_nashconv_chips"],
                    "buckets": best["bucket_count"], "fixture_sha256": result["fixture_sha256"]})
        modes = {}
        for mode in MODES:
            peaks = []
            for _ in range(repeats):
                gc.collect()
                tracemalloc.start()
                try:
                    run(game, mode, target=target)
                    peaks.append(tracemalloc.get_traced_memory()[1])
                finally:
                    tracemalloc.stop()
            times = [s["time_to_target"] for s in samples[mode]]
            modes[mode] = {"samples": samples[mode], "peak_traced_bytes": peaks,
                           "median_time_to_target": statistics.median(times) if all(t is not None for t in times) else None}
        cases.append({"board": name, "held_out": name != NAMES[0], "target_chips": target, "modes": modes})
    def passes(case):
        base, candidate = (case["modes"][m] for m in ("uniform", "advantage"))
        a, b = base["median_time_to_target"], candidate["median_time_to_target"]
        return a is not None and b is not None and (
            b <= .8*a or statistics.median(candidate["peak_traced_bytes"]) <= .8*statistics.median(base["peak_traced_bytes"]))
    return {"schema": "cgar-centered-advantage-ablation/v1", "platform": platform.platform(),
            "python": platform.python_version(), "repeats": repeats, "hands_per_seat": 6,
            "rounds_per_candidate": 200, "gate_passed": all(passes(c) for c in cases if c["held_out"]),
            "scope": "time excludes shared fixture loading; traced Python allocations measured separately",
            "cases": cases}


if __name__ == "__main__":
    print(json.dumps(benchmark(), indent=2, allow_nan=False))
