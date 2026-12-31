#!/usr/bin/env python3
"""Repeat deterministic wide-blocker measurements in fresh processes."""
import argparse
import json
import platform
import statistics
import subprocess  # nosec B404


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("binary")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--sizes", type=int, nargs="+",
                        default=[16, 512, 1024, 2000, 4096, 10000, 19000, 25000, 40000])
    args = parser.parse_args()
    if args.repeats < 1 or any(n < 1 or n > 40000 for n in args.sizes):
        parser.error("positive repeats and sizes in [1, 40000] required")
    cases = []
    for holes in (5, 6):
        for size in args.sizes:
            def measure():
                # nosemgrep: python.lang.security.audit.subprocess-shell-true
                result = subprocess.run([args.binary, "--bench", str(holes), str(size)],
                                        check=True, capture_output=True, text=True)  # nosec B603
                row = json.loads(result.stdout)
                if not row["pass"]:
                    raise ValueError("oracle mismatch")
                return row
            measure()  # warm-up
            samples = [measure() for _ in range(args.repeats)]
            metrics = {}
            for key in ("wide_clock_s", "pairwise_clock_s", "build_cpu_s", "query_cpu_s"):
                values = [row[key] for row in samples]
                metrics[key] = {"median": statistics.median(values),
                                "min": min(values), "max": max(values)}
            cases.append({"holes": holes, "size": size, "samples": samples,
                          "metrics": metrics})
    print(json.dumps({"schema": "wide-blockers-benchmark/v1", "seed": "0x9e3779b97f4a7c15",
                      "platform": platform.platform(), "repeats": args.repeats,
                      "warmups": 1, "cases": cases}, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
