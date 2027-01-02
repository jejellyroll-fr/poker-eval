#!/usr/bin/env python3
"""Recompute certificates for archived native/neural PLO4 comparisons."""

import argparse
import hashlib
import json
import math
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "research/sequence_form"))
from plo_game import WeightedPloSubgame
from plo_reference import load_weighted_plo_fixture
from research.discounted_deep_cfr.compare_native_neural_plo4 import (
    checked_point, memory_from_report, solver_seconds, validate_resources)
from research.strategy_interop.verify_neural_policies import verify


def audit(fixture_path, directory):
    fixture = load_weighted_plo_fixture(fixture_path)
    if fixture["hole_card_count"] != 4:
        raise ValueError("requires PLO4")
    scenario = next(s for s in fixture["scenarios"] if s["street"] == "river")
    game = WeightedPloSubgame(scenario["board_cards"], scenario["outcomes"])
    summary = json.loads((directory / "summary.json").read_text())
    if (summary["schema"] not in ("native-neural-plo4-comparison/v1", "native-neural-plo4-comparison/v2")
            or summary["fixture_sha256"] != fixture["fixture_sha256"]):
        raise ValueError("summary fixture or schema differs")
    checked = 0
    schedules = []
    for kind in ("native", "neural"):
        points = summary["runs"][kind]
        schedule = [p["iteration"] for p in points]
        if not schedule or schedule != sorted(set(schedule)):
            raise ValueError("invalid checkpoint schedule")
        schedules.append(schedule)
        for point in points:
            iteration = point["iteration"]
            folder = directory / f"{kind}-{iteration}"
            report, source = checked_point(folder, fixture["fixture_sha256"], iteration)
            if hashlib.sha256((folder / "report.json").read_bytes()).hexdigest() != point["report_sha256"]:
                raise ValueError("report hash differs")
            if source["policy_sha256"] != point["policy_sha256"]:
                raise ValueError("summary policy hash differs")
            if kind == "native" and report["binary_sha256"] != summary["native_binary_sha256"]:
                raise ValueError("native binary hash differs")
            if kind == "native" and report["build_identity"] != summary["native_build_identity"]:
                raise ValueError("native build identity differs")
            if kind == "neural" and (report["variant"] != summary["neural_variant"]
                    or report["baseline"] != summary["neural_baseline"]
                    or report["seed"] != summary["seed"]
                    or report["config"]["traversals"] != summary["traversals_per_player_per_iteration"]
                    or report["config"]["iterations"] != iteration):
                raise ValueError("neural configuration differs")
            if not math.isfinite(point["process_wall_seconds"]) or point["process_wall_seconds"] <= 0:
                raise ValueError("invalid process wall time")
            if point["memory"] != memory_from_report(kind, report):
                raise ValueError("summary memory differs")
            validate_resources(kind, report, source, point["process_wall_seconds"])
            if summary["schema"].endswith("/v2") and point["solver_verification_seconds"] != solver_seconds(kind, source):
                raise ValueError("solver timing differs")
            if summary["schema"].endswith("/v2") and kind == "neural":
                target = source["pot_normalized_exploitability"]
                for threshold in summary["targets"][kind]:
                    row = report["targets"].get(threshold)
                    expected_status = "reached" if target <= float(threshold) else "censored"
                    if row is None or row["status"] != expected_status:
                        raise ValueError("neural target accounting differs")
            policy = json.loads((folder / f"policy-{iteration}.json").read_bytes())
            result = verify(game, policy)
            quality = result["sequence_form_exploitability"] / 2
            for field in ("sequence_form_exploitability", "openspiel_exploitability", "profile_value_player_0",
                          "lp_agreement_tolerance"):
                value = source["independent_check"][field]
                if not math.isfinite(value) or abs(value - result[field]) > 1e-6:
                    raise ValueError("independent certificate differs")
            if source["independent_check"]["nodes"] != result["nodes"] or source["independent_check"]["information_states"] != result["information_states"]:
                raise ValueError("certificate metadata differs")
            recorded_quality = source["native_exploitability_chips"] if kind == "native" else source["exploitability"]
            if not math.isfinite(recorded_quality) or abs(recorded_quality - 2 * quality) > 1e-6:
                raise ValueError("source exploitability differs")
            if (not math.isfinite(point["pot_normalized_exploitability"])
                    or abs(quality - point["pot_normalized_exploitability"]) > 1e-6
                    or abs(quality - source["pot_normalized_exploitability"]) > 1e-6):
                raise ValueError("recomputed exploitability differs")
            checked += 1
        for target, recorded in summary["targets"][kind].items():
            threshold = float(target)
            if not math.isfinite(threshold) or threshold <= 0:
                raise ValueError("invalid target")
            hit = next((p for p in points if p["pot_normalized_exploitability"] <= threshold), None)
            expected = {"status": "reached" if hit else "censored",
                        "first_observed_budget": hit["iteration"] if hit else None,
                        "process_wall_seconds": hit["process_wall_seconds"] if hit else None}
            if summary["schema"].endswith("/v2"):
                expected["solver_verification_seconds"] = hit["solver_verification_seconds"] if hit else None
            if recorded != expected:
                raise ValueError("target accounting differs")
    if schedules[0] != schedules[1]:
        raise ValueError("native and neural checkpoint schedules differ")
    return {"verified_policies": checked, "fixture_sha256": fixture["fixture_sha256"]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", type=Path, required=True)
    parser.add_argument("--results", type=Path, required=True)
    args = parser.parse_args()
    print(json.dumps(audit(args.fixture, args.results), sort_keys=True))


if __name__ == "__main__":
    main()
