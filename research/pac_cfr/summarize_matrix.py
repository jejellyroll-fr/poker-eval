"""Summarize matched precision cells from the #627 PLO4 matrix."""
import argparse
from collections import Counter, defaultdict
import gzip
import json
import math
from pathlib import Path
import statistics

# Match the predeclared gates in benchmarks/solver/plo4_cross_backend_matrix.py.
PARITY_ABSOLUTE = 1e-6
PARITY_RELATIVE = 1e-6


def within_parity(actual, reference):
    return abs(actual - reference) <= PARITY_ABSOLUTE + PARITY_RELATIVE * max(
        abs(actual), abs(reference))


def validate_quality(cell):
    """Check the evidence behind the writer's eligibility flags before ranking."""
    metrics = cell["metrics"]
    if (cell.get("status") != "measured" or cell.get("invalid_reasons") != [] or
            cell.get("implementations", {}).get("certification") != "cpu_fp64_exact" or
            any(metrics.get(key) is not True for key in
                ("certificate_all_certified", "parity_ok", "memory_within_budget"))):
        raise ValueError("inconsistent quality eligibility")
    runs = cell.get("runs")
    if not isinstance(runs, list) or not runs:
        raise ValueError("missing certified runs")
    target = cell["target_mbb"]
    if not isinstance(target, (int, float)) or not math.isfinite(target) or target <= 0:
        raise ValueError("invalid target")
    values, nash_values = [], []
    for run in runs:
        cert = run.get("certificate") or {}
        if (run.get("complete") is not True or run.get("reached") is not True or
                cert.get("verdict") != "certified" or cert.get("mode") != "exact" or
                cert.get("tree_hash") != cell["game"]["tree_hash"] or
                cert.get("range_hashes") != cell["game"]["range_hashes"]):
            raise ValueError("invalid run certificate")
        exp = (cert.get("exploitability") or {}).get("mbb_per_game")
        if (type(exp) not in (int, float) or not math.isfinite(exp) or
                exp < 0 or exp > target or
                (run.get("certificate_metrics") or {}).get("exploitability_mbb_per_game") != exp):
            raise ValueError("invalid certified target evidence")
        nash = (cert.get("nashconv") or {}).get("chips")
        if (type(nash) not in (int, float) or not math.isfinite(nash) or nash < 0 or
                (run.get("certificate_metrics") or {}).get("nash_conv_chips") != nash):
            raise ValueError("invalid certified Nash convergence evidence")
        values.append(exp)
        nash_values.append(nash)
    for key, samples in (("certificate_exploitability_mbb_per_game", values),
                         ("certificate_nash_conv_chips", nash_values)):
        stat = metrics.get(key) or {}
        if (stat.get("count") != len(samples) or stat.get("median") != statistics.median(samples) or
                stat.get("max") != max(samples)):
            raise ValueError("certificate summary differs from runs")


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
        validate_quality(ref)
        validate_quality(cell)
        a, b = ref["metrics"], cell["metrics"]
        for run in cell["runs"]:
            for key, reference_key in (
                    ("exploitability_mbb_per_game", "certificate_exploitability_mbb_per_game"),
                    ("nash_conv_chips", "certificate_nash_conv_chips")):
                if not within_parity(run["certificate_metrics"][key], a[reference_key]["median"]):
                    raise ValueError("certified quality differs from reference")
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
