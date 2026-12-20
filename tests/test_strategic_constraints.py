#!/usr/bin/env python3
"""Exercise the reach-weighted strategic constraint research adapter (#531)."""

from __future__ import annotations

import copy
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from research.strategic_constraints.constrained_equilibrium import (
    CampaignError,
    run_campaign,
)

SCRIPT = ROOT / "research/strategic_constraints/constrained_equilibrium.py"
FIXTURE = ROOT / "research/strategic_constraints/fixtures/six_seat_nlhe_participation_v1.json"


def exact(entry: dict) -> Fraction:
    return Fraction(entry["exact"])


def terminal(players: list[str], hero: str, payoff: float) -> dict:
    payoffs = {player: 0.0 for player in players}
    payoffs[hero] = payoff
    return {"kind": "terminal", "payoffs": payoffs}


def constraint(event: dict | None = None, conditioning: dict | None = None,
               minimum: float | None = 0.4, maximum: float | None = None,
               actor: str = "hero", scope: str = "one_hand") -> dict:
    return {
        "schema": "pe-strategic-constraint/v1",
        "id": "vpip_bound",
        "actor": actor,
        "scope": scope,
        "event": event or {"kind": "voluntary_investment"},
        "conditioning": conditioning or {"kind": "decision_opportunity"},
        "units": "probability",
        "min": minimum,
        "max": maximum,
    }


def campaign(game: dict, constraints: list[dict], opponent_policy: dict | None = None,
             locks: list[dict] | None = None, **overrides) -> dict:
    data = {
        "schema": "pe-strategic-constraint-campaign/v1",
        "campaign_id": "strategic-constraint-fixture",
        "variant": "holdem",
        "optimizer": "hero",
        "game_id": "fixture_game",
        "utility_unit": "chips",
        "reach_provenance": "exact_finite_tree_enumeration",
        "game": game,
        "opponent_policy": opponent_policy or {},
        "locks": locks or [],
        "constraints": constraints,
    }
    data.update(overrides)
    return data


def small_game() -> dict:
    """Two reachable hero infosets: strong at 1/4 and weak at 3/4."""
    return {
        "players": ["hero", "villain"],
        "root": "root",
        "nodes": {
            "root": {
                "kind": "chance",
                "outcomes": [
                    {"id": "strong", "probability": 0.25, "child": "strong_node"},
                    {"id": "weak", "probability": 0.75, "child": "weak_node"},
                ],
            },
            "strong_node": {
                "kind": "decision",
                "player": "hero",
                "infoset": "strong",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "strong_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "strong_limp"},
                ],
            },
            "weak_node": {
                "kind": "decision",
                "player": "hero",
                "infoset": "weak",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "weak_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "weak_limp"},
                ],
            },
            "strong_fold": terminal(["hero", "villain"], "hero", 0.0),
            "strong_limp": terminal(["hero", "villain"], "hero", 4.0),
            "weak_fold": terminal(["hero", "villain"], "hero", 0.0),
            "weak_limp": terminal(["hero", "villain"], "hero", -2.0),
        },
    }


def write_campaign(tmp: Path, name: str, data: dict) -> Path:
    path = tmp / name
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return path


