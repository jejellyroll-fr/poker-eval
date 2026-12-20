#!/usr/bin/env python3
"""Exercise the bounded real-card/range NLHE river example for #531."""

from __future__ import annotations

import copy
import itertools
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.strategic_constraints.analysis_contract import build_analysis_rows
from research.strategic_constraints.constrained_equilibrium import (
    CampaignError,
    parse_campaign,
    run_campaign,
)
from research.strategic_constraints.nlhe_river_example import (
    build_campaign_from_source,
)

SOURCE = ROOT / (
    "research/strategic_constraints/fixtures/"
    "heads_up_nlhe_river_card_range_v1.source.json"
)
FIXTURE = ROOT / (
    "research/strategic_constraints/fixtures/"
    "heads_up_nlhe_river_card_range_v1.json"
)
BUILDER = ROOT / "research/strategic_constraints/nlhe_river_example.py"
SCRIPT = ROOT / "research/strategic_constraints/constrained_equilibrium.py"

RANKS = "23456789TJQKA"
SUITS = "cdhs"


def independent_rank_five(cards: tuple[str, ...]) -> tuple[int, ...]:
    """Second exact Hold'em rank implementation for the test oracle."""
    values = sorted((RANKS.index(card[0]) + 2 for card in cards), reverse=True)
    suits = [card[1] for card in cards]
    counts = {rank: values.count(rank) for rank in set(values)}
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    unique = sorted(counts, reverse=True)
    straight_high = 0
    if len(unique) == 5:
        wheel_or_high = unique + ([1] if unique[0] == 14 else [])
        for start in range(len(wheel_or_high) - 4):
            window = wheel_or_high[start:start + 5]
            if window[0] - window[-1] == 4:
                straight_high = window[0]
                break
    flush = len(set(suits)) == 1
    if flush and straight_high:
        return (8, straight_high)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if groups[0][0] == 3 and groups[1][0] == 2:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *values)
    if straight_high:
        return (4, straight_high)
    if groups[0][0] == 3:
        trips = groups[0][1]
        return (3, trips, *[rank for rank in values if rank != trips])
    if groups[0][0] == 2 and groups[1][0] == 2:
        pairs = sorted((groups[0][1], groups[1][1]), reverse=True)
        kicker = next(rank for rank in values if rank not in pairs)
        return (2, pairs[0], pairs[1], kicker)
    if groups[0][0] == 2:
        pair = groups[0][1]
        return (1, pair, *[rank for rank in values if rank != pair])
    return (0, *values)


def independent_seven_rank(hole: tuple[str, ...], board: tuple[str, ...]) -> tuple[int, ...]:
    cards = hole + board
    assert len(cards) == 7 and len(set(cards)) == 7
    return max(independent_rank_five(five)
               for five in itertools.combinations(cards, 5))


def board_mask_independent(board: list[str]) -> str:
    mask = 0
    for card in board:
        card_index = RANKS.index(card[0]) + 13 * SUITS.index(card[1])
        mask |= 1 << card_index
    return f"0x{mask:016x}"


def independent_deals(source: dict) -> list[dict]:
    board = tuple(source["board"])
    board_set = set(board)
    stake = Fraction(str(source["pot"])) / 2
    bet = Fraction(str(source["bet"]))
    policy = source["frozen_opponent_policy_vs_bet"]
    deals: list[dict] = []
    for hero in source["ranges"]["hero"]:
        hero_cards = tuple(hero["cards"])
        hero_id = "".join(hero_cards)
        for villain in source["ranges"]["villain"]:
            villain_cards = tuple(villain["cards"])
            villain_id = "".join(villain_cards)
            if (board_set.intersection(hero_cards + villain_cards) or
                    set(hero_cards).intersection(villain_cards)):
                continue
            weight = (Fraction(str(hero["weight"])) *
                      Fraction(str(villain["weight"])))
            hero_rank = independent_seven_rank(hero_cards, board)
            villain_rank = independent_seven_rank(villain_cards, board)
            result = (hero_rank > villain_rank) - (hero_rank < villain_rank)
            deals.append({
                "hero_id": hero_id,
                "villain_id": villain_id,
                "weight": weight,
                "probability": Fraction(0),
                "result": result,
                "stake": stake,
                "bet": bet,
                "call_probability": Fraction(str(policy[villain_id]["call"])),
            })
    total = sum((deal["weight"] for deal in deals), Fraction(0))
    for deal in deals:
        deal["probability"] = deal["weight"] / total
    return deals


