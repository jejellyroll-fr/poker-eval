"""Report seed-paired quality differences for matched neural CFR archives."""
import argparse
import gzip
import hashlib
import json
import statistics
from pathlib import Path

from .paper_archive import GAMES
from .paper_matched_summary import summarize


def paired_quality(discounted, predictive):
    # Reuse the archive, environment, seed and configuration checks.
    matched = summarize(discounted, predictive)
    rows = {}
    scales = {}
    for archive, variant in ((discounted, "discounted"), (predictive, "predictive")):
        for row in archive["summary"]["runs"]:
            if row["variant"] == variant:
                rows[row["game"], variant, row["baseline"], row["seed"]] = row["normalized_exploitability"]
                key = (row["game"], row["seed"])
                if key in scales and scales[key] != row["utility_scale"]:
                    raise ValueError("paired utility scales differ")
                scales[key] = row["utility_scale"]
    configs = {}
    for archive, variant in ((discounted, "discounted"), (predictive, "predictive")):
        for policy in archive["policies"]:
            if policy["variant"] != variant:
                continue
            key = (policy["game"], policy["seed"])
            cfg = policy["config"]
            values = tuple(cfg[k] for k in ("alpha", "gamma", "learning_rate", "max_nodes", "fixture"))
            if key in configs and configs[key] != values:
                raise ValueError("paired policy settings differ across baselines")
            configs[key] = values
    contrasts = (
        (("discounted", "learned"), ("predictive", "learned")),
        (("discounted", "zero"), ("predictive", "zero")),
        (("discounted", "zero"), ("discounted", "learned")),
        (("predictive", "zero"), ("predictive", "learned")),
    )
    groups = []
    for game in GAMES:
        for reference, candidate in contrasts:
            pairs = []
            for seed in sorted(matched["seeds"]):
                left = rows[(game, *reference, seed)]
                right = rows[(game, *candidate, seed)]
                pairs.append({"seed": seed, "reference": left, "candidate": right,
                              "difference": right - left})
            differences = [p["difference"] for p in pairs]
            groups.append({"game": game, "reference": list(reference), "candidate": list(candidate),
                           "pairs": pairs, "median_difference": statistics.median(differences),
                           "min_difference": min(differences), "max_difference": max(differences),
                           "candidate_better": sum(d < 0 for d in differences),
                           "equal": sum(d == 0 for d in differences)})
    return {"schema": "neural-cfr-paired-quality/v1", "alpha": matched["alpha"],
            "seeds": sorted(matched["seeds"]), "groups": groups,
            "scope": "Differences are candidate minus reference normalized exploitability. "
                     "Negative values favor the candidate. Ranges describe observed seeds only."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discounted", type=Path, required=True)
    parser.add_argument("--predictive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    paths = (args.discounted, args.predictive)
    archives = []
    for path in paths:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            archives.append(json.load(source))
    report = paired_quality(archives[0], archives[1])
    report["archive_sha256"] = [hashlib.sha256(path.read_bytes()).hexdigest() for path in paths]
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(report, output, indent=2, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
