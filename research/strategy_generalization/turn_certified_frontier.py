"""Run and audit paired bounded PLO4 turn target measurements."""
import argparse
import gzip
import hashlib
import json
import os
import platform
import re
import statistics
import subprocess  # nosec B404
import time
from pathlib import Path

from verify_native_turn_br import compare_report, evaluate

SPOTS = ("k9_certified_turn", "qj_wet_turn", "77_paired_turn")
METHODS = ("cfr", "cfr+", "dcfr")
SEEDS = (11, 23, 37)
HORIZONS = (100, 500, 1000)
TARGETS = (0.001, 0.0005, 0.0001)
FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_plo4_time_to_target_turn_spots.json"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def spots():
    raw = FIXTURE.read_bytes()
    declared = {s["id"]: s for s in json.loads(raw)["spots"]}
    return [declared[name] for name in SPOTS], sha(raw)


def summarize(records, games, seeds, horizons):
    indexed = {}
    for row in records:
        key = (row["spot"], row["seed"], row["method"], row["horizon"])
        if key in indexed:
            raise ValueError("duplicate run")
        indexed[key] = row
    expected = {(g["id"], s, m, h) for g in games for s in seeds for m in METHODS for h in horizons}
    if set(indexed) != expected:
        raise ValueError("incomplete campaign coverage")
    targets = []
    for game in games:
        for seed in seeds:
            for fraction in TARGETS:
                hits = {}
                for method in METHODS:
                    rows = [indexed[game["id"], seed, method, h] for h in horizons]
                    hit = next((r for r in rows if r["oracle"]["exploitability"] <= game["pot"] * fraction), None)
                    hits[method] = {"status": "reached" if hit else "censored",
                                    "first_observed_horizon": hit["horizon"] if hit else None,
                                    "solve_seconds": hit["native_report"]["timing"]["solve_seconds"] if hit else None}
                ratios = {}
                for method in METHODS[1:]:
                    ref, alt = hits["cfr"], hits[method]
                    ratios[method] = (ref["solve_seconds"] / alt["solve_seconds"]
                                      if ref["status"] == alt["status"] == "reached"
                                      and alt["solve_seconds"] > 0 else None)
                targets.append({"spot": game["id"], "seed": seed, "pot_fraction": fraction,
                                "methods": hits, "solve_speedup_vs_cfr": ratios})
    return targets


def verify_record(row, game):
    policy, report = row["policy"], row["native_report"]
    if (policy["board"] != game["board"] or policy["pot"] != game["pot"]
            or policy["bet_size"] != game["bet_size"]
            or policy["stacks"] != [game["stack"]] * 2
            or policy["solver_seed"] != row["seed"] or policy["algorithm"] != row["method"]
            or policy["first_to_act"] != 1 or policy["big_blind"] != 2
            or any(len(r["combos"]) != 64 for r in policy["ranges"])
            or policy["solver_progress"]["iterations"] != row["horizon"]
            or policy["solver_progress"]["complete"] is not True):
        raise ValueError("policy workload differs")
    result = evaluate(policy)
    result["native_br_gap_absolute_errors"] = compare_report(policy, report, result)
    return result


def audit(campaign):
    games, fixture_hash = spots()
    if campaign["schema"] != "pe-plo4-turn-certified-frontier/v1" or campaign["fixture_sha256"] != fixture_hash:
        raise ValueError("campaign fixture identity differs")
    config = campaign["config"]
    if (config["combos"] != 64 or tuple(config["seeds"]) != SEEDS
            or tuple(config["horizons"]) != HORIZONS or tuple(config["methods"]) != METHODS):
        raise ValueError("campaign configuration differs")
    by_id = {g["id"]: g for g in games}
    for row in campaign["records"]:
        actual = verify_record(row, by_id[row["spot"]])
        if actual != row["oracle"]:
            raise ValueError("archived oracle differs")
    if summarize(campaign["records"], games, config["seeds"], config["horizons"]) != campaign["targets"]:
        raise ValueError("target summary differs")
    for game in games:
        for seed in SEEDS:
            group = [r for r in campaign["records"] if r["spot"] == game["id"] and r["seed"] == seed]
            if len({tuple(r["native_report"]["range_hashes"]) for r in group}) != 1:
                raise ValueError("unmatched ranges")


