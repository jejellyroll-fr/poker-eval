"""Compare exact and sampled future-game values across declared horizons."""
import argparse
import hashlib
import json
import math
from pathlib import Path
import platform
import subprocess  # nosec B404

from . import component_oracle

FIXTURES = Path(__file__).with_name("horizon_fixtures.json")
MAX_HANDS = 8


def csv(values):
    return ",".join(map(str, values))


def command(binary, scenario, horizon, samples, seed, max_nodes):
    if type(horizon) is not int or not 0 <= horizon <= MAX_HANDS:
        raise ValueError("invalid horizon")
    if len(scenario["small_blinds"]) < horizon or len(scenario["big_blinds"]) < horizon or len(scenario["antes"]) < horizon:
        raise ValueError("incomplete blind schedule")
    args = [str(binary), "--stacks", csv(scenario["stacks"]), "--payouts", csv(scenario["payouts"]),
            "--mode", scenario["mode"], "--policy", scenario["policy"], "--button", str(scenario["button"]),
            "--hands", str(horizon), "--samples", str(samples), "--seed", str(seed),
            "--max-nodes", str(max_nodes)]
    if scenario["policy"] == "relative":
        args += ["--weights", csv(scenario["weights"])]
    elif scenario["policy"] != "stack":
        raise ValueError("unsupported policy")
    if scenario["mode"] != "none":
        args += ["--bounties", csv(scenario["bounties"])]
    if scenario["mode"] == "progressive":
        args += ["--cash-fraction", str(scenario["cash_fraction"])]
    if horizon:
        for option, field in (("--small-blinds", "small_blinds"), ("--big-blinds", "big_blinds"), ("--antes", "antes")):
            args += [option, csv(scenario[field][:horizon])]
    return args


def evaluate(binary, scenario, horizon, samples, seed, max_nodes):
    binary = binary.resolve(strict=True)
    if not binary.is_file():
        raise ValueError("the explicitly supplied evaluator must be a file")
    args = command(binary, scenario, horizon, samples, seed, max_nodes)
    # The caller selects the local evaluator. Options are separate argv entries
    # and no shell interprets any fixture values.
    result = subprocess.run(args, shell=False, capture_output=True, text=True, timeout=120, check=False)  # nosec B603  # nosemgrep
    if result.returncode:
        raise RuntimeError(f"{scenario['id']} horizon {horizon}: {result.stderr.strip()}")
    report = json.loads(result.stdout)
    expected_seed = seed if samples else 0
    policy = "stack-weight" if scenario["policy"] == "stack" else "relative-winner-weight"
    if (report["schema"] != "pe-future-game/v1" or report["hands"] != horizon
            or report["samples"] != samples or report["seed"] != expected_seed
            or report["policy"] != "matched-big-blind/" + policy
            or len(report["players"]) != len(scenario["stacks"])
            or not 0 < report["nodes"] <= max_nodes):
        raise ValueError("unexpected future-game result")
    for row in report["players"]:
        if (not all(math.isfinite(row[k]) for k in ("prize_ev", "bounty_ev", "total_ev", "standard_error"))
                or row["standard_error"] < 0
                or (not samples and row["standard_error"] != 0)
                or not math.isclose(row["total_ev"], row["prize_ev"] + row["bounty_ev"], rel_tol=1e-12, abs_tol=1e-10)):
            raise ValueError("invalid per-seat result")
    return report


