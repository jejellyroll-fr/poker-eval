"""Summarize certified wall times without counting censored runs as hits."""
import argparse
import gzip
import json
import statistics
from pathlib import Path


def summarize(archive):
    if archive["schema"] != "plo4-transfer-wall-campaign/v1":
        raise ValueError("unexpected campaign schema")
    groups = {}
    seen = set()
    for run in archive["runs"]:
        cfg = run["config"]
        identity = (cfg["variant"], cfg["baseline"], run["split"], cfg["seed"])
        if identity in seen or run["fixture_sha256"] != archive["fixture_sha256"]:
            raise ValueError("duplicate or mismatched run")
        seen.add(identity)
        groups.setdefault(identity[:3], []).append(run)
    rows = []
    for (variant, baseline, split), runs in sorted(groups.items()):
        targets = {}
        for target in runs[0]["targets"]:
            observations = [run["targets"][target] for run in runs]
            hits = [o["wall_seconds"] for o in observations if o["status"] == "reached"]
            targets[target] = {"reached": len(hits), "censored": len(runs) - len(hits),
                               "median_wall_seconds_on_hits": statistics.median(hits) if hits else None}
        memory = [run["peak_rss_native"] * (1 if run["rss_unit"] == "bytes" else 1024)
                  for run in runs]
        rows.append({"variant": variant, "baseline": baseline, "split": split,
                     "seeds": sorted(run["config"]["seed"] for run in runs),
                     "median_final_pot_fraction": statistics.median(
                         run["checkpoints"][-1]["pot_fraction"] for run in runs),
                     "median_peak_rss_bytes": statistics.median(memory), "targets": targets})
    return {"schema": "plo4-transfer-wall-summary/v1", "fixture_sha256": archive["fixture_sha256"],
            "groups": rows}


def compare_reference(archive, directory):
    """Check that the measured policies match the earlier same-config campaign."""
    references = {}
    for path in directory.glob("*.json.gz"):
        with gzip.open(path, "rt") as source:
            report = json.load(source)
        cfg = report["config"]
        key = cfg["variant"], cfg["baseline"], cfg["seed"]
        if key in references or report["fixture_sha256"] != archive["fixture_sha256"]:
            raise ValueError("duplicate or mismatched reference")
        references[key] = report
    for run in archive["runs"]:
        cfg = run["config"]
        reference = references[(cfg["variant"], cfg["baseline"], cfg["seed"])]
        if cfg != reference["config"]:
            raise ValueError("reference configuration differs")
        if len(run["checkpoints"]) != len(reference["checkpoints"]):
            raise ValueError("reference checkpoint count differs")
        for point, old in zip(run["checkpoints"], reference["checkpoints"]):
            if (point["iteration"] != old["iteration"] or
                    point["policy_sha256"] != old["splits"][run["split"]]["policy_sha256"]):
                raise ValueError("reference policy differs")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--reference", type=Path, help="optional earlier exact-policy archive directory")
    args = parser.parse_args()
    with gzip.open(args.archive, "rt") as source:
        archive = json.load(source)
    if args.reference:
        compare_reference(archive, args.reference)
    result = summarize(archive)
    if args.check:
        if json.loads(args.output.read_text()) != result:
            raise ValueError("summary differs from archive")
    else:
        with args.output.open("x") as output:
            json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
            output.write("\n")


if __name__ == "__main__":
    main()