def expect_failure(source: dict, fragment: str) -> None:
    try:
        build_campaign_from_source(source)
    except CampaignError as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"builder must reject source with {fragment!r}")


def check_source_fixture_and_builder(tmp: Path) -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    assert source["schema"] == "pe-strategic-constraint-nlhe-river-example/v1"
    assert source["variant"] == "holdem"
    assert source["board"] == ["9s", "Ts", "Jh", "Qd", "2c"]
    assert len(set(source["board"])) == 5
    assert source["pot"] == 20 and source["bet"] == 10
    assert source["constraint"]["min"] == 0.6
    assert source["constraint"]["event"] == {
        "kind": "action_taken",
        "actions": ["bet:0.5pot"],
    }
    assert source["ranges"]["hero"] == [
        {"cards": ["Kc", "4c"], "weight": 1},
        {"cards": ["Ah", "Ad"], "weight": 1},
    ]
    assert source["ranges"]["villain"] == [
        {"cards": ["Kh", "5h"], "weight": 2},
        {"cards": ["4c", "7d"], "weight": 1},
    ]
    assert source["frozen_opponent_policy_vs_bet"] == {
        "Kh5h": {"fold": 0.2, "call": 0.8},
        "4c7d": {"fold": 1.0, "call": 0.0},
    }
    cards = [card for hand in source["ranges"]["hero"] + source["ranges"]["villain"]
             for card in hand["cards"]]
    # 4c is in both ranges: the Kc4c vs 4c7d pair is blocked by card removal.
    assert len(cards) == 8 and len(set(cards)) == 7
    assert sorted(card for card in set(cards) if cards.count(card) > 1) == ["4c"]
    assert not set(cards).intersection(source["board"])

    built = build_campaign_from_source(source)
    assert built == fixture
    assert fixture["board_cards"] == source["board"]
    assert fixture["schema"] == "pe-strategic-constraint-campaign/v1"
    assert fixture["optimizer"] == "hero"
    assert fixture["variant"] == "holdem"
    assert fixture["utility_unit"] == "chips"
    assert fixture["locks"] == []
    nodes = fixture["game"]["nodes"]
    assert len(nodes) == 16
    assert sum(node["kind"] == "terminal" for node in nodes.values()) == 9
    assert nodes["deal"]["kind"] == "chance"
    assert len(nodes["deal"]["outcomes"]) == 3
    hero_infosets = {
        node["infoset"] for node in nodes.values()
        if node["kind"] == "decision" and node["player"] == "hero"
    }
    villain_infosets = {
        node["infoset"] for node in nodes.values()
        if node["kind"] == "decision" and node["player"] == "villain"
    }
    assert hero_infosets == {"hero_Kc4c_river", "hero_AhAd_river"}
    assert villain_infosets == {
        "villain_Kh5h_vs_bet", "villain_4c7d_vs_bet",
    }

    process = subprocess.run(
        [sys.executable, str(BUILDER), str(SOURCE)],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    assert process.stdout == FIXTURE.read_text(encoding="utf-8")
    output = tmp / "rebuilt_campaign.json"
    process = subprocess.run(
        [sys.executable, str(BUILDER), str(SOURCE), "--output", str(output)],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    assert output.read_bytes() == FIXTURE.read_bytes()
    overwrite = subprocess.run(
        [sys.executable, str(BUILDER), str(SOURCE), "--output", str(SOURCE)],
        capture_output=True, text=True, check=False,
    )
    assert overwrite.returncode == 2 and "overwrite" in overwrite.stderr

    bad_board = copy.deepcopy(source)
    bad_board["board"][1] = bad_board["board"][0]
    expect_failure(bad_board, "duplicate cards")

    board_card = copy.deepcopy(source)
    board_card["ranges"]["hero"][0]["cards"][0] = "9s"
    expect_failure(board_card, "board card")

    non_normalized = copy.deepcopy(source)
    non_normalized["frozen_opponent_policy_vs_bet"]["Kh5h"]["call"] = 0.7
    expect_failure(non_normalized, "normalized")

    nonexact = copy.deepcopy(source)
    nonexact["ranges"]["villain"][0]["weight"] = 1
    expect_failure(nonexact, "finite decimal")

    bad_action = copy.deepcopy(source)
    bad_action["constraint"]["event"]["actions"] = ["bet:1pot"]
    expect_failure(bad_action, "declared hero actions")

    no_deal = copy.deepcopy(source)
    no_deal["ranges"] = {
        "hero": [{"cards": ["Kc", "4c"], "weight": 1}],
        "villain": [{"cards": ["Kc", "4c"], "weight": 1}],
    }
    no_deal["frozen_opponent_policy_vs_bet"] = {
        "Kc4c": {"fold": 1.0, "call": 0.0},
    }
    expect_failure(no_deal, "no compatible legal hand pair")


def check_card_range_oracle() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
    deals = independent_deals(source)
    expected = {
        ("Kc4c", "Kh5h"): (Fraction(2, 5), 0),
        ("AhAd", "Kh5h"): (Fraction(2, 5), -1),
        ("AhAd", "4c7d"): (Fraction(1, 5), 1),
    }
    assert len(deals) == 3
    by_deal = {(deal["hero_id"], deal["villain_id"]): deal for deal in deals}
    assert set(by_deal) == set(expected)
    for key, (probability, result) in expected.items():
        deal = by_deal[key]
        assert deal["probability"] == probability
        assert deal["result"] == result
    board = tuple(source["board"])
    assert independent_seven_rank(("Kc", "4c"), board) == (4, 13)
    assert independent_seven_rank(("Kh", "5h"), board) == (4, 13)
    assert independent_seven_rank(("Ah", "Ad"), board) == (1, 14, 12, 11, 10)
    assert independent_seven_rank(("4c", "7d"), board) == (0, 12, 11, 10, 9, 7)

    outcome_by_id = {
        outcome["id"]: Fraction(str(outcome["probability"]))
        for outcome in fixture["game"]["nodes"]["deal"]["outcomes"]
    }
    assert outcome_by_id == {
        "deal_Kc4c_vs_Kh5h": Fraction(2, 5),
        "deal_AhAd_vs_Kh5h": Fraction(2, 5),
        "deal_AhAd_vs_4c7d": Fraction(1, 5),
    }
    nodes = fixture["game"]["nodes"]
    for deal in deals:
        deal_id = f"{deal['hero_id']}_vs_{deal['villain_id']}"
        hero_node = nodes[f"hero_{deal_id}_river"]
        assert hero_node["actions"][0]["id"] == "check"
        assert hero_node["actions"][1]["id"] == "bet:0.5pot"
        check_node = nodes[hero_node["actions"][0]["child"]]
        assert check_node["kind"] == "terminal"
        expected_check = deal["result"] * deal["stake"]
        assert Fraction(str(check_node["payoffs"]["hero"])) == expected_check
        assert Fraction(str(check_node["payoffs"]["villain"])) == -expected_check
        villain_node = nodes[hero_node["actions"][1]["child"]]
        assert villain_node["infoset"] == f"villain_{deal['villain_id']}_vs_bet"
        fold_node = nodes[villain_node["actions"][0]["child"]]
        call_node = nodes[villain_node["actions"][1]["child"]]
        assert Fraction(str(fold_node["payoffs"]["hero"])) == deal["stake"]
        assert Fraction(str(fold_node["payoffs"]["villain"])) == -deal["stake"]
        expected_call = deal["result"] * (deal["stake"] + deal["bet"])
        assert Fraction(str(call_node["payoffs"]["hero"])) == expected_call
        assert Fraction(str(call_node["payoffs"]["villain"])) == -expected_call

    policy = fixture["opponent_policy"]
    assert policy == {
        "villain_Kh5h_vs_bet": {"fold": 0.2, "call": 0.8},
        "villain_4c7d_vs_bet": {"fold": 1.0, "call": 0.0},
    }


def check_exact_oracle() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    deals = independent_deals(source)
    hero_hands = [hand["cards"] for hand in source["ranges"]["hero"]]
    hero_ids = ["".join(cards) for cards in hero_hands]
    stake = Fraction(str(source["pot"])) / 2
    bet = Fraction(str(source["bet"]))

    action_values: dict[str, dict[str, Fraction]] = {}
    hand_mass: dict[str, Fraction] = {}
    for hero_id in hero_ids:
        hand_deals = [deal for deal in deals if deal["hero_id"] == hero_id]
        mass = sum((deal["probability"] for deal in hand_deals), Fraction(0))
        hand_mass[hero_id] = mass
        check_value = Fraction(0)
        bet_value = Fraction(0)
        for deal in hand_deals:
            conditional = deal["probability"] / mass
            check_value += conditional * deal["result"] * stake
            bet_value += conditional * (
                (1 - deal["call_probability"]) * stake +
                deal["call_probability"] * deal["result"] * (stake + bet)
            )
        action_values[hero_id] = {"check": check_value, "bet": bet_value}

    assert hero_ids == ["Kc4c", "AhAd"]
    assert hand_mass == {"Kc4c": Fraction(2, 5), "AhAd": Fraction(3, 5)}
    assert action_values["Kc4c"] == {"check": Fraction(0), "bet": Fraction(2)}
    assert action_values["AhAd"] == {
        "check": Fraction(-10, 3),
        "bet": Fraction(-6),
    }

    unconstrained_bet = {
        hero_id: (Fraction(1) if action_values[hero_id]["bet"] >
                  action_values[hero_id]["check"] else Fraction(0))
        for hero_id in hero_ids
    }
    assert unconstrained_bet == {"Kc4c": Fraction(1), "AhAd": Fraction(0)}

    def expected_utility(bet_probabilities: dict[str, Fraction]) -> Fraction:
        total = Fraction(0)
        for deal in deals:
            bet_probability = bet_probabilities[deal["hero_id"]]
            check_value = deal["result"] * stake
            bet_value = (
                (1 - deal["call_probability"]) * stake +
                deal["call_probability"] * deal["result"] * (stake + bet)
            )
            total += deal["probability"] * (
                (1 - bet_probability) * check_value +
                bet_probability * bet_value
            )
        return total

    def bet_mass(bet_probabilities: dict[str, Fraction]) -> Fraction:
        return sum((hand_mass[hero_id] * bet_probabilities[hero_id]
                    for hero_id in hero_ids), Fraction(0))

    unconstrained_utility = expected_utility(unconstrained_bet)
    assert unconstrained_utility == Fraction(-6, 5)
    unconstrained_mass = bet_mass(unconstrained_bet)
    assert unconstrained_mass == Fraction(2, 5)
    minimum_bet = Fraction(str(source["constraint"]["min"]))
    extra_mass = minimum_bet - unconstrained_mass
    assert extra_mass == Fraction(1, 5)
    cost_per_mass = (action_values["AhAd"]["check"] -
                     action_values["AhAd"]["bet"])
    assert cost_per_mass == Fraction(8, 3)
    constrained_bet = {
        "Kc4c": Fraction(1),
        "AhAd": extra_mass / hand_mass["AhAd"],
    }
    assert constrained_bet["AhAd"] == Fraction(1, 3)
    constrained_utility = expected_utility(constrained_bet)
    assert constrained_utility == Fraction(-26, 15)
    assert bet_mass(constrained_bet) == minimum_bet
    assert unconstrained_utility - constrained_utility == Fraction(8, 15)
    assert unconstrained_utility - cost_per_mass * hand_mass["AhAd"] * \
        constrained_bet["AhAd"] == constrained_utility

    report = run_campaign(FIXTURE)
    assert report["status"] == "optimal"
    assert report["feasibility"] == "feasible"
    assert report["oracle"]["behavioral_evaluation_matches_sequence_form"] is True
    assert report["nash_certificate"] is False
    assert report["two_player_nash_claimed"] is False
    assert report["board_cards"] == source["board"]
    unconstrained = report["policies"]["unconstrained_br"]
    constrained = report["policies"]["constrained_optimal"]
    assert Fraction(unconstrained["utility_exact"]) == unconstrained_utility
    assert Fraction(constrained["utility_exact"]) == constrained_utility
    assert unconstrained["behavioral_policy"]["hero_Kc4c_river"][
        "exact_probabilities"
    ] == {"check": "0/1", "bet:0.5pot": "1/1"}
    assert unconstrained["behavioral_policy"]["hero_AhAd_river"][
        "exact_probabilities"
    ] == {"check": "1/1", "bet:0.5pot": "0/1"}
    assert constrained["behavioral_policy"]["hero_Kc4c_river"][
        "exact_probabilities"
    ] == {"check": "0/1", "bet:0.5pot": "1/1"}
    assert constrained["behavioral_policy"]["hero_AhAd_river"][
        "exact_probabilities"
    ] == {"check": "2/3", "bet:0.5pot": "1/3"}
    assert Fraction(unconstrained["constraints"][0]["reach_weighted_probability"]
                    ["exact"]) == unconstrained_mass
    assert Fraction(unconstrained["constraints"][0]["constraint_residual"]
                    ["exact"]) == extra_mass
    assert unconstrained["constraints"][0]["satisfied"] is False
    assert Fraction(constrained["constraints"][0]["reach_weighted_probability"]
                    ["exact"]) == minimum_bet
    assert Fraction(constrained["constraints"][0]["constraint_residual"]
                    ["exact"]) == Fraction(0)
    assert constrained["constraints"][0]["satisfied"] is True
    diagnostics = report["constraint_diagnostics"]
    assert Fraction(diagnostics["utility_cost_of_constraints"]["exact"]) == \
        Fraction(8, 15)
    assert Fraction(diagnostics["unconstrained_utility_upper_bound"]["exact"]) == \
        unconstrained_utility

    port = report["solver_v3_port"]
    assert port["supported"] is True
    assert port["players"] == ["hero", "villain"]
    assert port["chance_nodes"] == ["deal"]
    assert port["forced_nodes"] == []
    assert all(item["actions_canonical"] is True for item in port["infosets"])
    assert {item["infoset"] for item in port["infosets"]} == {
        "hero_Kc4c_river", "hero_AhAd_river",
        "villain_Kh5h_vs_bet", "villain_4c7d_vs_bet",
    }

    campaign_data, _ = parse_campaign(FIXTURE)
    rows = build_analysis_rows(campaign_data, report, "constrained_optimal")
    assert len(rows) == 3
    assert len({row["hand_id"] for row in rows}) == 2
    expected_mask = board_mask_independent(source["board"])
    for row in rows:
        context = row["decision_context"]
        assert context["street_id"] == 3
        assert context["board_card_count"] == 5
        assert context["board_mask"] == expected_mask
        assert [item["action"] for item in row["action_probabilities"]] == [
            "check", "bet:0.5pot",
        ]
        assert row["eligibility"]["display"] is True
        assert row["eligibility"]["weighted_aggregation"] is True
        assert "actions_not_canonical" not in row["eligibility"]["refusal_reasons"]
    summary = report["analysis_contract"]["policies"]["constrained_optimal"]
    assert summary["row_count"] == 3
    assert summary["eligibility"]["display"] is True
    assert summary["eligibility"]["weighted_aggregation"] is True
    assert summary["reach_weight_sum_exact"] == "1/1"


def check_cli(tmp: Path) -> None:
    report_path = tmp / "nlhe_report.json"
    rows_path = tmp / "nlhe_rows.jsonl"
    process = subprocess.run(
        [
            sys.executable, str(SCRIPT), str(FIXTURE),
            "--output", str(report_path),
            "--analysis-jsonl", str(rows_path),
        ],
        capture_output=True, text=True, check=False,
    )
    assert process.returncode == 0, process.stderr
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report["policies"]["constrained_optimal"]["utility_exact"] == "-26/15"
    assert report["policies"]["unconstrained_br"]["utility_exact"] == "-6/5"
    rows = [json.loads(line) for line in rows_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 3
    assert all(row["decision_context"]["board_card_count"] == 5 for row in rows)
    assert all(row["decision_context"]["street_id"] == 3 for row in rows)


def main() -> int:
    with tempfile.TemporaryDirectory(prefix="pe-strategic-constraints-nlhe-") as temporary:
        tmp = Path(temporary)
        check_source_fixture_and_builder(tmp)
        check_card_range_oracle()
        check_exact_oracle()
        check_cli(tmp)
    print("test_strategic_constraints_nlhe_example: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
