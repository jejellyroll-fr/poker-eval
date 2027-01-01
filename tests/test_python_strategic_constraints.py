#!/usr/bin/env python3
"""Exercise the #531 strategic constraint adapter through pypokereval v3."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import pypokereval

from research.strategic_constraints import solver_bridge
from research.strategic_constraints.constrained_equilibrium import (
    parse_campaign,
    run_campaign,
)

SIX_SEAT_FIXTURE = ROOT / (
    "research/strategic_constraints/fixtures/"
    "six_seat_nlhe_participation_v1.json"
)
NLHE_RIVER_FIXTURE = ROOT / (
    "research/strategic_constraints/fixtures/"
    "heads_up_nlhe_river_card_range_v1.json"
)


class CountingFrozenPort(solver_bridge.FrozenPolicySolverV3Port):
    def __init__(self, data, policy):
        super().__init__(data, policy)
        self.strategy_calls = 0
        self.arguments = set()

    def strategy(self, state, key, action, combos):
        self.strategy_calls += 1
        self.arguments.add((key, action, combos))
        return super().strategy(state, key, action, combos)


def check_fixture(path: Path, expected_players: int,
                  expected_infosets: int, expected_actions: int) -> None:
    campaign, _ = parse_campaign(path)
    exported = solver_bridge.export_solver_v3_port(campaign)
    assert exported["supported"] is True
    player_count = exported["player_count"]
    infoset_count = len(exported["infosets"])
    assert player_count == expected_players
    assert infoset_count == expected_infosets

    port = solver_bridge.CampaignSolverV3Port(campaign)
    solver = pypokereval.solver_v3_create(
        campaign["game"]["root"], port,
        players=player_count, combos=1, max_iterations=3,
        expected_infosets=infoset_count, expected_actions=expected_actions,
    )
    pypokereval.solver_v3_run(solver)
    progress = pypokereval.solver_v3_progress(solver)
    assert progress["complete"] == 1
    assert progress["iteration"] == 3
    for infoset in range(infoset_count):
        values = pypokereval.solver_v3_strategy(solver, infoset)
        assert values
        assert all(0.0 <= value <= 1.0 for value in values)
        assert abs(sum(values) - 1.0) < 1e-9

    report = run_campaign(path)
    frozen = CountingFrozenPort(
        campaign,
        solver_bridge.frozen_policy_from_report(
            campaign, report, "constrained_optimal"
        ),
    )
    frozen_solver = pypokereval.solver_v3_create(
        campaign["game"]["root"], frozen,
        players=player_count, combos=1, max_iterations=2,
        expected_infosets=infoset_count, expected_actions=expected_actions,
    )
    pypokereval.solver_v3_run(frozen_solver)
    frozen_progress = pypokereval.solver_v3_progress(frozen_solver)
    assert frozen_progress["complete"] == 1
    assert frozen.strategy_calls > 0
    assert {entry[2] for entry in frozen.arguments} == {1}


def main() -> int:
    check_fixture(SIX_SEAT_FIXTURE, 6, 11, 3)
    check_fixture(NLHE_RIVER_FIXTURE, 2, 4, 2)
    print("test_python_strategic_constraints: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
