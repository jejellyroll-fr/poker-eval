"""Run bounded CD-CFR ablations against the exact Kuhn response oracle."""
import argparse
from fractions import Fraction
import hashlib
import json
from pathlib import Path
import platform
import statistics
import sys

from .kuhn_campaign import load_scheduler, run


# Each variant changes one setting relative to the scheduled baseline.
VARIANTS = {
    "uniform": {"mode": "uniform"},
    "scheduled": {"mode": "scheduled"},
    "certify_every_round": {"mode": "scheduled", "interval": 1},
    "certify_every_50": {"mode": "scheduled", "interval": 50},
    "relaxed_wait": {"mode": "scheduled", "max_wait_epochs": 1000000},
    "three_visits": {"mode": "scheduled", "minimum_visits": 3},
    "flat_priority": {"mode": "scheduled", "priority_model": "flat"},
    "misleading_priority": {"mode": "scheduled", "priority_model": "inverted"},
    "stale_evidence": {"mode": "stale"},
}


def summarize(runs):
    """Keep censored target runs visible; do not report a hit-time median for them."""
    targets = {}
    for target in runs[0]["targets"]:
        hits = [r["targets"][target]["first_checkpoint"] for r in runs]
        observed = [hit for hit in hits if hit is not None]
        targets[target] = {
            "hits": len(observed), "runs": len(hits),
            "median_seconds": statistics.median(h["seconds"] for h in observed)
            if len(observed) == len(hits) else None,
        }
    return {
        "median_seconds": statistics.median(r["total_seconds"] for r in runs),
        "median_certification_seconds": statistics.median(r["seconds"]["certification"] for r in runs),
        "median_scheduling_seconds": statistics.median(r["seconds"]["scheduling"] for r in runs),
        "median_best_nashconv": str(statistics.median(
            Fraction(r["best_nashconv"]) for r in runs)),
        "targets": targets,
    }


def campaign(lib, rounds, batch, repeats):
    if repeats < 1:
        raise ValueError("positive repeats required")
    results = {name: [] for name in VARIANTS}
    # Rotate execution order to reduce systematic first/last-run effects.
    names = list(VARIANTS)
    for repeat in range(repeats):
        offset = repeat % len(names)
        for name in names[offset:] + names[:offset]:
            results[name].append(run(lib, rounds=rounds, batch=batch, **VARIANTS[name]))
    return {name: {"summary": summarize(rows), "runs": rows} for name, rows in results.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--rounds", type=int, default=80)
    parser.add_argument("--batch", type=int, default=4)
    parser.add_argument("--repeats", type=int, default=3)
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[2]
    sources = ("research/cd_cfr/kuhn_ablations.py", "research/cd_cfr/kuhn_campaign.py",
               "src/solver/domain/cd_cfr_scheduler.c", "include/poker_eval/solver/pe_cd_cfr_scheduler.h")
    report = {
        "schema": "cd-cfr-kuhn-ablations/v1", "platform": platform.platform(),
        "python": sys.version, "library_sha256": hashlib.sha256(args.library.read_bytes()).hexdigest(),
        "source_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in sources},
        "scope": "Exact Kuhn NashConv; heuristic selective updates; full traversal every round",
        "variants": VARIANTS, "results": campaign(load_scheduler(args.library), args.rounds,
                                                    args.batch, args.repeats),
    }
    try:
        import resource
        peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        report["process_peak_rss_bytes"] = peak * (1 if sys.platform == "darwin" else 1024)
    except ImportError:
        report["process_peak_rss_bytes"] = None
    args.output.write_text(json.dumps(report, indent=2) + "\n")


if __name__ == "__main__":
    main()
