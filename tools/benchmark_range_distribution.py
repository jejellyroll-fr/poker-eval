"""Benchmark full PLO6 distributions in separate processes for peak RSS."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import subprocess  # nosec B404
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
BOARDS = {"flop": ["Js", "Ts", "9s"], "turn": ["Js", "Ts", "9s", "2d"],
          "river": ["Js", "Ts", "9s", "2d", "3c"]}


def worker(street):
    import poker_range_distribution as distribution
    start = time.perf_counter()
    result = distribution.full_distribution("plo6", BOARDS[street])
    elapsed = time.perf_counter() - start
    try:
        import resource
        rss = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        peak_bytes = rss if sys.platform == "darwin" else rss * 1024
    except ImportError:
        peak_bytes = None
    return {"street": street, "board": BOARDS[street], "seconds": elapsed,
            "peak_rss_bytes": peak_bytes, "eligible_count": result["eligible_count"],
            "status": result["status"], "high_counts": result["high"]["counts"]}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--worker", choices=BOARDS)
    args = parser.parse_args()
    if args.worker:
        print(json.dumps(worker(args.worker)))
        return
    results = []
    for street in BOARDS:
        command = [sys.executable, str(Path(__file__).resolve()), "--worker", street]
        results.append(json.loads(subprocess.check_output(command, text=True)))  # nosec B603 # nosemgrep
    paths = ["bindings/python/range_distribution_api.h",
             "bindings/python/poker_range_distribution.py", "bindings/python/pypokereval.c"]
    hashes = {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest() for p in paths}
    print(json.dumps({"schema": "range-distribution-benchmark/v1", "variant": "plo6",
                      "platform": platform.platform(), "machine": platform.machine(),
                      "python": platform.python_version(), "source_sha256": hashes,
                      "results": results}, indent=2))


if __name__ == "__main__":
    main()
