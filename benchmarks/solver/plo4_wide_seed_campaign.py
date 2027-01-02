"""Run and compare repeated weighted PLO4 river campaigns."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import statistics

import plo4_wide_weighted as wide


def summarize_seeds(directory, seeds, width):
    if not seeds or len(set(seeds)) != len(seeds):
        raise ValueError("distinct seeds required")
    groups, provenance, tree_hashes = {}, None, {}
    expected = {(b[0], method, i) for b in wide.BOARDS
                for method in wide.METHODS for i in wide.CHECKPOINTS}
    for seed in seeds:
        folder = directory / str(seed)
        manifest = json.loads((folder / "manifest.json").read_text())
        if (manifest["seed"] != seed or manifest["width"] != width or
            manifest["boards"] != [list(b) for b in wide.BOARDS] or
            manifest["methods"] != wide.METHODS or manifest["checkpoints"] != list(wide.CHECKPOINTS) or
            manifest["workers"] != 1):
            raise ValueError("campaign contract mismatch")
        identity = (manifest["binary_revision"], manifest["environment"]["lane_sha256"],
                    manifest["environment"]["certifier_sha256"], manifest["tree"], manifest["workers"],
                    tuple(manifest["environment"].get(k) for k in ("platform", "machine", "cpu_model", "python")))
        if provenance is None:
            provenance = identity
        if identity != provenance:
            raise ValueError("binary or game settings changed between seeds")
        range_records = wide.read_records(folder / "ranges.jsonl.gz")
        ranges = {r["spot"]: r for r in range_records}
        if len(ranges) != len(range_records):
            raise ValueError("duplicate ranges")
        if set(ranges) != {b[0] for b in wide.BOARDS}:
            raise ValueError("missing ranges")
        for spot, board, *_ in wide.BOARDS:
            if ranges[spot]["board"] != board or ranges[spot]["ranges"] != wide.ranges_for(board, width, seed):
                raise ValueError("range generation contract mismatch")
        masses = {spot: wide.compatible_weight(r["ranges"]) for spot, r in ranges.items()}
        records = wide.read_records(folder / "records.jsonl.gz")
        seen, game_ids = set(), {}
        for r in records:
            key = (r["spot"], r["method"], r["iteration"])
            if key not in expected or key in seen or r["seed"] != seed:
                raise ValueError("unexpected or duplicate checkpoint")
            seen.add(key)
            spot = key[0]
            if tree_hashes.setdefault(spot, r["tree"]["tree_hash"]) != r["tree"]["tree_hash"]:
                raise ValueError("public tree changed between seeds")
            game_ids[spot] = wide.validate(r["lane"], r["tree"], r, r["certificate"],
                                           masses[spot], game_ids.get(spot))
            if (r["board"] != ranges[spot]["board"] or
                r["strategy_hash"] != r["certificate"]["strategy_hash"] or
                r["ordered_compatible_weight"] != masses[spot] or r["lane"]["combos"] != width):
                raise ValueError("checkpoint identity mismatch")
            quality = r["certificate"]["exploitability"]["percent_of_reference_pot"]
            times = [r[k] for k in ("solve_process_seconds", "certification_process_seconds", "end_to_end_seconds")]
            if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0 for x in [quality, *times]):
                raise ValueError("invalid measurement")
            if not math.isclose(times[0] + times[1], times[2], rel_tol=1e-9, abs_tol=1e-9):
                raise ValueError("inconsistent timing")
            rss = r["lane"]["peak_rss_bytes"]
            if type(rss) is not int or rss <= 0 or times[0] <= 0 or times[2] <= 0:
                raise ValueError("invalid resource measurement")
            groups.setdefault((spot, key[1], seed), []).append((key[2], quality, times, rss))
        if seen != expected:
            raise ValueError("incomplete campaign")
    result = {}
    for spot, *_ in wide.BOARDS:
        for method in wide.METHODS:
            targets = {}
            for target in wide.TARGETS:
                runs = []
                for seed in seeds:
                    points = sorted(groups[spot, method, seed])
                    hit = next((p for p in points if p[1] <= target), None)
                    runs.append({"seed": seed, "iteration": hit[0] if hit else None,
                                 "seconds": hit[2] if hit else None,
                                 "last_quality_pct": points[-1][1], "censored": hit is None})
                hits = [r["seconds"] for r in runs if not r["censored"]]
                targets[str(target)] = {"runs": runs, "reached": len(hits),
                    "median_seconds_all_seeds": [statistics.median(v) for v in zip(*hits)]
                    if len(hits) == len(seeds) else None}
            result[f"{spot}/{method}"] = targets
            final = [max(groups[spot, method, seed]) for seed in seeds]
            targets["final_quality_pct"] = {"per_seed": [p[1] for p in final],
                "min_median_max": [min(p[1] for p in final), statistics.median(p[1] for p in final),
                                   max(p[1] for p in final)],
                "peak_rss_bytes_per_seed": [p[3] for p in final]}
    for spot, *_ in wide.BOARDS:
        for method in wide.METHODS:
            for target in wide.TARGETS:
                base = result[f"{spot}/dcfr"][str(target)]["runs"]
                other = result[f"{spot}/{method}"][str(target)]["runs"]
                ratios = None
                if all(not a["censored"] and not b["censored"] for a, b in zip(base, other)):
                    ratios = [[a["seconds"][i] / b["seconds"][i] for i in (0, 2)]
                              for a, b in zip(base, other)]
                result[f"{spot}/{method}"][str(target)]["paired_speedup_vs_dcfr"] = {
                    "timing_order": ["solve_process", "end_to_end"], "per_seed": ratios,
                    "median": [statistics.median(v) for v in zip(*ratios)] if ratios else None}
    return {"schema": "pe-plo4-wide-seeds/v1", "seeds": list(seeds), "width": width,
            "binary_revision": provenance[0], "lane_sha256": provenance[1],
            "certifier_sha256": provenance[2],
            "timing_order": ["solve_process", "certification_process", "end_to_end"],
            "scope": "Exact BR in each declared finite game; first observed checkpoint, no interpolation.",
            "results": result}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lane", type=Path, required=True)
    parser.add_argument("--certify", type=Path, required=True)
    parser.add_argument("--binary-revision", required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--width", type=int, default=512)
    parser.add_argument("--seeds", type=int, nargs="+", default=[11, 23, 37])
    parser.add_argument("--timeout", type=int, default=1800)
    args = parser.parse_args()
    if len(set(args.seeds)) != len(args.seeds) or min(args.seeds) < 0:
        parser.error("distinct nonnegative seeds required")
    for seed in args.seeds:
        wide.run(args.lane.resolve(), args.certify.resolve(), args.output / str(seed),
                 args.binary_revision, width=args.width, seed=seed, timeout=args.timeout)
    report = summarize_seeds(args.output, args.seeds, args.width)
    (args.output / "seed_summary.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n")


if __name__ == "__main__":
    main()
