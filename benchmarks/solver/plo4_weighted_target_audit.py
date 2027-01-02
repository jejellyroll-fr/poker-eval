"""Audit observed target hits in a weighted PLO4 campaign archive."""
import argparse
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics

if __package__:
    from .plo4_weighted_river_campaign import BOARDS, METHODS, SEEDS, CHECKPOINTS, TARGETS
else:
    from plo4_weighted_river_campaign import BOARDS, METHODS, SEEDS, CHECKPOINTS, TARGETS


def audit(records):
    """Require a complete matched grid and distinguish hit-only statistics."""
    expected = {(spot, method, seed, iteration) for spot, *_ in BOARDS
                for method in METHODS for seed in SEEDS for iteration in CHECKPOINTS}
    indexed = {}
    identities = {}
    for row in records:
        key = tuple(row[k] for k in ("spot", "method", "seed", "iteration"))
        if key not in expected or key in indexed:
            raise ValueError(f"unexpected or duplicate checkpoint {key}")
        cert = row["certificate"]
        if cert["verdict"] != "certified" or not cert["converged"]:
            raise ValueError(f"uncertified checkpoint {key}")
        if (cert["tree_hash"] != row["tree"]["tree_hash"] or
                cert["strategy_hash"] != row["profile"]["strategy_hash"] or
                cert["range_hashes"] != row["lane"]["range_hashes"] or
                cert["averaging"] != "average_policy"):
            raise ValueError(f"identity mismatch {key}")
        identity = (cert["tree_hash"], tuple(cert["range_hashes"]))
        if identities.setdefault((key[0], key[2]), identity) != identity:
            raise ValueError(f"unmatched game {key}")
        quality = cert["exploitability"]["percent_of_reference_pot"]
        times = [row[k] for k in ("solve_process_seconds", "certification_process_seconds",
                                    "end_to_end_seconds")]
        if any(type(x) not in (int, float) or not math.isfinite(x) or x < 0
               for x in [quality, *times]):
            raise ValueError(f"invalid measurement {key}")
        if not math.isclose(times[0] + times[1], times[2], rel_tol=1e-9, abs_tol=1e-9):
            raise ValueError(f"inconsistent timing {key}")
        indexed[key] = (quality, times)
    if indexed.keys() != expected:
        raise ValueError("incomplete checkpoint grid")
    result = {}
    for spot, *_ in BOARDS:
        for method in METHODS:
            targets = {}
            for target in TARGETS:
                runs = []
                for seed in SEEDS:
                    points = [(iteration, *indexed[spot, method, seed, iteration])
                              for iteration in sorted(CHECKPOINTS)]
                    hit = next((p for p in points if p[1] <= target), None)
                    runs.append({"seed": seed, "first_observed_hit_iteration": hit[0] if hit else None,
                                 "hit_solve_process_seconds": hit[2][0] if hit else None,
                                 "hit_end_to_end_seconds": hit[2][2] if hit else None,
                                 "last_checkpoint_iteration": points[-1][0],
                                 "last_quality_pct": points[-1][1], "censored": hit is None,
                                 "later_quality_regression": bool(hit and any(
                                     p[0] > hit[0] and p[1] > target for p in points))})
                hits = [r["hit_solve_process_seconds"] for r in runs if not r["censored"]]
                targets[str(target)] = {"runs": runs, "reached": len(hits),
                    "median_solve_seconds_all_seeds": statistics.median(hits) if len(hits) == len(runs) else None,
                    "median_solve_seconds_hits_only": statistics.median(hits) if hits else None,
                    "hit_seconds_min_max": [min(hits), max(hits)] if hits else None}
            result[f"{spot}/{method}"] = targets
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    with gzip.open(args.archive, "rt", encoding="utf-8") as source:
        result = audit(json.loads(line) for line in source)
    report = {"schema": "pe-plo4-weighted-target-audit/v1",
              "archive_sha256": hashlib.sha256(args.archive.read_bytes()).hexdigest(),
              "scope": "First observed checkpoint only. Independent process timings include internal BR. "
                       "No interpolation or continuous first-crossing claim. Hit-only medians exclude censored runs.",
              "targets_pct_of_reference_pot": TARGETS, "results": result}
    with args.output.open("x", encoding="utf-8") as out:
        json.dump(report, out, indent=2, allow_nan=False)
        out.write("\n")


if __name__ == "__main__":
    main()