def aggregate(targets, records):
    """Summarize only matched reached targets, retaining censored counts."""
    groups = []
    for spot in SPOTS:
        for fraction in TARGETS:
            rows = [r for r in targets if r["spot"] == spot and r["pot_fraction"] == fraction]
            methods = {}
            for method in METHODS:
                reached = [r["methods"][method]["solve_seconds"] for r in rows
                           if r["methods"][method]["status"] == "reached"]
                methods[method] = {"reached": len(reached), "censored": len(rows) - len(reached),
                                   "median_solve_seconds": statistics.median(reached) if reached else None,
                                   "min_solve_seconds": min(reached) if reached else None,
                                   "max_solve_seconds": max(reached) if reached else None}
            ratios = {}
            for method in METHODS[1:]:
                values = [r["solve_speedup_vs_cfr"][method] for r in rows
                          if r["solve_speedup_vs_cfr"][method] is not None]
                ratios[method] = {"matched": len(values), "total": len(rows),
                                  "median": statistics.median(values) if values else None,
                                  "min": min(values) if values else None,
                                  "max": max(values) if values else None}
            groups.append({"spot": spot, "pot_fraction": fraction, "methods": methods,
                           "paired_solve_speedup_vs_cfr": ratios})
    resources = []
    for spot in SPOTS:
        for method in METHODS:
            for horizon in HORIZONS:
                rows = [r for r in records if (r["spot"], r["method"], r["horizon"]) ==
                        (spot, method, horizon)]
                def median(values):
                    return statistics.median(values) if values else None
                resources.append({
                    "spot": spot, "method": method, "horizon": horizon, "runs": len(rows),
                    "median_native_br_seconds": median([r["native_report"]["timing"]["br_seconds"] for r in rows]),
                    "median_process_seconds": median([r["process_seconds"] for r in rows]),
                    "median_oracle_seconds": median([r["oracle_seconds"] for r in rows]),
                    "max_peak_rss_bytes": max((r["native_report"]["peak_rss_bytes"] or 0 for r in rows), default=0),
                    "max_storage_bytes": max((r["native_report"]["metrics"]["storage_bytes"] for r in rows), default=0),
                })
    return {"schema": "pe-plo4-turn-certified-frontier-summary/v1", "groups": groups, "resources": resources}


def run(binary, output, source_commit=None, cpu_model=None):
    games, fixture_hash = spots()
    binary_hash = sha(binary.read_bytes())
    records = []
    import tempfile
    with tempfile.TemporaryDirectory() as temp:
        policy_path, report_path = Path(temp) / "policy.json", Path(temp) / "report.json"
        for game in games:
            for seed in SEEDS:
                for method in METHODS:
                    for horizon in HORIZONS:
                        command = [str(binary), "--board", game["board"], "--pot", str(game["pot"]),
                                   "--stack", str(game["stack"]), "--bet-size", str(game["bet_size"]),
                                   "--combos", "64", "--seed", str(seed), "--algorithm", method,
                                   "--iterations", str(horizon), "--exploitability-interval", str(horizon),
                                   "--turn-policy-export", str(policy_path), "--output", str(report_path)]
                        policy_path.unlink(missing_ok=True)
                        report_path.unlink(missing_ok=True)
                        tick = time.perf_counter()
                        subprocess.run(command, check=True, timeout=300, capture_output=True, text=True)  # nosec B603  # nosemgrep
                        process_seconds = time.perf_counter() - tick
                        row = {"spot": game["id"], "seed": seed, "method": method, "horizon": horizon,
                               "policy": json.loads(policy_path.read_text()),
                               "native_report": json.loads(report_path.read_text()),
                               "process_seconds": process_seconds}
                        tick = time.perf_counter()
                        row["oracle"] = verify_record(row, game)
                        row["oracle_seconds"] = time.perf_counter() - tick
                        records.append(row)
                        print(game["id"], seed, method, horizon, flush=True)
    if sha(binary.read_bytes()) != binary_hash:
        raise ValueError("binary changed during campaign")
    # Range identities must match across methods and horizons for each seed.
    for game in games:
        for seed in SEEDS:
            group = [r for r in records if r["spot"] == game["id"] and r["seed"] == seed]
            if len({tuple(r["native_report"]["range_hashes"]) for r in group}) != 1:
                raise ValueError("unmatched ranges")
    campaign = {"schema": "pe-plo4-turn-certified-frontier/v1", "fixture_sha256": fixture_hash,
                "binary_sha256": binary_hash, "platform": platform.platform(),
                "environment": {"machine": platform.machine(), "python": platform.python_version(),
                                "logical_cpus": os.cpu_count(), "cpu_model": cpu_model,
                                "operator_supplied_build_source_commit": source_commit},
                "config": {"combos": 64, "seeds": SEEDS, "horizons": HORIZONS, "methods": METHODS},
                "records": records, "targets": summarize(records, games, SEEDS, HORIZONS),
                "scope": "Fixed-bet turn with sampled private ranges and exact river enumeration. "
                         "Fresh solves at each horizon. Solve speedups use native solve seconds only, "
                         "with quality checked by independent offline BR. Oracle timings share caches."}
    with gzip.open(output, "xt", encoding="utf-8") as f:
        json.dump(campaign, f, sort_keys=True, allow_nan=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--summary", action="store_true", help="print the aggregate of an existing campaign")
    parser.add_argument("--source-commit", help="operator-supplied full source revision used to build the binary")
    parser.add_argument("--cpu-model", help="operator-supplied CPU model")
    args = parser.parse_args()
    if args.source_commit and not re.fullmatch(r"[0-9a-f]{40}", args.source_commit):
        parser.error("--source-commit must be a full lowercase Git revision")
    if args.audit or args.summary:
        with gzip.open(args.output, "rt", encoding="utf-8") as f:
            campaign = json.load(f)
        if args.audit:
            audit(campaign)
        if args.summary:
            print(json.dumps(aggregate(campaign["targets"], campaign["records"]), indent=2, sort_keys=True))
    elif args.binary:
        run(args.binary.resolve(), args.output, args.source_commit, args.cpu_model)
    else:
        parser.error("--binary is required for a new campaign")


if __name__ == "__main__":
    main()