def check_small_oracle(tmp: Path) -> None:
    path = write_campaign(tmp, "small.json", campaign(small_game(), [constraint(minimum=0.4)]))
    report = run_campaign(path)
    assert report["status"] == "optimal"
    assert report["feasibility"] == "feasible"
    assert report["nash_certificate"] is False
    assert report["two_player_nash_claimed"] is False
    assert report["equilibrium_concept"] == (
        "single_actor_constrained_optimization_against_frozen_opponent_model"
    )
    assert report["oracle"]["behavioral_evaluation_matches_sequence_form"] is True
    assert report["scope"]["session_window_constraints_supported"] is False
    assert report["scope"]["hand_conditional_strategy_inferred_from_aggregate"] is False

    unconstrained = report["policies"]["unconstrained_br"]
    constrained = report["policies"]["constrained_optimal"]
    # Hand oracle: strong always limps. Unconstrained VPIP = 1/4, EV = 1.
    assert Fraction(unconstrained["utility_exact"]) == Fraction(1)
    assert unconstrained["utility_exact"] == "1/1"
    u_entry = unconstrained["constraints"][0]
    assert exact(u_entry["reach_weighted_probability"]) == Fraction(1, 4)
    assert exact(u_entry["constraint_residual"]) == Fraction(3, 20)
    assert u_entry["satisfied"] is False
    # 40% VPIP requires weak limp mass x with 1/4 + 3/4 x = 2/5 -> x = 1/5.
    # EV = 1 - (3/4)(1/5)(2) = 7/10. No hand-level unique policy is inferred.
    assert Fraction(constrained["utility_exact"]) == Fraction(7, 10)
    assert constrained["utility_exact"] == "7/10"
    c_entry = constrained["constraints"][0]
    assert exact(c_entry["reach_weighted_probability"]) == Fraction(2, 5)
    assert exact(c_entry["constraint_residual"]) == Fraction(0)
    assert c_entry["satisfied"] is True
    assert exact(c_entry["numerator"]) == Fraction(2, 5)
    assert exact(c_entry["denominator"]) == Fraction(1)
    # The unweighted mean of node frequencies would be (1 + 1/5)/2 = 3/5,
    # which is not the reach-weighted event probability 2/5.
    strong_policy = constrained["behavioral_policy"]["strong"]["exact_probabilities"]
    weak_policy = constrained["behavioral_policy"]["weak"]["exact_probabilities"]
    assert exact_text(strong_policy["limp"]) == Fraction(1)
    assert exact_text(weak_policy["limp"]) == Fraction(1, 5)
    assert exact_text(weak_policy["fold"]) == Fraction(4, 5)
    unweighted = (exact_text(strong_policy["limp"]) + exact_text(weak_policy["limp"])) / 2
    assert unweighted == Fraction(3, 5) != Fraction(2, 5)
    assert exact(report["constraint_diagnostics"]["utility_cost_of_constraints"]) == Fraction(3, 10)
    assert exact(report["constraint_diagnostics"]["unconstrained_utility_upper_bound"]) == Fraction(1)

    # The same reach-weighted constraint with an all-hands denominator is the
    # unconditional event probability, not a node-frequency average.
    all_hands = write_campaign(
        tmp, "small_all_hands.json",
        campaign(small_game(), [constraint(
            event={"kind": "action_taken", "actions": ["limp"]},
            conditioning={"kind": "all_hands"}, minimum=0.4,
        )]),
    )
    all_report = run_campaign(all_hands)
    assert exact(all_report["policies"]["constrained_optimal"]["constraints"][0]
                 ["reach_weighted_probability"]) == Fraction(2, 5)
    assert all_report["oracle"]["behavioral_evaluation_matches_sequence_form"] is True


def exact_text(text: str) -> Fraction:
    return Fraction(text)


