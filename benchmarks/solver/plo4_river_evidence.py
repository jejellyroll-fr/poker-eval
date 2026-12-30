"""Package a fixed-horizon PLO4 river campaign with verified explicit ranges."""
import argparse
import gzip
import hashlib
import json
from pathlib import Path
import statistics

from plo4_range_evidence import evidence

TARGETS = (0.1, 0.01, 0.005)
CHECKPOINTS = (100, 250, 500, 1000)


def pack(campaign, destination):
    destination.mkdir(parents=True, exist_ok=True)
    spots = {spot["id"]: spot for spot in campaign["spots"]}
    ranges = {}
    rows = []
    for run in campaign["runs"]:
        spot = spots[run["spot"]]
        seed = run["seed"]
        count = run["game_identity"]["combos"]
        board = spot["board"]
        key = (board, count, seed)
        if key not in ranges:
            result = evidence(board, count, seed)
            if run["range_hashes"] != [result["range_hash"]] * 2:
                raise ValueError(f"range hash mismatch for {key}")
            name = f"range-{board}-{count}-{seed}.json.gz"
            with (destination / name).open("wb") as raw:
                with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as out:
                    out.write(json.dumps(result, separators=(",", ":")).encode() + b"\n")
            ranges[key] = {
                "file": name, "hash": result["range_hash"],
                "ordered_compatible_weight": result["ordered_compatible_weight"],
                "combos_per_seat": count, "weight_per_combo": 1,
            }
        if run["range_hashes"] != [ranges[key]["hash"]] * 2:
            raise ValueError(f"range hash mismatch for {key}")
        if run["br_mode"] != "exact" or run["guarantee"] != "nash":
            raise ValueError("exact BR required")
        checkpoints = run["checkpoints"]
        if not checkpoints or checkpoints[-1]["iteration"] != 1000:
            raise ValueError("fixed horizon of 1000 required")
        by_iteration = {p["iteration"]: p for p in checkpoints}
        if not all(i in by_iteration for i in CHECKPOINTS):
            raise ValueError("required checkpoints missing")
        targets = {}
        for target in TARGETS:
            last_above = None
            first_below = None
            for point in checkpoints:
                if point["exploitability_pct_of_pot"] <= target:
                    first_below = point
                    break
                last_above = point
            targets[str(target)] = {
                "last_above": last_above, "first_at_or_below": first_below,
                "censored": first_below is None,
                "censor_at_seconds": checkpoints[-1]["elapsed_seconds"]
                if first_below is None else None,
            }
        rows.append({
            "spot": run["spot"], "seed": seed, "method": run["method"],
            "range_file": ranges[key]["file"],
            "peak_rss_bytes": run["peak_rss_bytes"],
            "storage_bytes": run["storage_bytes"], "timing": run["timing"],
            "checkpoints": {str(i): by_iteration[i] for i in CHECKPOINTS},
            "targets_pct": targets,
        })
    summary = {}
    for spot in spots:
        for method in sorted({r["method"] for r in rows}):
            group = [r for r in rows if r["spot"] == spot and r["method"] == method]
            if not group:
                continue
            target_summary = {}
            for target in TARGETS:
                hits = [r["targets_pct"][str(target)]["first_at_or_below"] for r in group]
                seconds = [p["elapsed_seconds"] for p in hits if p is not None]
                target_summary[str(target)] = {
                    "reached": len(seconds), "total": len(group),
                    "seconds_min_median_max": [min(seconds), statistics.median(seconds),
                                               max(seconds)] if seconds else None,
                }
            summary[f"{spot}/{method}"] = target_summary
    raw_campaign = (json.dumps(campaign, separators=(",", ":"), sort_keys=True) + "\n").encode()
    with (destination / "campaign.json.gz").open("wb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as out:
            out.write(raw_campaign)
    output = {
        "campaign_file": "campaign.json.gz",
        "campaign_uncompressed_sha256": hashlib.sha256(raw_campaign).hexdigest(),
        "schema": "issue284-plo4-river-19k-evidence/v1",
        "scope": "exact BR on the declared sampled ranges and restricted HU river tree",
        "quality": "half NashConv in chips / initial pot * 100",
        "environment": campaign["environment"],
        "ranges": list(ranges.values()), "summary": summary, "runs": rows,
    }
    (destination / "evidence.json").write_text(json.dumps(output, indent=2) + "\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("destination", type=Path)
    args = parser.parse_args()
    pack(json.loads(args.campaign.read_text()), args.destination)


if __name__ == "__main__":
    main()
