"""Isolated paired ablations for selective CD-CFR on bounded PLO4 rivers."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
# Fixed interpreter and module, with arguments passed without a shell.
# nosemgrep
import subprocess  # nosec B404
import sys
import time

from . import selective_plo as selective
from .isolated_resources import peak_rss


VARIANTS = {
    "uniform": {"mode": "uniform"},
    "selective": {"mode": "selective"},
    "unit_cost": {"mode": "selective", "cost_model": "unit"},
    "flat_priority": {"mode": "selective", "priority_model": "flat"},
    "misleading_priority": {"mode": "selective", "priority_model": "inverted"},
    "relaxed_wait": {"mode": "selective", "max_wait_epochs": 2**63},
    "minimum_visits_3": {"mode": "selective", "minimum_visits": 3},
    "stale_evidence": {"mode": "selective", "stale_evidence": True},
    "certify_every_round": {"mode": "selective", "interval_multiplier": 0},
    "sparse_certification": {"mode": "selective", "interval_multiplier": 2},
}


def worker(library, spot_id, variant, rounds, batch, interval, hands, seconds):
    spot = next(s for s in json.loads(selective.river.SPOTS.read_text())["spots"] if s["id"] == spot_id)
    start = time.perf_counter()
    lib = selective.load_scheduler(library)
    game = selective.river.fixture(spot, hands)
    setup = time.perf_counter() - start
    options = dict(VARIANTS[variant])
    multiplier = options.pop("interval_multiplier", 1)
    result = selective.run(lib, game, rounds=rounds, batch=batch,
                           interval=1 if multiplier == 0 else interval * multiplier,
                           seconds=seconds, **options)
    snap = selective.river.snapshot(game, result["best_policy"], result["best_snapshot"]["policy_version"])
    if (snap.game_hash != game["game_hash"] or snap.strategy_hash != result["best_snapshot"]["strategy_hash"]
            or selective.best_response_gap(game, result["best_policy"]) != selective.F(result["best_nashconv"])):
        raise ArithmeticError("best snapshot failed independent replay")
    return dict(variant=variant, game_hash=game["game_hash"], setup_seconds=setup,
                peak_process_rss_bytes=peak_rss(), run=result, best_snapshot_replayed=True)


def summarize_v1(spots, repeats):
    """Reconstruct historical v1 summaries, whose gate considered speed only."""
    summary = {}
    for spot in spots:
        rows = {(r["repeat"], r["variant"]): r for r in spot["runs"]}
        if len(rows) != len(spot["runs"]) or set(rows) != {
                (i, v) for i in range(repeats) for v in VARIANTS}:
            raise ValueError("incomplete or duplicate paired runs")
        if len({r["game_hash"] for r in rows.values()}) != 1:
            raise ValueError("unmatched games")
        for variant in VARIANTS:
            runs = [rows[i, variant] for i in range(repeats)]
            rss = [r["peak_process_rss_bytes"] for r in runs if r["peak_process_rss_bytes"] is not None]
            targets = {}
            for target in map(str, selective.river.TARGET_POT_FRACTIONS):
                ratios = []
                for i in range(repeats):
                    a, b = (rows[i, v]["run"]["targets"][target]["first_checkpoint"]
                            for v in ("uniform", variant))
                    if a is not None and b is not None and a["seconds"] > 0 and b["seconds"] > 0:
                        ratios.append((rows[i, "uniform"]["setup_seconds"] + a["seconds"]) /
                                      (rows[i, variant]["setup_seconds"] + b["seconds"]))
                median = statistics.median(ratios) if len(ratios) == repeats else None
                targets[target] = dict(paired_hits=len(ratios), censored_pairs=repeats-len(ratios),
                                       median_speedup=median, gate_passed=median is not None and median >= 1.25)
            summary[f'{spot["spot"]}/{variant}'] = dict(
                median_best_nashconv=str(statistics.median(selective.F(r["run"]["best_nashconv"]) for r in runs)),
                median_total_seconds=statistics.median(r["run"]["total_seconds"] for r in runs),
                median_certification_seconds=statistics.median(r["run"]["seconds"]["certification"] for r in runs),
                median_peak_rss_bytes=statistics.median(rss) if len(rss) == repeats else None,
                targets=targets)
    return summary


def summarize(spots, repeats):
    """Require paired speed and independently certified quality for a gate."""
    if type(repeats) is not int or repeats < 1:
        raise ValueError("positive repeat count required")
    summary = summarize_v1(spots, repeats)
    for spot in spots:
        rows = {(r["repeat"], r["variant"]): r for r in spot["runs"]}
        for variant in VARIANTS:
            gaps = [(selective.F(rows[i, "uniform"]["run"]["best_nashconv"]),
                     selective.F(rows[i, variant]["run"]["best_nashconv"])) for i in range(repeats)]
            if any(a < 0 or b < 0 for a, b in gaps):
                raise ValueError("negative certified NashConv")
            regressions = sum(candidate > baseline for baseline, candidate in gaps)
            for target in summary[f'{spot["spot"]}/{variant}']["targets"].values():
                target["speed_gate_passed"] = target["gate_passed"]
                target["quality_pairs"] = repeats
                target["quality_regressions"] = regressions
                target["gate_passed"] = target["speed_gate_passed"] and regressions == 0
    return summary


def campaign(library, rounds, batch, interval, hands, repeats, seconds=None, spot_ids=None):
    if min(rounds, batch, interval, hands, repeats) < 1 or batch > 4 * hands:
        raise ValueError("invalid campaign dimensions")
    available = [s["id"] for s in json.loads(selective.river.SPOTS.read_text())["spots"]]
    spots = available if spot_ids is None else list(spot_ids)
    if not spots or len(set(spots)) != len(spots) or not set(spots) <= set(available):
        raise ValueError("invalid spots")
    results = []
    for spot in spots:
        runs = []
        for repeat in range(repeats):
            names = list(VARIANTS)
            offset = repeat % len(names)
            for variant in names[offset:] + names[:offset]:
                command = [sys.executable, "-m", "research.cd_cfr.plo_ablations", "--worker", spot, variant,
                           "--library", str(library), "--rounds", str(rounds), "--batch", str(batch),
                           "--interval", str(interval), "--hands", str(hands)]
                if seconds is not None:
                    command.extend(["--seconds", str(seconds)])
                tick = time.perf_counter()
                # nosemgrep
                process = subprocess.run(command, check=True, capture_output=True, text=True,  # nosec B603
                                         timeout=max(120, rounds * 5), env={**os.environ, "OMP_NUM_THREADS": "1"})
                row = json.loads(process.stdout)
                row.update(repeat=repeat, process_wall_seconds=time.perf_counter() - tick)
                runs.append(row)
        results.append(dict(spot=spot, runs=runs))
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--worker", nargs=2, metavar=("SPOT", "VARIANT"), help=argparse.SUPPRESS)
    parser.add_argument("--spot", action="append")
    parser.add_argument("--rounds", type=int, default=80)
    parser.add_argument("--batch", type=int, default=8)
    parser.add_argument("--interval", type=int, default=20)
    parser.add_argument("--hands", type=int, default=8)
    parser.add_argument("--repeats", type=int, default=3)
    parser.add_argument("--seconds", type=float)
    args = parser.parse_args()
    library = args.library.resolve(strict=True)
    if args.worker:
        print(json.dumps(worker(library, *args.worker, args.rounds, args.batch, args.interval,
                                args.hands, args.seconds), allow_nan=False))
        return
    if args.output is None:
        parser.error("--output is required")
    spots = campaign(library, args.rounds, args.batch, args.interval, args.hands, args.repeats,
                     args.seconds, args.spot)
    root = Path(__file__).resolve().parents[2]
    sources = [Path(__file__), Path(selective.__file__), Path(selective.river.__file__),
               Path(__file__).with_name("response_oracle.py"), Path(__file__).with_name("kuhn_campaign.py"),
               root / "src/solver/domain/cd_cfr_scheduler.c", root / "include/poker_eval/solver/pe_cd_cfr_scheduler.h"]
    report = dict(schema="cd-cfr-plo-ablations/v2", platform=platform.platform(), python=sys.version,
                  library_sha256=hashlib.sha256(library.read_bytes()).hexdigest(),
                  spots_sha256=hashlib.sha256(selective.river.SPOTS.read_bytes()).hexdigest(),
                  source_sha256={str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in sources},
                  parameters=dict(rounds=args.rounds, batch=args.batch, interval=args.interval, hands=args.hands,
                                  repeats=args.repeats, seconds=args.seconds), variants=VARIANTS,
                  scope="bounded PLO4 rivers; exact rational BR; target times include setup and certification, exclude process startup",
                  spots=spots, summary=summarize(spots, args.repeats))
    with args.output.open("xb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(report, separators=(",", ":"), allow_nan=False).encode() + b"\n")


if __name__ == "__main__":
    main()
