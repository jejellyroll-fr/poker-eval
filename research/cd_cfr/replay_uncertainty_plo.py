"""Replay frozen policies and paired time-to-target claims for the #356 comparison."""
import argparse
from fractions import Fraction
import gzip
import hashlib
import json
import math
from pathlib import Path
import statistics

from . import plo_river_campaign as river
from .compare_uncertainty_plo import MODES, NATIVE_DEPENDENCIES
from .replay_plo_certificates import MAX_REPORT_BYTES
from .replay_selective_plo import verify_run

ROOT = Path(__file__).resolve().parents[2]
SOURCE_FILES = {
    "research/cd_cfr/compare_uncertainty_plo.py", "research/cd_cfr/selective_plo.py",
    "research/cd_cfr/uncertainty_priority.py", "research/cd_cfr/response_oracle.py",
    "research/cd_cfr/kuhn_campaign.py", "src/solver/domain/work_priority.c",
    "src/solver/domain/cd_cfr_scheduler.c", "include/poker_eval/solver/pe_work_priority.h",
    "research/sequence_form/plo_reference.py", "research/cd_cfr/plo_river_campaign.py",
    "benchmarks/baseline/pe_plo4_time_to_target_spots.json",
}


def paired_summary(spots, repeats):
    result = {}
    for target in map(str, river.TARGET_POT_FRACTIONS):
        comparisons = {}
        for baseline in ("uniform", "uncertainty"):
            ratios, censored, regressions = [], 0, 0
            for spot in spots:
                runs = {(r["repeat"], r["mode"]): r for r in spot["runs"]}
                for repeat in range(repeats):
                    a, b = runs[repeat, baseline], runs[repeat, "selective"]
                    regressions += Fraction(b["best_nashconv"]) > Fraction(a["best_nashconv"])
                    x, y = (r["targets"][target]["first_checkpoint"] for r in (a, b))
                    if x is None or y is None:
                        censored += 1
                    else:
                        if x["seconds"] <= 0 or y["seconds"] <= 0:
                            raise ValueError("nonpositive target time")
                        ratios.append(x["seconds"] / y["seconds"])
            median = statistics.median(ratios) if ratios else None
            comparisons[baseline + "_over_cd"] = {
                "paired_hits": len(ratios), "censored_pairs": censored,
                "quality_regressions": regressions, "median_speedup": median,
                "gate_passed": bool(ratios and not censored and not regressions and median >= 1.25)}
        result[target] = comparisons
    return result


def verify(report, spots_bytes, root=ROOT):
    if report["schema"] not in ("cd-cfr-uncertainty-comparison/v2", "cd-cfr-uncertainty-comparison/v3"):
        raise ValueError("unsupported comparison schema")
    params = report["parameters"]
    hands, repeats = params["hands"], params["repeats"]
    if (type(hands) is not int or not 1 <= hands <= 128 or
            type(repeats) is not int or not 1 <= repeats <= 100):
        raise ValueError("unsupported comparison dimensions")
    required = SOURCE_FILES | set(NATIVE_DEPENDENCIES) if report["schema"].endswith("/v3") else SOURCE_FILES
    if set(report["source_sha256"]) != required:
        raise ValueError("incomplete source identity")
    source = json.loads(spots_bytes)["spots"]
    if len(report["spots"]) != len(source):
        raise ValueError("spot coverage mismatch")
    checked = 0
    for spot, record in zip(source, report["spots"]):
        game = river.fixture(spot, hands)
        if record["spot"] != spot["id"] or record["game_hash"] != game["game_hash"]:
            raise ValueError("game identity mismatch")
        seen = set()
        for run in record["runs"]:
            key = (run["repeat"], run["mode"])
            if key in seen:
                raise ValueError("duplicate comparison run")
            seen.add(key)
            if run["scheduling"] != dict(priority_model="observed", cost_model="pairs",
                    minimum_visits=1, max_wait_epochs=8, stale_evidence=False):
                raise ValueError("incomparable scheduling configuration")
            verify_run(game, run, params, allow_uncertainty=True)
            if set(run["seconds"]) != {"setup", "traversal", "scheduling", "certification", "averaging"}:
                raise ValueError("incomplete timing components")
            times = list(run["seconds"].values())
            if (any(type(t) not in (int, float) or not math.isfinite(t) or t < 0 for t in times)
                    or math.fsum(times) > run["total_seconds"] + 1e-8):
                raise ValueError("invalid timing components")
            checked += 1
        if seen != {(i, mode) for i in range(repeats) for mode in MODES}:
            raise ValueError("run coverage mismatch")
    summary = paired_summary(report["spots"], repeats)
    if summary != report["target_summary"]:
        raise ValueError("paired target summary mismatch")
    changed = []
    for name, digest in report["source_sha256"].items():
        path = (root / name).resolve()
        if (not path.is_relative_to(root.resolve()) or not isinstance(digest, str)
                or len(digest) != 64 or any(c not in "0123456789abcdef" for c in digest)):
            raise ValueError("invalid source identity")
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            changed.append(name)
    return {"verified_frozen_policies": checked, "spots": len(source),
            "changed_source_files": sorted(changed), "target_summary": summary,
            "scope": "Frozen policies and paired accounting; historical checkpoint policies and timings are not independently measured."}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--strict-source", action="store_true")
    args = parser.parse_args()
    opener = gzip.open if args.report.suffix == ".gz" else open
    with opener(args.report, "rb") as source:
        data = source.read(MAX_REPORT_BYTES + 1)
    if len(data) > MAX_REPORT_BYTES:
        parser.error("report exceeds replay byte limit")
    result = verify(json.loads(data), river.SPOTS.read_bytes())
    print(json.dumps(result, indent=2, allow_nan=False))
    if args.strict_source and result["changed_source_files"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