def check_forced_posts_and_zero_reach(tmp: Path) -> None:
    # Forced posts are not voluntary investments and do not create a voluntary
    # decision opportunity on their own.
    forced_game = {
        "players": ["hero", "villain"],
        "root": "forced",
        "nodes": {
            "forced": {
                "kind": "forced", "player": "hero", "action": "post",
                "amount": 2.0, "child": "hero_node",
            },
            "hero_node": {
                "kind": "decision",
                "player": "hero",
                "infoset": "forced_hero",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "fold_term"},
                    {"id": "limp", "voluntary_investment": True, "child": "limp_term"},
                ],
            },
            "fold_term": terminal(["hero", "villain"], "hero", 0.0),
            "limp_term": terminal(["hero", "villain"], "hero", -1.0),
        },
    }
    path = write_campaign(tmp, "forced.json",
                          campaign(forced_game, [constraint(minimum=0.0)]))
    report = run_campaign(path)
    entry = report["policies"]["unconstrained_br"]["constraints"][0]
    assert exact(entry["reach_weighted_probability"]) == Fraction(0)
    assert exact(entry["denominator"]) == Fraction(1)
    assert exact(entry["numerator"]) == Fraction(0)
    assert report["policies"]["unconstrained_br"]["behavioral_policy"]["forced_hero"][
        "exact_probabilities"]["fold"] == "1/1"

    forced_only = {
        "players": ["hero", "villain"],
        "root": "forced",
        "nodes": {
            "forced": {
                "kind": "forced", "player": "hero", "action": "post",
                "amount": 2.0, "child": "term",
            },
            "term": terminal(["hero", "villain"], "hero", -2.0),
        },
    }
    forced_only_path = write_campaign(tmp, "forced_only.json",
                                      campaign(forced_only, [constraint(minimum=0.0)]))
    expect_reject(forced_only_path, "zero conditioning reach")

    # An opponent branch with zero probability makes the hero opportunity
    # unreachable: the aggregate conditioning reach is missing.
    zero_reach_game = {
        "players": ["hero", "villain"],
        "root": "villain_node",
        "nodes": {
            "villain_node": {
                "kind": "decision",
                "player": "villain",
                "infoset": "villain_root",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "villain_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "hero_node"},
                ],
            },
            "hero_node": {
                "kind": "decision",
                "player": "hero",
                "infoset": "hero_root",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "hero_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "hero_limp"},
                ],
            },
            "villain_fold": terminal(["hero", "villain"], "hero", 0.0),
            "hero_fold": terminal(["hero", "villain"], "hero", 0.0),
            "hero_limp": terminal(["hero", "villain"], "hero", 1.0),
        },
    }
    zero_reach_path = write_campaign(
        tmp, "zero_reach.json",
        campaign(zero_reach_game, [constraint(minimum=0.4)],
                 opponent_policy={"villain_root": {"fold": 1.0, "limp": 0.0}}),
    )
    expect_reject(zero_reach_path, "zero conditioning reach")

    # Policy-dependent zero conditioning reach is rejected explicitly.
    conditional_game = {
        "players": ["hero", "villain"],
        "root": "first",
        "nodes": {
            "first": {
                "kind": "decision",
                "player": "hero",
                "infoset": "first",
                "actions": [
                    {"id": "skip", "voluntary_investment": False, "child": "skip_term"},
                    {"id": "go", "voluntary_investment": False, "child": "second"},
                ],
            },
            "second": {
                "kind": "decision",
                "player": "hero",
                "infoset": "second",
                "actions": [
                    {"id": "fold", "voluntary_investment": False, "child": "second_fold"},
                    {"id": "limp", "voluntary_investment": True, "child": "second_limp"},
                ],
            },
            "skip_term": terminal(["hero", "villain"], "hero", 0.0),
            "second_fold": terminal(["hero", "villain"], "hero", 0.0),
            "second_limp": terminal(["hero", "villain"], "hero", -1.0),
        },
    }
    conditional_path = write_campaign(
        tmp, "conditional.json",
        campaign(conditional_game, [constraint(
            conditioning={"kind": "reached_infoset", "infoset": "second"}, minimum=0.5,
        )]),
    )
    expect_reject(conditional_path, "policy-dependent zero reach")


def expect_reject(path: Path, fragment: str) -> None:
    try:
        run_campaign(path)
    except CampaignError as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"campaign must fail closed with {fragment!r}")


