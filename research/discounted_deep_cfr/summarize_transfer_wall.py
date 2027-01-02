"""Summarize certified wall times without counting censored runs as hits."""
import argparse
import gzip
import json
import statistics
from pathlib import Path


def distribution(values):
    return {"n": len(values), "median": statistics.median(values) if values else None,
            "min": min(values) if values else None, "max": max(values) if values else None}


def rss_bytes(run):
    if run["rss_unit"] not in ("bytes", "KiB"):
        raise ValueError("unknown RSS unit")
    return run["peak_rss_native"] * (1 if run["rss_unit"] == "bytes" else 1024)


def summarize(archive, references=None):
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
        runs.sort(key=lambda r: r["config"]["seed"])
        targets = {}
        for target in runs[0]["targets"]:
            observations = [run["targets"][target] for run in runs]
            hits = [o["wall_seconds"] for o in observations if o["status"] == "reached"]
            common = []
            if references is not None:
                for run, observation in zip(runs, observations):
                    if observation["status"] != "reached":
                        continue
                    reference = references[(variant, baseline, run["config"]["seed"])]
                    point = next(p for p in reference["checkpoints"]
                                 if p["iteration"] == observation["iteration"])
                    common.append(point["splits"][split]["certified_seconds"])
            targets[target] = {"reached": len(hits), "censored": len(runs) - len(hits),
                               "median_wall_seconds_on_hits": statistics.median(hits) if hits else None,
                               "wall_seconds_on_hits": distribution(hits),
                               "per_seed_wall_seconds": {
                                   str(run["config"]["seed"]): obs["wall_seconds"]
                                   for run, obs in zip(runs, observations)},
                               "reference_certified_seconds_on_hits":
                                   distribution(common) if references is not None else None}
        memory = [rss_bytes(run) for run in runs]
        final_wall = [run["checkpoints"][-1]["wall_seconds"] for run in runs]
        rows.append({"variant": variant, "baseline": baseline, "split": split,
                     "seeds": sorted(run["config"]["seed"] for run in runs),
                     "median_final_pot_fraction": statistics.median(
                         run["checkpoints"][-1]["pot_fraction"] for run in runs),
                     "median_peak_rss_bytes": statistics.median(memory),
                     "peak_rss_bytes": distribution(memory),
                     "final_wall_seconds": distribution(final_wall),
                     "per_seed": [{"seed": r["config"]["seed"], "wall_seconds": w,
                                   "peak_rss_bytes": m}
                                  for r, w, m in zip(runs, final_wall, memory)],
                     "targets": targets})
    return {"schema": "plo4-transfer-wall-summary/v1", "fixture_sha256": archive["fixture_sha256"],
            "reference_clock": ("#284 solve + game setup + inference + verification seconds"
                                if references is not None else None),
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
    return references


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--check", action="store_true")
    parser.add_argument("--reference", type=Path, help="optional earlier exact-policy archive directory")
    args = parser.parse_args()
    with gzip.open(args.archive, "rt") as source:
        archive = json.load(source)
    references = compare_reference(archive, args.reference) if args.reference else None
    result = summarize(archive, references)
    if args.check:
        if json.loads(args.output.read_text()) != result:
            raise ValueError("summary differs from archive")
    else:
        with args.output.open("x") as output:
            json.dump(result, output, indent=2, sort_keys=True, allow_nan=False)
            output.write("\n")


if __name__ == "__main__":
    main()
