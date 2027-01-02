"""Run and audit paired bounded PLO4 turn target measurements."""
import argparse
import gzip
import hashlib
import json
import math
import os
import platform
import re
import statistics
import subprocess  # nosec B404
import tempfile
import time
from pathlib import Path

from verify_native_turn_br import compare_report, evaluate

SPOTS = ("k9_certified_turn", "qj_wet_turn", "77_paired_turn")
METHODS = ("cfr", "cfr+", "dcfr")
SEEDS = (11, 23, 37)
HORIZONS = (100, 500, 1000)
TARGETS = (0.001, 0.0005, 0.0001)
EXPLOITABILITY_DEFINITION = ("Exploitability is the average of the two unilateral best-response "
                             "gaps, in chips: (BR_gap_0 + BR_gap_1) / 2. "
                             "NashConv is their sum. Targets compare this average to pot times fraction.")
FIXTURE = Path(__file__).resolve().parents[2] / "benchmarks/baseline/pe_plo4_time_to_target_turn_spots.json"
LEGACY_FIXTURE_SHA256 = "278eb0a70792d8a15e84c1f04eeb227e142178956d0651bcec2146f92a0a7c44"
LEGACY_SELECTED_SHA256 = "ba43df2b6c3691c8c5e01dc100603c301fdbddb928436af7f418fddc3b67169f"
FIXTURE_HASH_KIND = "selected-game-fields/v1"


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def spots():
    declared = {s["id"]: s for s in json.loads(FIXTURE.read_bytes())["spots"]}
    selected = [declared[name] for name in SPOTS]
    fields = [{k: game[k] for k in ("id", "board", "pot", "stack", "bet_size", "street")}
              for game in selected]
    return selected, sha(json.dumps(fields, sort_keys=True, separators=(",", ":")).encode())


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
    expected = {"algorithm": row["method"], "algorithm_ablation": "none", "seed": row["seed"],
                "board": game["board"], "pot": game["pot"], "stack": game["stack"],
                "bet_size": game["bet_size"], "combos": 64, "range_mode": "sampled",
                "precision": "f64", "solver_precision": "f32-strategy+f64-updates",
                "dcfr_schedule": "fixed", "dcfr_horizon": 1000, "cpu_threads": 1,
                "target_mbb": 0, "first_to_act": 1, "big_blind": 2, "game": "plo4"}
    if (any(report.get(key) != value for key, value in expected.items())
            or report.get("dcfr_params") != {"alpha": 1.5, "beta": 0, "gamma": 2, "iteration": row["horizon"]}
            or report.get("progress", {}).get("iteration") != row["horizon"]
            or report.get("progress", {}).get("complete") is not True
            or report.get("metrics", {}).get("br_mode") != "exact"):
        raise ValueError("native execution settings differ")
    timing = report.get("timing", {})
    values = [timing.get(k) for k in ("solve_seconds", "br_seconds", "elapsed_seconds")]
    values += [row.get("process_seconds")]
    if any(type(v) not in (int, float) or not math.isfinite(v) or v <= 0 for v in values):
        raise ValueError("invalid timing measurement")
    solve, br, elapsed, process = values
    tolerance = 0.001 + 1e-6 * elapsed
    if abs(solve + br - elapsed) > tolerance or elapsed > process + tolerance:
        raise ValueError("inconsistent timing measurement")
    result = evaluate(policy)
    result["native_br_gap_absolute_errors"] = compare_report(policy, report, result)
    return result


def verify_matched_ranges(records, games):
    """Check actual exported weights and masks as well as native hash labels."""
    for game in games:
        for seed in SEEDS:
            group = [r for r in records if r["spot"] == game["id"] and r["seed"] == seed]
            identities = set()
            for row in group:
                ranges = row["policy"]["ranges"]
                contents = []
                for seat in ranges:
                    combos = [(int(c["cards_mask"], 16), c["weight"]) for c in seat["combos"]]
                    if (len({mask for mask, _ in combos}) != len(combos)
                            or any(type(w) not in (int, float) or not math.isfinite(w) or w < 0
                                   for _, w in combos)):
                        raise ValueError("invalid exported range")
                    contents.append(tuple(sorted(combos)))
                identities.add((tuple(row["native_report"]["range_hashes"]), tuple(contents)))
            if len(identities) != 1:
                raise ValueError("unmatched ranges")


