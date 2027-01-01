#!/usr/bin/env python3
"""Exercise the bounded root-impact adapter and its domain CLI boundary."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from research.population_calibration.root_impact_campaign import CampaignError, run_campaign


def exact_hand_conditioned_root_delta(
    weights: list[float],
    baseline_continue: list[float],
    candidate_continue: list[float],
    fold_ev: list[float],
    continue_ev: list[float],
    opportunity_mass: float,
) -> float:
    """Independent exact finite-hand oracle; no frequency-gap proxy is used."""
    return opportunity_mass * sum(
        weight * (candidate - baseline) * (continue_value - fold_value)
        for weight, baseline, candidate, fold_value, continue_value in zip(
            weights, baseline_continue, candidate_continue, fold_ev, continue_ev,
        )
    )


def check_frequency_gap_can_misrank_economic_impact() -> None:
    equal_weights = [0.25] * 4
    no_continuation = [0.0] * 4

    # Decision A has the largest frequency gap but a small exact payoff delta.
    large_gap = [0.9, 0.9, 0.9, 0.9]
    large_gap_delta = exact_hand_conditioned_root_delta(
        equal_weights, [0.1] * 4, large_gap, [0.0] * 4, [0.1] * 4, 10.0,
    )
    # Decision B has a smaller frequency gap but greater opportunity and EV.
    smaller_gap = [0.3, 0.3, 0.3, 0.3]
    smaller_gap_delta = exact_hand_conditioned_root_delta(
        equal_weights, [0.1] * 4, smaller_gap, [0.0] * 4, [1.0] * 4, 100.0,
    )
    assert abs((0.9 - 0.1) - (0.5 - 0.3)) > 1e-12
    assert abs(large_gap_delta - 0.8) < 1e-12
    assert abs(smaller_gap_delta - 20.0) < 1e-12
    assert smaller_gap_delta > large_gap_delta

    # Equal aggregate continuation frequency, different selected hands and EV.
    continue_high_value = [1.0, 1.0, 0.0, 0.0]
    continue_low_value = [0.0, 0.0, 1.0, 1.0]
    hand_ev = [4.0, 4.0, 0.2, 0.2]
    high_value_delta = exact_hand_conditioned_root_delta(
        equal_weights, no_continuation, continue_high_value, [0.0] * 4,
        hand_ev, 1.0,
    )
    low_value_delta = exact_hand_conditioned_root_delta(
        equal_weights, no_continuation, continue_low_value, [0.0] * 4,
        hand_ev, 1.0,
    )
    assert sum(continue_high_value) / 4 == sum(continue_low_value) / 4 == 0.5
    assert abs(high_value_delta - 2.0) < 1e-12
    assert abs(low_value_delta - 0.1) < 1e-12


def sha256(data: bytes) -> str:
    return "sha256:" + hashlib.sha256(data).hexdigest()


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit("usage: test_population_root_impact_campaign.py ROOT_IMPACT_EVALUATOR")
    check_frequency_gap_can_misrank_economic_impact()
    evaluator = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(prefix="pe-population-root-impact-test-") as temporary:
        root = Path(temporary)
        roles = ["decision_context", "population_observations", "baseline_policy",
                 "candidate_policy", "range_reach", "conditional_ev"]
        sources = []
        for index, role in enumerate(roles):
            evidence = root / f"{role}.json"
            evidence.write_bytes(json.dumps({"fixture": role}).encode("utf-8"))
            sources.append({"id": f"source-{index}", "role": role,
                            "path": evidence.name, "sha256": sha256(evidence.read_bytes())})
        campaign = {
            "schema": "pe-population-root-impact-campaign/v1",
            "campaign_id": "paired-root-impact-fixture",
            "context_sha256": "sha256:" + "1" * 64,
            "legal_actions_sha256": "sha256:" + "2" * 64,
            "uncertainty_multiplier": 1.0,
            "actions": ["check", "bet"],
            "baseline_policy": {"check": 0.5, "bet": 0.5},
            "candidate_policy": {"check": 0.0, "bet": 1.0},
            "sources": sources,
            "scenarios": [
                {"model_sha256": "sha256:" + "3" * 64, "weight": 0.5,
                 "model_split": "in_domain",
                 "action_ev": {"check": -1.0, "bet": 2.0},
                 "standard_errors": {"check": 0.1, "bet": 0.2},
                 "baseline_root_reach": 0.5, "candidate_root_reach": 0.4,
                 "opportunity_mass": 10.0, "source_ids": ["source-0", "source-1",
                     "source-2", "source-3", "source-4", "source-5"]},
                {"model_sha256": "sha256:" + "4" * 64, "weight": 0.5,
                 "model_split": "misspecified",
                 "action_ev": {"check": -2.0, "bet": -4.0},
                 "baseline_root_reach": 0.8, "candidate_root_reach": 0.8,
                 "opportunity_mass": 5.0, "source_ids": ["source-0", "source-1",
                     "source-2", "source-3", "source-4", "source-5"]},
                {"model_sha256": "sha256:" + "5" * 64, "weight": 0.5,
                 "model_split": "held_out",
                 "action_ev": {"check": 0.0, "bet": 1.0},
                 "baseline_root_reach": 0.7, "candidate_root_reach": 0.7,
                 "opportunity_mass": 10.0, "source_ids": ["source-0", "source-1",
                     "source-2", "source-3", "source-4", "source-5"]},
            ],
        }
        campaign_path = root / "campaign.json"
        campaign_path.write_text(json.dumps(campaign), encoding="utf-8")
        report = run_campaign(campaign_path, evaluator)
        assert report["schema"] == "pe-population-root-impact-result/v1"
        assert report["scenario_count"] == 3
        assert report["campaign_id"] == campaign["campaign_id"]
        assert report["sources"][0]["sha256"] == campaign["sources"][0]["sha256"]
        assert abs(report["baseline"]["nominal_root_ev"] + 2.0) < 1e-12
        assert abs(report["candidate"]["nominal_root_ev"] + (1.0 / 3.0)) < 1e-12
        assert abs(report["nominal_delta_root_ev"] - (5.0 / 3.0)) < 1e-12
        assert abs(report["worst_case_delta_root_ev"] + 4.0) < 1e-12
        assert abs(report["baseline"]["root_opportunity_mass"] - (16.0 / 3.0)) < 1e-12
        assert abs(report["candidate"]["root_opportunity_mass"] - 5.0) < 1e-12
        assert report["scope"]["caller_supplied_values"] is True
        assert report["scope"]["global_strategy_improvement"] is False
        assert report["validation"]["model_splits"]["in_domain"]["scenario_count"] == 1
        misspecified = report["validation"]["model_splits"]["misspecified"]
        assert misspecified["scenario_count"] == 1
        assert abs(misspecified["worst_case_paired_delta_root_ev"] + 4.0) < 1e-12
        assert misspecified["negative_scenario_count"] == 1
        held_out = report["validation"]["model_splits"]["held_out"]
        assert held_out["scenario_count"] == 1
        assert abs(held_out["worst_case_paired_delta_root_ev"] - 3.5) < 1e-12
        assert held_out["negative_scenario_count"] == 0
        assert len(report["validation"]["negative_findings"]) == 1
        assert report["validation"]["negative_findings"][0]["model_split"] == "misspecified"

        invalid_campaign = json.loads(campaign_path.read_text(encoding="utf-8"))
        invalid_campaign["scenarios"][0]["model_split"] = []
        invalid_path = root / "invalid-model-split.json"
        invalid_path.write_text(json.dumps(invalid_campaign), encoding="utf-8")
        try:
            run_campaign(invalid_path, evaluator)
        except CampaignError as error:
            assert "model_split is unsupported" in str(error)
        else:
            raise AssertionError("incomplete model-split semantics must fail closed")

        evidence = root / campaign["sources"][0]["path"]
        evidence.write_bytes(b"mutated evidence")
        try:
            run_campaign(campaign_path, evaluator)
        except CampaignError as error:
            assert "digest mismatch" in str(error)
        else:
            raise AssertionError("mutated source evidence must be rejected")
    print("test_population_root_impact_campaign: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
