"""Audit paired certified Delta-Sweep wall times from a v3 campaign."""
import argparse
import hashlib
import json
import math
import statistics
from pathlib import Path


def positive(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


def nonnegative(value):
    return type(value) in (float, int) and math.isfinite(value) and value >= 0


def summary(values):
    if not values:
        return None
    return {"median": statistics.median(values), "min": min(values), "max": max(values)}


def audit(report):
    if report.get("schema") != "pe-plo4-delta-time-target/v3":
        raise ValueError("a certified v3 campaign is required")
    repeats, checkpoints = report["repeats"], report["checkpoints"]
    if (type(repeats) is not int or repeats < 1 or not isinstance(checkpoints, list)
            or not checkpoints or any(type(n) is not int or n < 1 for n in checkpoints)
            or sorted(set(checkpoints)) != checkpoints):
        raise ValueError("invalid campaign schedule")
    rows = []
    for case in report["cases"]:
        samples = case["samples"]
        if len(samples) != repeats:
            raise ValueError("incomplete repeats")
        for sample in samples:
            for lane in ("exact", "delta"):
                runs = sample[lane]
                if [r["iterations"] for r in runs] != checkpoints:
                    raise ValueError("checkpoint schedule differs")
                for run in runs:
                    if (not positive(run["solve_seconds"]) or not positive(run["process_seconds"])
                            or not nonnegative(run["best_response_seconds"])
                            or run["solve_seconds"] + run["best_response_seconds"] > run["process_seconds"] + 0.001
                            or not nonnegative(run["exploitability_mbb_per_game"])
                            or not nonnegative(run["solver_exploitability_mbb_per_game"])
                            or abs(run["exploitability_mbb_per_game"] - run["solver_exploitability_mbb_per_game"]) >
                            max(1e-6, run["exploitability_mbb_per_game"] * 1e-8)):
                        raise ValueError("invalid timing or inconsistent quality")
        for target in case["targets"]:
            threshold = target["target_mbb_per_game"]
            if not positive(threshold) or target["certified"] is not True or target["evaluator"] != "frozen_profile_plo4_certifier":
                raise ValueError("uncertified target")
            hits = {}
            for lane in ("exact", "delta"):
                hits[lane] = [next((r for r in sample[lane]
                                   if r["exploitability_mbb_per_game"] <= threshold), None)
                              for sample in samples]
                if hits[lane] != target[lane]["hits"] or sum(h is not None for h in hits[lane]) != target[lane]["reached"]:
                    raise ValueError("cached target hits disagree with checkpoints")
            ratios, censored = {k: [] for k in ("solve", "solve_plus_br", "process")}, 0
            for exact, delta in zip(hits["exact"], hits["delta"]):
                if exact is None or delta is None:
                    censored += 1
                    continue
                for label, fields in (("solve", ("solve_seconds",)),
                                      ("solve_plus_br", ("solve_seconds", "best_response_seconds")),
                                      ("process", ("process_seconds",))):
                    ratios[label].append(sum(exact[k] for k in fields) / sum(delta[k] for k in fields))
            stats = {k: summary(v) for k, v in ratios.items()}
            rows.append({"preset": case["preset"], "combos": case["combos"], "board": case["board"],
                         "target_mbb_per_game": threshold, "paired_hits": repeats - censored,
                         "censored_pairs": censored, "paired_speedups": stats,
                         "process_gate_passed": bool(not censored and stats["process"] and
                                                     stats["process"]["median"] >= 1.5)})
    return {"schema": "pe-plo4-delta-wall-time-audit/v1", "solver_sha256": report["solver_sha256"],
            "scope": "Paired exact/delta ratios at first measured certified target. Process includes startup, "
                     "solve, internal and frozen-profile BR and output. Solve plus BR omits other overhead. "
                     "Ratios above one favor delta; censored pairs are excluded from summaries.", "targets": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("campaign", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    raw = args.campaign.read_bytes()
    result = audit(json.loads(raw))
    result["campaign_sha256"] = hashlib.sha256(raw).hexdigest()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("x", encoding="utf-8") as output:
        json.dump(result, output, indent=2, allow_nan=False)
        output.write("\n")


if __name__ == "__main__":
    main()