def audit(campaign):
    games, fixture_hash = spots()
    kind = campaign.get("fixture_hash_kind")
    matches = (campaign["fixture_sha256"] == fixture_hash if kind == FIXTURE_HASH_KIND else
               kind is None and campaign["fixture_sha256"] == LEGACY_FIXTURE_SHA256
               and fixture_hash == LEGACY_SELECTED_SHA256)
    if campaign["schema"] != "pe-plo4-turn-certified-frontier/v1" or not matches:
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
    verify_matched_ranges(campaign["records"], games)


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
                def distribution(values):
                    values = [v for v in values if v is not None]
                    return {"count": len(values), "median": median(values),
                            "min": min(values) if values else None,
                            "max": max(values) if values else None,
                            "spread": max(values) - min(values) if values else None}
                rss = [r["native_report"].get("peak_rss_bytes") for r in rows]
                resources.append({
                    "spot": spot, "method": method, "horizon": horizon, "runs": len(rows),
                    "median_native_br_seconds": median([r["native_report"]["timing"]["br_seconds"] for r in rows]),
                    "median_process_seconds": median([r["process_seconds"] for r in rows]),
                    "median_oracle_seconds": median([r["oracle_seconds"] for r in rows]),
                    "max_peak_rss_bytes": max((v for v in rss if v is not None), default=None),
                    "max_storage_bytes": max((r["native_report"]["metrics"]["storage_bytes"] for r in rows), default=0),
                    "distributions": {
                        "native_br_seconds": distribution([r["native_report"]["timing"]["br_seconds"] for r in rows]),
                        "process_seconds": distribution([r["process_seconds"] for r in rows]),
                        "oracle_seconds": distribution([r["oracle_seconds"] for r in rows]),
                        "peak_rss_bytes": distribution(rss),
                        **{field: distribution([r["native_report"]["metrics"][field] for r in rows])
                           for field in ("storage_bytes", "terminal_value_batches", "terminal_showdown_batches", "infosets")},
                    },
                    "stopping_reasons": {reason: sum(
                        ("target" if r["native_report"]["progress"]["target_reached"] else "iteration_limit") == reason
                        for r in rows) for reason in ("target", "iteration_limit")},
                })
    return {"schema": "pe-plo4-turn-certified-frontier-summary/v2", "groups": groups, "resources": resources}


def paired_cost_summary(targets, records):
    """Compare process and offline certification costs at each observed target."""
    indexed = {}
    for row in records:
        key = (row["spot"], row["seed"], row["method"], row["horizon"])
        if key in indexed:
            raise ValueError("duplicate cost record")
        indexed[key] = row
        for field in ("process_seconds", "oracle_seconds"):
            value = row.get(field)
            if type(value) not in (int, float) or not math.isfinite(value) or value <= 0:
                raise ValueError("invalid cost measurement")
    groups = []
    for spot in SPOTS:
        for fraction in TARGETS:
            rows = [r for r in targets if r["spot"] == spot and r["pot_fraction"] == fraction]
            methods = {}
            for method in METHODS[1:]:
                pairs = []
                for row in rows:
                    hits = [row["methods"][m] for m in ("cfr", method)]
                    if any(h["status"] != "reached" for h in hits):
                        continue
                    try:
                        ref, alt = [indexed[spot, row["seed"], m, h["first_observed_horizon"]]
                                    for m, h in zip(("cfr", method), hits)]
                    except KeyError as exc:
                        raise ValueError("missing matched cost record") from exc
                    pairs.append({"seed": row["seed"], "process_speedup": ref["process_seconds"] / alt["process_seconds"],
                                  "process_plus_oracle_speedup": (ref["process_seconds"] + ref["oracle_seconds"]) /
                                                                 (alt["process_seconds"] + alt["oracle_seconds"])})
                def stats(field):
                    values = [p[field] for p in pairs]
                    return {"median": statistics.median(values) if values else None,
                            "min": min(values) if values else None, "max": max(values) if values else None}
                methods[method] = {"matched": len(pairs), "censored": len(rows) - len(pairs),
                                   "process": stats("process_speedup"),
                                   "process_plus_oracle": stats("process_plus_oracle_speedup"), "pairs": pairs}
            groups.append({"spot": spot, "pot_fraction": fraction, "methods_vs_cfr": methods})
    return {"schema": "pe-plo4-turn-paired-cost-summary/v1", "groups": groups,
            "scope": "First observed target per method and seed. Process includes native work and export. "
                     "Oracle times are offline and share caches, so process plus oracle is an observed "
                     "cost, not a cold independent runtime estimate. Ratios above one favor the method."}


