"""Summarize matched precision cells from the #627 PLO4 matrix."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
import math
from pathlib import Path
import statistics


def summarize(report):
    if report.get("schema") != "pe-plo4-cross-backend-matrix/v1":
        raise ValueError("unexpected matrix schema")
    cells = {c["cell_id"]: c for c in report["cells"]}
    if len(cells) != len(report["cells"]):
        raise ValueError("duplicate cell id")
    groups = defaultdict(list)
    exclusions = Counter()
    range_pairs = defaultdict(set)
    sampled_pairs = 0
    valid_pairs = 0
    for cell in cells.values():
        range_pairs[cell["spot"]].add(tuple(cell["game"]["range_hashes"]))
        precision = cell["precision"]
        if precision == "f64":
            continue
        ref = cells.get(cell["reference_cell_id"])
        if ref and (ref["precision"] != "f64" or any(
                cell.get(key) != ref.get(key) for key in
                ("group_id", "spot", "method", "target_mbb", "seed", "width",
                 "backend", "simd_kernel", "threads", "traversal", "game"))):
            raise ValueError("reference does not match candidate")
        if (not cell["valid"] or not ref or not ref["valid"]
                or not cell["target_reached"] or not ref["target_reached"]):
            exclusions[precision] += 1
            continue
        if cell["axes_differing_from_reference"] != ["precision"]:
            raise ValueError("comparison changes more than precision")
        a, b = ref["metrics"], cell["metrics"]
        def median(metrics, name):
            value = metrics[name]["median"]
            if not math.isfinite(value) or value <= 0:
                raise ValueError("invalid positive metric: " + name)
            return value
        for metrics in (a, b):
            rss = metrics["peak_rss_bytes"]["max"]
            if not math.isfinite(rss) or rss <= 0:
                raise ValueError("invalid peak RSS")
        pair = {
            "seed": cell["seed"],
            "range_hashes": tuple(cell["game"]["range_hashes"]),
            "end_to_end_speedup": (median(a, "certified_end_to_end_seconds") /
                                   median(b, "certified_end_to_end_seconds")),
            "managed_storage_reduction": 1 - median(b, "storage_bytes") / median(a, "storage_bytes"),
            "peak_rss_reduction": 1 - b["peak_rss_bytes"]["max"] / a["peak_rss_bytes"]["max"],
        }
        def sampled_stat(metrics):
            stat = metrics.get("sampled_peak_storage_bytes")
            # Older matrix writers can emit stats([]) for an unavailable metric.
            if stat is None or (stat.get("count") == 0 and stat.get("median") is None):
                return None
            return stat
        sampled_a = sampled_stat(a)
        sampled_b = sampled_stat(b)
        if sampled_a is not None or sampled_b is not None:
            for metrics, sampled in ((a, sampled_a), (b, sampled_b)):
                if (not sampled or not math.isfinite(sampled["median"]) or
                        sampled["median"] < median(metrics, "storage_bytes")):
                    raise ValueError("invalid sampled storage peak")
            pair["sampled_peak_storage_reduction"] = (
                1 - median(b, "sampled_peak_storage_bytes") /
                median(a, "sampled_peak_storage_bytes")
            )
            sampled_pairs += 1
        groups[(cell["spot"], cell["method"], cell["target_mbb"], precision)].append(pair)
        valid_pairs += 1
    if sampled_pairs and sampled_pairs != valid_pairs:
        raise ValueError("inconsistent sampled storage coverage")
    rows = []
    for (spot, method, target, precision), pairs in sorted(groups.items()):
        rows.append({"spot": spot, "method": method, "target_mbb": target,
                     "precision": precision, "paired_solver_seeds": sorted(p["seed"] for p in pairs),
                     "distinct_range_pairs": len({p["range_hashes"] for p in pairs}),
                     **{metric: statistics.median(p[metric] for p in pairs)
                        for metric in ("end_to_end_speedup", "managed_storage_reduction",
                                       "peak_rss_reduction")},
                     **({"sampled_peak_storage_reduction": statistics.median(
                         p["sampled_peak_storage_reduction"] for p in pairs)}
                        if all("sampled_peak_storage_reduction" in p for p in pairs) else {})})
    return {"schema": "pe-pac-cfr-matched-summary/v3" if sampled_pairs else
            "pe-pac-cfr-matched-summary/v2", "groups": rows,
            "distinct_range_pairs_by_spot": {spot: len(pairs)
                                             for spot, pairs in sorted(range_pairs.items())},
            "excluded_candidate_cells": dict(exclusions),
            "scope": ("valid paired solver seeds on fixed ranges; sampled storage peak at exact BR checkpoints and final, not a continuous high-water mark"
                      if sampled_pairs else
                      "valid paired solver seeds on fixed ranges; managed storage at final checkpoint, not peak"),
            "quality": "independent CPU FP64 BR and matrix parity gates"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("matrix", type=Path)
    args = parser.parse_args()
    opener = gzip.open if args.matrix.suffix == ".gz" else open
    with opener(args.matrix, "rt", encoding="utf-8") as source:
        print(json.dumps(summarize(json.load(source)), indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
