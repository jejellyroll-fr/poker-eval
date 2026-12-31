"""Paired original-game quality benchmark for CGAR (#359)."""
import argparse
import gc
import json
import platform
import statistics
import tracemalloc
from .kuhn import run

MODES = ("fixed","random","witness","uniform")
TARGET = 0.03

def benchmark(rounds=300, repeats=5):
    cases = []
    for bet in (1., 0.5, 2.):
        samples = {m: [] for m in MODES}
        for rep in range(repeats):
            order = MODES[rep%4:] + MODES[:rep%4]
            for mode in order:
                row = run(1.,bet,rounds,mode)
                hit = next((s for s in row["snapshots"] if s["original_nashconv"] <= TARGET), None)
                samples[mode].append({"time_to_target": hit["elapsed_seconds"] if hit else None,
                                      "best_nashconv": min(s["original_nashconv"] for s in row["snapshots"]),
                                      "buckets_at_target": hit["buckets"] if hit else None,
                                      "total_seconds": row["seconds"]})
        modes = {}
        for mode in MODES:
            peaks = []
            for _ in range(repeats):
                gc.collect()
                tracemalloc.start()
                run(1.,bet,rounds,mode,target=TARGET)
                peaks.append(tracemalloc.get_traced_memory()[1])
                tracemalloc.stop()
            peak = statistics.median(peaks)
            times = [s["time_to_target"] for s in samples[mode]]
            modes[mode] = {"samples":samples[mode], "peak_traced_bytes":peak, "peak_samples": peaks,
                           "median_time_to_target": statistics.median(times) if all(
                               t is not None for t in times) else None}
        cases.append({"bet":bet,"held_out":bet != 1.,"modes":modes})
    def passes(case):
        m = case["modes"]
        w, u = m["witness"], m["uniform"]
        time_ok = (w["median_time_to_target"] is not None and
                   u["median_time_to_target"] is not None and
                   w["median_time_to_target"] <= 0.8*u["median_time_to_target"])
        memory_ok = (w["median_time_to_target"] is not None and
                     u["median_time_to_target"] is not None and
                     w["peak_traced_bytes"] <= 0.8*u["peak_traced_bytes"])
        return time_ok or memory_ok
    return {"schema":"cgar-paired/v1","platform":platform.platform(),
            "python":platform.python_version(),"rounds":rounds,"repeats":repeats,
            "target_original_nashconv":TARGET,"seed":359,
            "gate":"20% lower time to target or peak traced memory versus uniform refinement on both held-out cases",
            "gate_passed":all(passes(c) for c in cases if c["held_out"]),"cases":cases}

def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rounds",type=int,default=300)
    parser.add_argument("--repeats",type=int,default=5)
    args = parser.parse_args()
    if args.rounds < 1 or args.repeats < 1: parser.error("positive counts required")
    print(json.dumps(benchmark(args.rounds,args.repeats),indent=2,allow_nan=False))

if __name__ == "__main__": main()
