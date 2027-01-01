"""Summarize repeated native empirical games without claiming full-deck BR."""
import argparse
import hashlib
import json
from pathlib import Path
import platform
import struct
import subprocess  # nosec B404: local CLI execution

HERE = Path(__file__).resolve().parent
FIXTURES = ("five-player-bomb-smoke-v1.json", "six-player-plo4-smoke-v1.json")


def study(binary, samples, seeds):
    rows = []
    for name in FIXTURES:
        fixture = HERE / name
        runs = []
        for seed in seeds:
            # nosemgrep
            result = subprocess.run(  # nosec B603: explicit argument list
                [str(binary), "--fixture", str(fixture), "--samples", str(samples), "--seed", str(seed)],  # nosemgrep
                check=True, capture_output=True, text=True)
            report = json.loads(result.stdout)
            if report["schema"] != "pe-multiboard-sampled-report/v1":
                raise ValueError("unexpected report schema")
            deals = json.dumps(report["deals"], sort_keys=True, separators=(",", ":")).encode()
            runs.append({"seed": seed, "distinct_deals": report["distinct_deals"],
                         "deals_sha256": hashlib.sha256(deals).hexdigest(),
                         "footprint_bytes": report["footprint_bytes"], "players": report["players"]})
        ranges = []
        for p in range(len(runs[0]["players"])):
            gaps = [run["players"][p]["br_gap"] for run in runs]
            ranges.append({"seat": p, "mean_br_gap": sum(gaps) / len(gaps),
                           "min_br_gap": min(gaps), "max_br_gap": max(gaps)})
        rows.append({"fixture": name, "fixture_sha256": hashlib.sha256(fixture.read_bytes()).hexdigest(),
                     "runs": runs, "gap_ranges": ranges})
    return {"schema": "pe-multiboard-sampled-study/v1", "samples_per_run": samples,
            "platform": {"system": platform.system(), "machine": platform.machine(),
                         "pointer_bits": struct.calcsize("P") * 8},
            "scope": "exact BR within each empirical flop game; no full-deck certificate",
            "fixtures": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--samples", type=int, default=256)
    parser.add_argument("--seeds", type=int, nargs="+", default=[123, 456, 789])
    args = parser.parse_args()
    if (not 1 <= args.samples <= 4096 or len(set(args.seeds)) != len(args.seeds)
            or min(args.seeds) < 0 or max(args.seeds) >= 2**64):
        parser.error("invalid sample count or seeds")
    print(json.dumps(study(args.binary.resolve(strict=True), args.samples, args.seeds), indent=2))


if __name__ == "__main__":
    main()
