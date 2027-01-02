"""Compare PLO4 target times only for complete, matched seed pairs."""
import argparse
import json
import math
from pathlib import Path
import statistics

from . import plo4_time_to_target as probe


def number(value):
    return type(value) in (int, float) and math.isfinite(value) and value >= 0


def identity(run, spot):
    game = run.get("game_identity") or {}
    if not isinstance(game, dict):
        return None
    fields = ("game", "board", "pot", "stack", "bet_size", "big_blind", "first_to_act", "combos")
    hashes = game.get("range_hashes")
    if (any(game.get(k) is None for k in fields) or not isinstance(hashes, list) or len(hashes) != 2
            or any(not isinstance(h, str) or not h.startswith("sha256:") or len(h) != 71
                   or any(c not in "0123456789abcdef" for c in h[7:]) for h in hashes)
            or hashes != run.get("range_hashes") or game["game"] != probe.GAME
            or game["first_to_act"] != probe.FIRST_TO_ACT or game["board"] != spot["board"]
            or game["pot"] != spot["pot"] or game["stack"] != spot["stack"]
            or game["bet_size"] != spot["bet_size"] or game["big_blind"] != probe.BIG_BLIND):
        return None
    settings = tuple(run.get(k) for k in ("precision", "solver_precision", "cpu_threads", "range_mode"))
    if any(v is None for v in settings):
        return None
    return game, settings, run.get("precision_error_budget")


def hit(run, target):
    if run.get("br_mode") != "exact" or run.get("guarantee") != "nash":
        return "unverified", None
    rows = run.get("checkpoints")
    if not rows:
        return "unverified", None
    game = run.get("game_identity") or {}
    blind, pot = game.get("big_blind"), game.get("pot")
    if not number(blind) or not number(pot) or not blind or not pot:
        return "unverified", None
    previous_iteration = previous_solve = previous_elapsed = 0
    br_total = 0
    first = None
    for row in rows:
        iteration = row.get("iteration")
        solve, elapsed, br, quality = (row.get(k) for k in
                                       ("solve_seconds", "elapsed_seconds", "br_seconds", "exploitability_mbb_per_game"))
        if (type(iteration) is not int or iteration <= previous_iteration or
                not all(number(v) for v in (solve, elapsed, br, quality)) or
                solve < previous_solve or elapsed < previous_elapsed):
            return "unverified", None
        nash, gaps = row.get("nash_conv"), row.get("br_gap")
        if (not number(nash) or not isinstance(gaps, list) or len(gaps) != 2 or
                not all(type(g) in (int, float) and math.isfinite(g) and g >= -1e-9 for g in gaps) or
                not math.isclose(sum(gaps), nash, rel_tol=1e-9, abs_tol=1e-8) or
                not math.isclose(quality, nash * 500. / blind, rel_tol=1e-9, abs_tol=1e-8)):
            return "unverified", None
        if "exploitability_pct_of_pot" in row:
            pct = row["exploitability_pct_of_pot"]
            if not number(pct) or not math.isclose(pct, quality * blind / (10. * pot),
                                                   rel_tol=1e-9, abs_tol=1e-8):
                return "unverified", None
        br_total += br
        if first is None and quality <= target:
            first = {"iteration": iteration, "solve_seconds": solve, "elapsed_seconds": elapsed,
                     "br_seconds": br_total, "lower_iteration": previous_iteration or None}
        previous_iteration, previous_solve, previous_elapsed = iteration, solve, elapsed
    return ("reached", first) if first else ("censored", None)


def compare(runs, spots, methods, seeds, baseline):
    if (not spots or not methods or not seeds or baseline not in methods or
            any(len(set(values)) != len(values) for values in (spots, methods, seeds))):
        raise ValueError("declare unique spots, methods and seeds including the baseline")
    index = {}
    for run in runs:
        key = (run["spot"], run["method"], run["seed"])
        if key in index:
            raise ValueError("duplicate run")
        index[key] = run
    results = []
    for spot_id in spots:
        spot = probe.spot_by_id(spot_id)
        for method in methods:
            if method == baseline:
                continue
            for pct in probe.POT_TARGETS_PCT:
                target = pct / 100 * spot["pot"] / probe.BIG_BLIND * 1000
                pairs = []
                for seed in seeds:
                    a, b = (index.get((spot_id, m, seed)) for m in (baseline, method))
                    pair = {"seed": seed}
                    if a is None or b is None:
                        pair["status"] = "missing_run"
                    elif identity(a, spot) is None or identity(a, spot) != identity(b, spot):
                        pair["status"] = "incomparable_game_or_settings"
                    else:
                        sa, ha = hit(a, target)
                        sb, hb = hit(b, target)
                        pair.update({"baseline_status": sa, "candidate_status": sb,
                                     "baseline_hit": ha, "candidate_hit": hb})
                        pair["status"] = "matched" if sa == sb == "reached" else "target_not_verified_or_reached"
                    pairs.append(pair)
                complete = all(p["status"] == "matched" for p in pairs)
                ratios = {}
                for metric in ("solve_seconds", "elapsed_seconds"):
                    values = ([p["baseline_hit"][metric] / p["candidate_hit"][metric] for p in pairs]
                              if complete and all(p["candidate_hit"][metric] > 0 and
                                                  p["baseline_hit"][metric] > 0 for p in pairs) else [])
                    ratios[metric] = ({"median": statistics.median(values), "min": min(values),
                                       "max": max(values)} if values else None)
                results.append({"spot": spot_id, "method": method, "baseline": baseline,
                                "target_pct_pot": pct, "target_mbb": target,
                                "all_seeds_matched": complete, "paired_speedups": ratios, "pairs": pairs})
    return {"scope": "Exact BR on the declared finite game; first observed checkpoints, no interpolation.",
            "comparisons": results}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path)
    parser.add_argument("--spots", nargs="+", required=True)
    parser.add_argument("--methods", nargs="+", required=True)
    parser.add_argument("--seeds", type=int, nargs="+", required=True)
    parser.add_argument("--baseline", required=True)
    args = parser.parse_args()
    report = json.loads(args.report.read_text())
    if report.get("campaign_mode") != "fixed-horizon":
        parser.error("a fixed-horizon report with checkpoints is required")
    print(json.dumps(compare(report["runs"], args.spots, args.methods, args.seeds, args.baseline),
                     indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
