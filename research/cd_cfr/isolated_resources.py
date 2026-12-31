"""Measure each CD-CFR river variant in a separate process."""
import argparse
import gzip
import hashlib
import json
import os
from pathlib import Path
import platform
import statistics
# Process execution is limited to explicit argument lists without a shell.
# nosemgrep
import subprocess  # nosec B404
import sys
import time

from . import plo_river_campaign as river
from .kuhn_campaign import load_scheduler


def peak_rss():
    try:
        import resource
        value = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        if sys.platform == "darwin":
            return int(value)
        if sys.platform.startswith("linux"):
            return int(value * 1024)
    except (ImportError, OSError):
        pass
    return None


def worker(library, spot_id, mode, rounds, batch, interval, hands, seconds):
    spot = next(s for s in json.loads(river.SPOTS.read_text())["spots"] if s["id"] == spot_id)
    start = time.perf_counter()
    lib = load_scheduler(library)
    game = river.fixture(spot, hands)
    setup = time.perf_counter() - start
    result = river.run(lib, game, mode, rounds, batch, interval, seconds)
    policy = result["best_policy"]
    identity = result["best_snapshot"]
    actual = river.snapshot(game, policy, identity["policy_version"])
    if (actual.game_hash != identity["game_hash"] or
            actual.strategy_hash != identity["strategy_hash"] or
            river.exact_gap(game, policy) != river.F(result["best_nashconv"])):
        raise ValueError("best snapshot failed independent replay")
    return {"run": result, "setup_seconds": setup, "peak_process_rss_bytes": peak_rss(),
            "game_hash": game["game_hash"], "best_snapshot_replayed": True}


def summarize_resources(spots):
    output = {}
    for spot in spots:
        for mode in river.MODES:
            runs = [r for r in spot["runs"] if r["mode"] == mode]
            rss = [r["peak_process_rss_bytes"] for r in runs
                   if r["peak_process_rss_bytes"] is not None]
            wall = [r["process_wall_seconds"] for r in runs]
            output[f'{spot["spot"]}/{mode}'] = {
                "peak_rss_bytes_min_median_max": [min(rss), statistics.median(rss), max(rss)] if rss else None,
                "process_wall_seconds_min_median_max": [min(wall), statistics.median(wall), max(wall)],
            }
    return output


def campaign(library, rounds, batch, interval, hands, repeats, seconds=None):
    if min(rounds, batch, interval, hands, repeats) < 1 or batch > 4 * hands:
        raise ValueError("invalid campaign dimensions")
    spots = []
    for spot in json.loads(river.SPOTS.read_text())["spots"]:
        runs = []
        for repeat in range(repeats):
            offset = repeat % len(river.MODES)
            for mode in river.MODES[offset:] + river.MODES[:offset]:
                command = [sys.executable, "-m", "research.cd_cfr.isolated_resources",
                           "--worker", spot["id"], mode, "--library", str(library),
                           "--rounds", str(rounds), "--batch", str(batch),
                           "--interval", str(interval), "--hands", str(hands)]
                if seconds is not None:
                    command.extend(["--seconds", str(seconds)])
                start = time.perf_counter()
                # The interpreter and module are fixed, and mode comes from river.MODES.
                # nosemgrep
                completed = subprocess.run(  # nosec B603  # nosemgrep
                    command, capture_output=True, text=True, check=True,
                                           timeout=max(120, rounds * 5),
                                           env={**os.environ, "OMP_NUM_THREADS": "1"})
                wall = time.perf_counter() - start
                row = json.loads(completed.stdout)
                run = row.pop("run")
                run.update(row, repeat=repeat, process_wall_seconds=wall)
                runs.append(run)
        spots.append({"spot": spot["id"], "runs": runs})
    root = Path(__file__).resolve().parents[2]
    sources = ("research/cd_cfr/isolated_resources.py", "research/cd_cfr/plo_river_campaign.py",
               "research/cd_cfr/kuhn_campaign.py", "src/solver/domain/cd_cfr_scheduler.c",
               "include/poker_eval/solver/pe_cd_cfr_scheduler.h")
    return {"schema": "cd-cfr-isolated-resources/v1", "platform": platform.platform(),
            "python": sys.version, "library_sha256": hashlib.sha256(library.read_bytes()).hexdigest(),
            "source_sha256": {name: hashlib.sha256((root / name).read_bytes()).hexdigest() for name in sources},
            "spots_sha256": hashlib.sha256(river.SPOTS.read_bytes()).hexdigest(),
            "parameters": dict(rounds=rounds, batch=batch, interval=interval, hands=hands,
                               repeats=repeats, seconds=seconds),
            "scope": "finite synthetic river games; process RSS includes setup and replay; "
                     "target times exclude process startup and fixture setup",
            "target_summary": river.summarize(spots), "resources": summarize_resources(spots),
            "spots": spots}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--worker", nargs=2, metavar=("SPOT", "MODE"), help=argparse.SUPPRESS)
    parser.add_argument("--library", type=Path, required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--rounds", type=int, default=200)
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
    if not args.output:
        parser.error("--output is required")
    result = campaign(library, args.rounds, args.batch, args.interval, args.hands, args.repeats, args.seconds)
    with args.output.open("xb") as raw:
        with gzip.GzipFile(filename="", fileobj=raw, mode="wb", mtime=0) as compressed:
            compressed.write(json.dumps(result, separators=(",", ":"), allow_nan=False).encode())
            compressed.write(b"\n")


if __name__ == "__main__":
    main()