def run(binary, fixtures, samples=20000, seeds=(123, 456, 789), max_nodes=1000000):
    if (type(samples) is not int or not 2 <= samples < 2**64 or not seeds
            or any(type(seed) is not int or not 0 <= seed < 2**64 for seed in seeds)
            or len(set(seeds)) != len(seeds) or type(max_nodes) is not int or not 1 <= max_nodes < 2**64):
        raise ValueError("invalid simulation budget or seeds")
    document = json.loads(fixtures.read_text())
    if document["schema"] != "future-game-horizons/v1":
        raise ValueError("unsupported fixture schema")
    if not document["scenarios"] or len({s["id"] for s in document["scenarios"]}) != len(document["scenarios"]):
        raise ValueError("empty or duplicate scenarios")
    scenarios = []
    for scenario in document["scenarios"]:
        horizon_limit = len(scenario["big_blinds"])
        if not 0 <= horizon_limit <= MAX_HANDS:
            raise ValueError("unsupported fixture horizon")
        rows = []
        baseline = previous = None
        for horizon in range(horizon_limit + 1):
            exact = evaluate(binary, scenario, horizon, 0, 0, max_nodes)
            oracle = component_oracle.evaluate(scenario, horizon, max_nodes)
            for component in ("prize_ev", "bounty_ev"):
                for player, expected in zip(exact["players"], oracle[component], strict=True):
                    if not math.isclose(player[component], float(expected), rel_tol=1e-10, abs_tol=1e-10):
                        raise ArithmeticError(f"{scenario['id']} horizon {horizon}: {component} differs from oracle")
            values = [p["total_ev"] for p in exact["players"]]
            if baseline is None:
                baseline = values
            changes = [{"from_zero": v - b, "from_previous": v - p}
                       for v, b, p in zip(values, baseline, previous or baseline)]
            previous = values
            sampled = []
            for seed in seeds:
                mc = evaluate(binary, scenario, horizon, samples, seed, max_nodes)
                errors = []
                for p, ref in zip(mc["players"], exact["players"]):
                    difference = p["total_ev"] - ref["total_ev"]
                    se = p["standard_error"]
                    errors.append({"difference": difference,
                                   "prize_difference": p["prize_ev"] - ref["prize_ev"],
                                   "bounty_difference": p["bounty_ev"] - ref["bounty_ev"],
                                   "standard_errors": difference / se if se else None,
                                   "within_five_se": abs(difference) <= 5 * se + 1e-10})
                sampled.append({"result": mc, "comparison": errors})
            rows.append({"horizon": horizon, "exact": exact,
                         "component_oracle": {k: list(map(str, v)) if k.endswith("_ev") else v
                                              for k, v in oracle.items()},
                         "total_ev_changes": changes, "sampled": sampled})
        scenarios.append({"fixture": scenario, "horizons": rows})
    checks = [comparison["within_five_se"] for scenario in scenarios for row in scenario["horizons"]
              for sample in row["sampled"] for comparison in sample["comparison"]]
    return {"schema": "future-game-horizon-report/v2", "units": document["units"],
            "platform": platform.platform(), "binary_sha256": hashlib.sha256(binary.read_bytes()).hexdigest(),
            "runner_sha256": hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
            "fixture_sha256": hashlib.sha256(fixtures.read_bytes()).hexdigest(),
            "samples": samples, "seeds": seeds, "max_nodes_per_run": max_nodes,
            "five_se_checks": {"passed": sum(checks), "total": len(checks)},
            "scope": "rational component oracle and Monte Carlo total-EV path uncertainty; "
                     "component differences are descriptive, no equilibrium claim",
            "scenarios": scenarios}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", type=Path, required=True)
    parser.add_argument("--fixtures", type=Path, default=FIXTURES)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--samples", type=int, default=20000)
    parser.add_argument("--seeds", default="123,456,789")
    parser.add_argument("--max-nodes", type=int, default=1000000)
    args = parser.parse_args()
    seeds = tuple(map(int, args.seeds.split(",")))
    report = run(args.binary.resolve(strict=True), args.fixtures, args.samples, seeds, args.max_nodes)
    with args.output.open("x") as stream:
        json.dump(report, stream, indent=2, allow_nan=False)
        stream.write("\n")
    if report["five_se_checks"]["passed"] != report["five_se_checks"]["total"]:
        raise SystemExit("Some Monte Carlo comparisons exceeded five standard errors.")


if __name__ == "__main__":
    main()
