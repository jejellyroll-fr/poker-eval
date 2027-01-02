"""Compare uniform, CD-CFR and #258 gap-fallback scheduling on bounded PLO."""
import argparse
from fractions import Fraction
import gzip
import hashlib
import json
import platform
import statistics
from pathlib import Path

from . import selective_plo as study

MODES = ("uniform", "selective", "uncertainty")
NATIVE_DEPENDENCIES = (
    "include/poker_eval/solver/pe_cd_cfr_scheduler.h",
    "include/poker_eval/solver/pe_online_stats.h",
    "src/solver/domain/online_stats.c",
    "src/solver/domain/finite_double.h",
    "research/cd_cfr/native_library.py",
)


def summarize(spots, repeats):
    result = {}
    for fraction in map(str, study.river.TARGET_POT_FRACTIONS):
        comparisons = {}
        for baseline in ("uniform", "uncertainty"):
            ratios, censored, quality_regressions = [], 0, 0
            for spot in spots:
                runs = {(r["repeat"], r["mode"]): r for r in spot["runs"]}
                if len(runs) != len(spot["runs"]) or set(runs) != {
                        (i, mode) for i in range(repeats) for mode in MODES}:
                    raise ValueError("incomplete or duplicate comparison")
                for i in range(repeats):
                    baseline_gap = Fraction(runs[i, baseline]["best_nashconv"])
                    candidate_gap = Fraction(runs[i, "selective"]["best_nashconv"])
                    if min(baseline_gap, candidate_gap) < 0:
                        raise ValueError("negative certified gap")
                    quality_regressions += candidate_gap > baseline_gap
                    a, b = (runs[i, mode]["targets"][fraction]["first_checkpoint"]
                            for mode in (baseline, "selective"))
                    if a is None or b is None:
                        censored += 1
                    else:
                        ratios.append(a["seconds"] / b["seconds"])
            median = statistics.median(ratios) if ratios else None
            comparisons[baseline + "_over_cd"] = {
                "paired_hits": len(ratios), "censored_pairs": censored,
                "quality_regressions": quality_regressions,
                "median_speedup": median,
                "gate_passed": bool(ratios and not censored and not quality_regressions and median >= 1.25)}
        result[fraction] = comparisons
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--hands", type=int, default=64)
    parser.add_argument("--rounds", type=int, default=80)
    parser.add_argument("--batch", type=int, default=32)
    parser.add_argument("--interval", type=int, default=20)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=float)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    library = args.library.resolve(strict=True)
    lib = study.load_scheduler(library)
    spots = []
    for spot in json.loads(study.river.SPOTS.read_text())["spots"]:
        game = study.river.fixture(spot, args.hands)
        runs = []
        for repeat in range(args.repeats):
            order = MODES[repeat % 3:] + MODES[:repeat % 3]
            for mode in order:
                row = study.run(lib, game, mode, args.rounds, args.batch, args.interval, args.seconds)
                row["repeat"] = repeat
                runs.append(row)
        spots.append({"spot": spot["id"], "game_hash": game["game_hash"], "runs": runs})
    root = Path(__file__).resolve().parents[2]
    paths = [Path(__file__), Path(study.__file__), Path(study.__file__).with_name("uncertainty_priority.py"),
             Path(study.__file__).with_name("response_oracle.py"), Path(study.__file__).with_name("kuhn_campaign.py"),
             root / "src/solver/domain/work_priority.c", root / "src/solver/domain/cd_cfr_scheduler.c",
             root / "include/poker_eval/solver/pe_work_priority.h", root / "research/sequence_form/plo_reference.py",
             Path(study.river.__file__), study.river.SPOTS, *(root / p for p in NATIVE_DEPENDENCIES)]
    report = {"schema": "cd-cfr-uncertainty-comparison/v3", "platform": platform.platform(),
              "library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
              "source_sha256": {str(p.resolve().relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths},
              "parameters": {k: v for k, v in vars(args).items() if k not in ("library", "output")},
              "scope": "Current-policy exact action gaps with assumed stderr=1 for #258; no sampled variance. "
                       "All methods use the same independent BR and checkpoints. Shared fixture generation excluded.",
              "target_summary": summarize(spots, args.repeats), "spots": spots}
    with args.output.open("xb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(report, separators=(",", ":"), allow_nan=False).encode() + b"\n")


if __name__ == "__main__":
    main()