def check_rejections(tmp: Path) -> None:
    base = campaign(small_game(), [constraint(minimum=0.4)])

    contradictory = copy.deepcopy(base)
    contradictory["constraints"][0]["min"] = 0.7
    contradictory["constraints"][0]["max"] = 0.3
    expect_reject(write_campaign(tmp, "contradictory_bounds.json", contradictory),
                  "contradictory")

    out_of_range = copy.deepcopy(base)
    out_of_range["constraints"][0]["min"] = 1.2
    expect_reject(write_campaign(tmp, "out_of_range.json", out_of_range),
                  "outside its supported range")

    # Valid bounds can still be infeasible under declared fixed locks.
    infeasible_locks = [
        {"infoset": "strong", "distribution": {"fold": 1.0, "limp": 0.0}},
        {"infoset": "weak", "distribution": {"fold": 1.0, "limp": 0.0}},
    ]
    infeasible = write_campaign(
        tmp, "infeasible.json",
        campaign(small_game(), [constraint(minimum=0.4)], locks=infeasible_locks),
    )
    report = run_campaign(infeasible)
    assert report["status"] == "infeasible"
    assert report["feasibility"] == "infeasible"
    assert report["reason"] and "infeasible" in report["reason"]
    assert report["policies"]["constrained_optimal"]["feasible"] is False
    assert report["policies"]["constrained_optimal"]["utility"] is None
    assert report["constraint_diagnostics"]["utility_cost_of_constraints"] is None
    locked_unconstrained = report["policies"]["unconstrained_br"]
    assert Fraction(locked_unconstrained["utility_exact"]) == Fraction(0)
    assert exact(locked_unconstrained["constraints"][0]["reach_weighted_probability"]) == Fraction(0)
    assert exact(report["constraint_diagnostics"]["per_constraint"][0]
                 ["unconstrained_constraint_residual"]) == Fraction(2, 5)
    assert report["nash_certificate"] is False

    contradictory_locks = [
        {"infoset": "weak", "distribution": {"fold": 0.5, "limp": 0.5}},
        {"infoset": "weak", "distribution": {"fold": 1.0, "limp": 0.0}},
    ]
    expect_reject(
        write_campaign(tmp, "contradictory_locks.json",
                       campaign(small_game(), [constraint(minimum=0.4)],
                                locks=contradictory_locks)),
        "contradictory locks",
    )

    unknown_lock = [{"infoset": "missing", "distribution": {"fold": 1.0}}]
    expect_reject(
        write_campaign(tmp, "unknown_lock.json",
                       campaign(small_game(), [constraint(minimum=0.4)], locks=unknown_lock)),
        "unknown optimizer infoset",
    )

    bad_lock_sum = [{"infoset": "weak", "distribution": {"fold": 0.7, "limp": 0.2}}]
    expect_reject(
        write_campaign(tmp, "bad_lock_sum.json",
                       campaign(small_game(), [constraint(minimum=0.4)], locks=bad_lock_sum)),
        "normalized probability distribution",
    )

    unknown_conditioning = constraint(
        conditioning={"kind": "reached_infoset", "infoset": "missing"}, minimum=0.4,
    )
    expect_reject(
        write_campaign(tmp, "unknown_conditioning.json",
                       campaign(small_game(), [unknown_conditioning])),
        "unknown optimizer infoset",
    )

    unknown_action = constraint(
        event={"kind": "action_taken", "actions": ["raise"]}, minimum=0.4,
    )
    expect_reject(
        write_campaign(tmp, "unknown_action.json",
                       campaign(small_game(), [unknown_action])),
        "unknown optimizer actions",
    )

    session_scope = constraint(scope="session_window", minimum=0.4)
    expect_reject(
        write_campaign(tmp, "session_scope.json",
                       campaign(small_game(), [session_scope])),
        "unsupported",
    )

    multi_actor = constraint(actor="villain", minimum=0.4)
    expect_reject(
        write_campaign(tmp, "multi_actor.json",
                       campaign(small_game(), [multi_actor])),
        "single optimized actor",
    )

    expect_reject(
        write_campaign(tmp, "plo4.json",
                       campaign(small_game(), [constraint(minimum=0.4)], variant="plo4")),
        "holdem only",
    )

    extra_policy = write_campaign(
        tmp, "extra_policy.json",
        campaign(small_game(), [constraint(minimum=0.4)],
                 opponent_policy={"unused": {"fold": 1.0}}),
    )
    expect_reject(extra_policy, "opponent_policy mismatch")

    oversized = copy.deepcopy(base)
    oversized["limits"] = {"max_nodes": 999999}
    expect_reject(write_campaign(tmp, "oversized.json", oversized), "hard cap")


