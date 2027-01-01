"""Measure bounded river storage allocations and isolated process peak RSS."""

import argparse
import json
from pathlib import Path
import platform
import subprocess  # nosec B404
import sys


def verify_linux_rss_isolation(executable):
    """Check that a large launcher does not inflate the child's VmHWM."""
    if not sys.platform.startswith("linux"):
        raise ValueError("RSS isolation check requires Linux /proc")

    def peak():
        output = subprocess.check_output(  # nosec B603  # nosemgrep
            [str(executable), "--memory-probe", "f64", "32"], text=True)
        return json.loads(output)["process_peak_rss_bytes"]

    baseline = peak()
    ballast = bytearray(96 * 1024 * 1024)
    for offset in range(0, len(ballast), 4096):
        ballast[offset] = 1
    loaded = peak()
    if loaded > baseline + 32 * 1024 * 1024:
        raise ValueError(f"child RSS inflated by launcher: {baseline} -> {loaded}")
    return {"baseline_bytes": baseline, "loaded_launcher_bytes": loaded}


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
    parser.add_argument("--verify-linux-rss-isolation", action="store_true",
                        help="check RSS with a 96 MiB launcher allocation")
    args = parser.parse_args()
    executable = args.probe.resolve(strict=True)
    report = {"schema": "river-memory-probe/v1", "platform": platform.platform(),
              "scope": "four-infoset storage fixture, two materialized value arrays; one process per case; Linux VmHWM, macOS getrusage",
              "rows": probe(executable)}
    if args.verify_linux_rss_isolation:
        report["rss_isolation_check"] = verify_linux_rss_isolation(executable)
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
