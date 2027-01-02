"""Summarize same-alpha predictive and discounted comparisons from audited archives."""
import argparse
import gzip
import hashlib
import json
import statistics
from pathlib import Path

from .paper_archive import BASELINES, GAMES, validate


def distribution(values):
    values = [v for v in values if v is not None]
    return {"count": len(values), "median": statistics.median(values) if values else None,
            "min": min(values) if values else None, "max": max(values) if values else None,
            "spread": max(values) - min(values) if values else None}


def summarize(discounted, predictive):
    for archive in (discounted, predictive):
        validate(archive)
    a, b = discounted["summary"], predictive["summary"]
    settings = ("iterations", "traversals", "seeds", "epsilon", "regret_fallback", "hidden_layers",
                "hidden_size", "train_steps", "value_steps", "average_steps", "batch_size", "capacity", "reset_instant")
    if (any(a[k] != b[k] for k in settings) or a["environment"] != b["environment"]
            or a["alpha_by_variant"].get("discounted") != b["alpha_by_variant"].get("predictive")
            or a["alpha_by_variant"].get("discounted") is None):
        raise ValueError("comparison settings or environment differ")
    configs = []
    for archive, variant in ((discounted, "discounted"), (predictive, "predictive")):
        configs.append({(p["game"], p["baseline"], p["seed"]): p["config"]
                        for p in archive["policies"] if p["variant"] == variant})
    for key in configs[0]:
        left, right = configs[0][key], configs[1].get(key)
        if right is None or any(left[k] != right[k] for k in ("alpha", "gamma", "learning_rate", "max_nodes", "fixture")):
            raise ValueError("paired policy settings differ")
    groups = []
    fields = ("normalized_exploitability", "exploitability", "training_seconds", "average_and_export_seconds",
              "exact_br_seconds", "variance_check_seconds", "checkpoint_bytes")
    for game in GAMES:
        for baseline in BASELINES:
            for variant, summary in (("discounted", a), ("predictive", b)):
                rows = [r for r in summary["runs"] if (r["game"], r["baseline"], r["variant"]) ==
                        (game, baseline, variant)]
                if sorted(r["seed"] for r in rows) != sorted(a["seeds"]):
                    raise ValueError("unmatched seeds")
                extra = {
                    "policy_forward_seconds": distribution([r.get("policy_forward_seconds") for r in rows]),
                    **{k: distribution([(r.get("resource_sizes") or {}).get(k) for r in rows])
                       for k in ("model_parameter_bytes", "strategy_replay_estimated_bytes",
                                 "value_replay_estimated_bytes")},
                }
                groups.append({"game": game, "baseline": baseline, "variant": variant,
                               "metrics": {**{k: distribution([r[k] for r in rows]) for k in fields},
                                           **{k: v for k, v in extra.items() if v["count"]},
                                           "peak_rss_bytes": distribution([
                                               (r["peak_rss_native"] if r["peak_rss_unit"] == "bytes" else
                                                r["peak_rss_native"] * 1024 if r["peak_rss_unit"] == "KiB" else None)
                                               for r in rows])}})
    measured = any("resource_sizes" in r or "policy_forward_seconds" in r
                   for summary in (a, b) for r in summary["runs"])
    scope = ("Policy forward covers average-policy export only. Replay sizes are Python estimates; "
             "parameter sizes exclude optimizer state." if measured else
             "Separate inference time, replay-buffer bytes and model-only bytes were not measured.")
    return {"schema": "paper-alpha-matched-summary/v1", "alpha": a["alpha_by_variant"]["discounted"],
            "seeds": a["seeds"], "groups": groups,
            "scope": "Same-alpha bounded runs. Export includes average-policy fitting. " + scope}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--discounted", type=Path, required=True)
    parser.add_argument("--predictive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    archives = []
    for path in (args.discounted, args.predictive):
        with gzip.open(path, "rt", encoding="utf-8") as source:
            archives.append(json.load(source))
    result = summarize(archives[0], archives[1])
    result["archive_sha256"] = [hashlib.sha256(path.read_bytes()).hexdigest()
                                for path in (args.discounted, args.predictive)]
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