def check_six_seat_fixture(tmp: Path) -> None:
    raw = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert len(raw["game"]["players"]) == 6
    assert raw["optimizer"] == "btn"
    forced = [node for node in raw["game"]["nodes"].values() if node["kind"] == "forced"]
    assert {node["player"] for node in forced} == {"sb", "bb"}
    assert set(raw["game"]["players"]) == {"utg", "hj", "co", "btn", "sb", "bb"}

    report = run_campaign(FIXTURE)
    assert report["status"] == "optimal"
    assert report["feasibility"] == "feasible"
    assert report["nash_certificate"] is False
    assert report["two_player_nash_claimed"] is False
    assert report["unconstrained_two_player_convergence_used"] is False
    assert report["oracle"]["behavioral_evaluation_matches_sequence_form"] is True
    assert report["scope"]["finite_fixture_only"] is True
    assert report["scope"]["one_hand_scope_only"] is True
    assert report["scope"]["plo4_supported"] is False
    assert report["scope"]["population_validity"] is False
    assert report["reach_provenance"] == "exact_finite_tree_enumeration"
    for key in ("campaign_sha256", "game_sha256", "constraint_contract_sha256",
                "opponent_policy_sha256", "locks_sha256"):
        assert report[key].startswith("sha256:") and len(report[key]) == 71

    unconstrained = report["policies"]["unconstrained_br"]
    constrained = report["policies"]["constrained_optimal"]
    assert unconstrained["utility_exact"] == "0/1"
    assert constrained["utility_exact"] == "-43/1000"
    assert exact(unconstrained["constraints"][0]["reach_weighted_probability"]) == Fraction(0)
    assert exact(constrained["constraints"][0]["reach_weighted_probability"]) == Fraction(2, 5)
    assert exact(constrained["constraints"][0]["constraint_residual"]) == Fraction(0)
    assert constrained["constraints"][0]["satisfied"] is True
    assert exact(report["constraint_diagnostics"]["utility_cost_of_constraints"]) == Fraction(43, 1000)
    assert constrained["zero_reach_infosets"] == []

    policies = constrained["behavioral_policy"]
    assert policies["btn_with_0_limpers"]["exact_probabilities"]["fold"] == "1/1"
    assert policies["btn_with_1_limpers"]["exact_probabilities"]["fold"] == "1/1"
    assert policies["btn_with_2_limpers"]["exact_probabilities"]["fold"] == "4/15"
    assert policies["btn_with_2_limpers"]["exact_probabilities"]["raise"] == "11/15"
    assert policies["btn_with_2_limpers"]["exact_probabilities"]["limp"] == "0/1"
    assert policies["btn_with_3_limpers"]["exact_probabilities"]["raise"] == "1/1"

    output = tmp / "six_seat_report.json"
    process = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURE), "--output", str(output)],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    cli_report = json.loads(output.read_text(encoding="utf-8"))
    assert cli_report["schema"] == "pe-strategic-constraint-report/v1"
    assert cli_report["campaign_sha256"] == report["campaign_sha256"]
    assert cli_report["policies"]["constrained_optimal"]["utility_exact"] == "-43/1000"

    overwrite = subprocess.run(
        [sys.executable, str(SCRIPT), str(FIXTURE), "--output", str(FIXTURE)],
        capture_output=True, text=True, check=False,
    )
    assert overwrite.returncode == 2 and "overwrite" in overwrite.stderr

    invalid_path = write_campaign(
        tmp, "invalid_cli.json",
        campaign(small_game(), [constraint(minimum=0.4)], variant="plo4"),
    )
    invalid = subprocess.run(
        [sys.executable, str(SCRIPT), str(invalid_path)],
        capture_output=True, text=True, check=False,
    )
    assert invalid.returncode == 2 and "holdem only" in invalid.stderr


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="pe-strategic-constraints-test-") as temporary:
        tmp = Path(temporary)
        check_small_oracle(tmp)
        check_forced_posts_and_zero_reach(tmp)
        check_rejections(tmp)
        check_six_seat_fixture(tmp)
    print("test_strategic_constraints: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