def run(binary, output, source_commit=None, cpu_model=None):
    if output.exists():
        raise FileExistsError(f"output already exists: {output}")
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
    verify_matched_ranges(records, games)
    campaign = {"schema": "pe-plo4-turn-certified-frontier/v1", "fixture_sha256": fixture_hash,
                "fixture_hash_kind": FIXTURE_HASH_KIND,
                "binary_sha256": binary_hash, "platform": platform.platform(),
                "environment": {"machine": platform.machine(), "python": platform.python_version(),
                                "logical_cpus": os.cpu_count(), "cpu_model": cpu_model,
                                "operator_supplied_build_source_commit": source_commit},
                "config": {"combos": 64, "seeds": SEEDS, "horizons": HORIZONS, "methods": METHODS},
                "records": records, "targets": summarize(records, games, SEEDS, HORIZONS),
                "scope": EXPLOITABILITY_DEFINITION + " "
                         "Fixed-bet turn with sampled private ranges and exact river enumeration. "
                         "Fresh solves at each horizon. Solve speedups use native solve seconds only, "
                         "with quality checked by independent offline BR. Oracle timings share caches."}
    # Publish only a complete archive, without replacing an existing path.
    with tempfile.NamedTemporaryFile(dir=output.parent, delete=False) as temporary:
        path = Path(temporary.name)
    try:
        with gzip.open(path, "wt", encoding="utf-8") as f:
            json.dump(campaign, f, sort_keys=True, allow_nan=False)
        os.link(path, output)
    finally:
        path.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--audit", action="store_true")
    parser.add_argument("--summary", action="store_true", help="print the aggregate of an existing campaign")
    parser.add_argument("--cost-summary", action="store_true", help="print paired process and oracle cost ratios")
    parser.add_argument("--source-commit", help="operator-supplied full source revision used to build the binary")
    parser.add_argument("--cpu-model", help="operator-supplied CPU model")
    args = parser.parse_args()
    if args.source_commit and not re.fullmatch(r"[0-9a-f]{40}", args.source_commit):
        parser.error("--source-commit must be a full lowercase Git revision")
    if args.audit or args.summary or args.cost_summary:
        raw = args.output.read_bytes()
        campaign = json.loads(gzip.decompress(raw))
        if args.audit:
            audit(campaign)
        if args.summary:
            print(json.dumps(aggregate(campaign["targets"], campaign["records"]), indent=2, sort_keys=True))
        if args.cost_summary:
            costs = paired_cost_summary(campaign["targets"], campaign["records"])
            costs["campaign_sha256"] = sha(raw)
            print(json.dumps(costs, indent=2, sort_keys=True))
    elif args.binary:
        run(args.binary.resolve(), args.output, args.source_commit, args.cpu_model)
    else:
        parser.error("--binary is required for a new campaign")


if __name__ == "__main__":
    main()
