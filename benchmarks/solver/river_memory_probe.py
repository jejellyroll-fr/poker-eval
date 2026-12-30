"""Measure bounded river storage allocations and isolated process peak RSS."""

import argparse
import json
from pathlib import Path
import platform
import subprocess  # nosec B404


def probe(executable):
    rows = []
    for precision in ("f64", "f32", "fixed16", "adaptive"):
        for width in (32, 512, 2000, 8192):
            output = subprocess.check_output(  # nosec B603  # nosemgrep
                [str(executable), "--memory-probe", precision, str(width)], text=True)
            row = json.loads(output)
            if row["process_peak_rss_bytes"] <= 0:
                raise ValueError(f"unavailable peak RSS for {precision} at {width} combos")
            row["storage_and_staging_headroom_bytes"] = (
                row["estimated_storage_bytes"] + row["estimated_staging_bytes"]
                - row["measured_storage_bytes"])
            if row["storage_and_staging_headroom_bytes"] < 0:
                raise ValueError(f"storage estimate exceeded for {precision} at {width} combos")
            rows.append(row)
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", type=Path, required=True, help="built test_river_preflight executable")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    report = {"schema": "river-memory-probe/v1", "platform": platform.platform(),
              "scope": "four-infoset storage fixture, two materialized value arrays; one process per case; Linux VmHWM, macOS getrusage",
              "rows": probe(args.probe.resolve(strict=True))}
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
