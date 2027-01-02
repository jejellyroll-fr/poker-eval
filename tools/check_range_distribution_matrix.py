"""Run the historical distribution matrix and archive reproducibility evidence."""
import argparse
import hashlib
import json
from pathlib import Path
import subprocess  # nosec B404
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
from test_python_range_distribution import MAPPING, REFERENCES
import poker_range_distribution as distribution


def command(*args):
    return subprocess.check_output(args, cwd=ROOT, text=True).strip()  # nosec B603 # nosemgrep


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--build-flags", default="installed wheel")
    args = parser.parse_args()
    cases = json.loads(REFERENCES.read_text())
    report = {"revision": command("git", "rev-parse", "HEAD"),
              "fixture_sha256": hashlib.sha256(REFERENCES.read_bytes()).hexdigest(),
              "build_flags": args.build_flags, "cases": []}
    for index, case in enumerate(cases):
        variant, profile = MAPPING[case["n"], case["s"], case["l"]]
        board = [case["board"][i:i+2] for i in range(0, len(case["board"]), 2)]
        start = time.perf_counter()
        result = distribution.full_distribution(variant, board, profile=profile, batch_size=262144)
        order = list(distribution.HIGH)
        if profile:
            order[5], order[6] = order[6], order[5]
            if profile == "short_deck_trips_first_v1":
                order[3], order[4] = order[4], order[3]
        low = result["low"]["counts"] if result["low"] else dict.fromkeys(distribution.LOW, 0)
        actual = [result["high"]["counts"][k] for k in order] + [low[k] for k in reversed(distribution.LOW)]
        report["cases"].append({"case": index, "variant": variant, "profile": profile,
                                "board": board, "denominator": result["denominator"],
                                "seconds": time.perf_counter() - start,
                                "passed": actual == case["expected"], "actual": actual})
    report["passed"] = len(cases) == 32 and all(c["passed"] for c in report["cases"])
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n")
    print(f"{sum(c['passed'] for c in report['cases'])}/{len(cases)} histograms match")
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
