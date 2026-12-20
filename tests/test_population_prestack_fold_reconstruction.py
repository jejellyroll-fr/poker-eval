#!/usr/bin/env python3
"""Exercise the fold-conditioned pre-stack-off reconstruction and oracle."""

from __future__ import annotations

import itertools
import json
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from research.population_calibration.prestack_fold_reconstruction import (
    CampaignError,
    run_campaign,
)

FIXTURE = ROOT / "research/population_calibration/fixtures/prestack-fold-reconstruction-v1.json"
SCRIPT = ROOT / "research/population_calibration/prestack_fold_reconstruction.py"
RANKS = "23456789TJQKA"
SUITS = "cdhs"
ZERO = Fraction(0)
ONE = Fraction(1)


def close(actual: object, expected: Fraction) -> bool:
    return actual is not None and abs(float(actual) - float(expected)) <= 1e-12


def rank_five(cards: tuple[str, ...]) -> tuple[int, ...]:
    ranks = sorted((RANKS.index(card[0]) + 2 for card in cards), reverse=True)
    counts: dict[int, int] = {}
    for rank in ranks:
        counts[rank] = counts.get(rank, 0) + 1
    groups = sorted(((count, rank) for rank, count in counts.items()), reverse=True)
    unique = sorted(counts, reverse=True)
    straight_high = 0
    sequence = unique + ([1] if unique and unique[0] == 14 else [])
    for index in range(len(sequence) - 4):
        window = sequence[index:index + 5]
        if window[0] - window[-1] == 4:
            straight_high = window[0]
            break
    flush = len({card[1] for card in cards}) == 1
    if flush and straight_high:
        return (8, straight_high)
    if groups[0][0] == 4:
        return (7, groups[0][1], groups[1][1])
    if groups[0][0] == 3 and groups[1][0] == 2:
        return (6, groups[0][1], groups[1][1])
    if flush:
        return (5, *ranks)
    if straight_high:
        return (4, straight_high)
    if groups[0][0] == 3:
        return (3, groups[0][1],
                *sorted((rank for rank in ranks if rank != groups[0][1]), reverse=True))
    if groups[0][0] == 2 and groups[1][0] == 2:
        pairs = sorted((groups[0][1], groups[1][1]), reverse=True)
        kicker = next(rank for rank in ranks if rank not in pairs)
        return (2, *pairs, kicker)
    if groups[0][0] == 2:
        pair = groups[0][1]
        return (1, pair,
                *sorted((rank for rank in ranks if rank != pair), reverse=True))
    return (0, *ranks)


def rank_seven(hole: list[str], board: list[str]) -> tuple[int, ...]:
    cards = tuple(hole) + tuple(board)
    return max(rank_five(five) for five in itertools.combinations(cards, 5))


def settle_fixture(board: list[str], combos: dict[str, list[str]],
                   commitments: dict[str, Fraction],
                   eligible_ids: list[str]) -> dict[str, Fraction]:
    layers = []
    levels = sorted({amount for amount in commitments.values() if amount > 0})
    previous = ZERO
    for level in levels:
        contributors = [player_id for player_id, amount in commitments.items()
                        if amount >= level]
        eligible = [player_id for player_id in contributors
                    if player_id in eligible_ids]
        layers.append(((level - previous) * len(contributors), eligible))
        previous = level
    ranks = {player_id: rank_seven(combos[player_id], board)
             for player_id in eligible_ids}
    awards = {player_id: ZERO for player_id in commitments}
    for amount, eligible in layers:
        best = max(ranks[player_id] for player_id in eligible)
        winners = [player_id for player_id in eligible if ranks[player_id] == best]
        for winner in winners:
            awards[winner] += amount / len(winners)
    return {
        player_id: awards[player_id] - commitments[player_id]
        for player_id in commitments
    }


def oracle_report() -> dict:
    source = json.loads(FIXTURE.read_text(encoding="utf-8"))
    board = source["board"]
    folders = source["folders"]
    continuers = source["continuers"]
    all_players = folders + continuers
    hero_id = source["hero_id"]

    def normalized(player: dict) -> dict[str, Fraction]:
        total = sum(Fraction(str(combo["weight"])) for combo in player["range"])
        return {
            combo["combo_id"]: Fraction(str(combo["weight"])) / total
            for combo in player["range"]
        }

    ranges = {player["player_id"]: normalized(player) for player in all_players}
    cards = {
        player["player_id"]: {
            combo["combo_id"]: combo["cards"] for combo in player["range"]
        }
        for player in all_players
    }
    commitments = {
        player["player_id"]: Fraction(str(player["committed"]))
        for player in all_players
    }
    legal_deals = []
    for combination in itertools.product(*(player["range"] for player in all_players)):
        combo_map = {
            player["player_id"]: combo
            for player, combo in zip(all_players, combination)
        }
        used = [card for combo in combination for card in combo["cards"]] + board
        if len(set(used)) != len(used):
            continue
        weight = ONE
        for player in all_players:
            weight *= ranges[player["player_id"]][combo_map[player["player_id"]]["combo_id"]]
        legal_deals.append((combo_map, weight))
    legal_mass = sum((weight for _, weight in legal_deals), ZERO)

    continuer_deals = []
    for combination in itertools.product(*(player["range"] for player in continuers)):
        combo_map = {
            player["player_id"]: combo
            for player, combo in zip(continuers, combination)
        }
        used = [card for combo in combination for card in combo["cards"]] + board
        if len(set(used)) != len(used):
            continue
        weight = ONE
        for player in continuers:
            weight *= ranges[player["player_id"]][combo_map[player["player_id"]]["combo_id"]]
        continuer_deals.append((combo_map, weight))
    continuer_mass = sum((weight for _, weight in continuer_deals), ZERO)
    assert legal_mass == Fraction(2, 3)
    assert continuer_mass == ONE

    hero_combos = [combo["combo_id"] for combo in continuers[
        [player["player_id"] for player in continuers].index(hero_id)
    ]["range"]]
    other_continuers = [player["player_id"] for player in continuers
                        if player["player_id"] != hero_id]
    hero_legal_weight = {combo_id: ZERO for combo_id in hero_combos}
    for combo_map, weight in legal_deals:
        combo_id = combo_map[hero_id]["combo_id"]
        hero_legal_weight[combo_id] += weight / ranges[hero_id][combo_id]

    policies: dict[str, dict] = {}
    for policy in ("baseline", "candidate"):
        event_deals = []
        event_raw = ZERO
        for combo_map, weight in legal_deals:
            factor = ONE
            for folder in folders:
                combo_id = combo_map[folder["player_id"]]["combo_id"]
                factor *= Fraction(str(folder["fold_policy"][policy][combo_id]))
            event_weight = weight * factor
            if event_weight > 0:
                event_deals.append((combo_map, event_weight))
                event_raw += event_weight
        assert event_raw == Fraction(1, 3)
        assert event_raw / legal_mass == Fraction(1, 2)
        hero_event_weight = {combo_id: ZERO for combo_id in hero_combos}
        for combo_map, event_weight in event_deals:
            combo_id = combo_map[hero_id]["combo_id"]
            hero_event_weight[combo_id] += event_weight / ranges[hero_id][combo_id]
        reach = {
            combo_id: hero_event_weight[combo_id] / hero_legal_weight[combo_id]
            for combo_id in hero_combos
        }
        conditional = {
            combo_id: ranges[hero_id][combo_id] * hero_event_weight[combo_id] / event_raw
            for combo_id in hero_combos
        }
        call_values: dict[str, Fraction | None] = {}
        components: dict[tuple[str, str, str], tuple[Fraction, Fraction]] = {}
        for combo_id in hero_combos:
            if hero_event_weight[combo_id] == 0:
                call_values[combo_id] = None
                continue
            groups: dict[tuple[str, str], Fraction] = {}
            for combo_map, event_weight in event_deals:
                if combo_map[hero_id]["combo_id"] != combo_id:
                    continue
                other_id = other_continuers[0]
                other_combo = combo_map[other_id]["combo_id"]
                probability = event_weight / (
                    ranges[hero_id][combo_id] * hero_event_weight[combo_id]
                )
                groups[(other_id, other_combo)] = (
                    groups.get((other_id, other_combo), ZERO) + probability
                )
            assert sum(groups.values(), ZERO) == ONE
            total = ZERO
            for (other_id, other_combo), probability in groups.items():
                deal_cards = {
                    hero_id: cards[hero_id][combo_id],
                    other_id: cards[other_id][other_combo],
                }
                net = settle_fixture(
                    board, deal_cards, commitments,
                    [hero_id, *other_continuers],
                )
                total += probability * net[hero_id]
                components[(combo_id, other_id, other_combo)] = (
                    probability, net[hero_id],
                )
            call_values[combo_id] = total
        policies[policy] = {
            "event_probability_over_legal_deals": event_raw / legal_mass,
            "hero_conditional_weight": conditional,
            "hero_reach": reach,
            "call_values": call_values,
            "components": components,
            "pair_masses": {},
        }
        for combo_id in hero_combos:
            for other_combo in ranges[other_continuers[0]]:
                fold_mass = sum(
                    (
                        event_weight for combo_map, event_weight in event_deals
                        if combo_map[hero_id]["combo_id"] == combo_id
                        and combo_map[other_continuers[0]]["combo_id"] == other_combo
                    ),
                    ZERO,
                ) / event_raw
                naive_mass = sum(
                    (
                        weight for combo_map, weight in continuer_deals
                        if combo_map[hero_id]["combo_id"] == combo_id
                        and combo_map[other_continuers[0]]["combo_id"] == other_combo
                    ),
                    ZERO,
                ) / continuer_mass
                policies[policy]["pair_masses"][(combo_id, other_combo)] = (
                    fold_mass, naive_mass,
                )
    return {
        "legal_deal_mass": legal_mass,
        "continuer_mass": continuer_mass,
        "policies": policies,
    }


def check_fixture_report(report: dict) -> None:
    oracle = oracle_report()
    assert report["schema"] == "pe-population-prestack-fold-report/v1"
    assert report["campaign_id"] == "prestack-fold-conditioned-v1"
    assert report["board"] == ["2c", "3d", "4h", "5s", "9c"]
    assert report["actions"] == ["fold", "call"]
    assert close(report["legal_deal_mass"], oracle["legal_deal_mass"])
    assert close(report["continuer_legal_mass"], oracle["continuer_mass"])
    assert report["scope"]["fold_conditioned_prestack_reconstruction"] is True
    assert report["scope"]["policy_dependent_root_reach_included"] is True
    assert report["scope"]["full_preflop_equity"] is False
    assert report["scope"]["population_validity"] is False
    assert report["scope"]["global_strategy_improvement"] is False
    assert report["scope"]["ties_split_exact_rational"] is True
    assert report["declared_aggregate_fold_frequency"]["equal_within_tolerance"] is True
    assert close(report["declared_aggregate_fold_frequency"]["baseline"]["utg"],
                 Fraction(1, 2))
    assert close(report["declared_aggregate_fold_frequency"]["candidate"]["utg"],
                 Fraction(1, 2))

    expected_reach = {
        "baseline": {"AsKc": Fraction(1), "6hTh": Fraction(1, 4),
                     "6c7c": Fraction(1, 2)},
        "candidate": {"AsKc": ZERO, "6hTh": Fraction(3, 4),
                      "6c7c": Fraction(1, 2)},
    }
    expected_conditional = {
        "baseline": {"AsKc": Fraction(1, 3), "6hTh": Fraction(1, 6),
                     "6c7c": Fraction(1, 2)},
        "candidate": {"AsKc": ZERO, "6hTh": Fraction(1, 2),
                      "6c7c": Fraction(1, 2)},
    }
    expected_call = {
        "baseline": {"AsKc": Fraction(5), "6hTh": Fraction(5),
                     "6c7c": Fraction(35, 2)},
        "candidate": {"AsKc": None, "6hTh": Fraction(5),
                      "6c7c": Fraction(35, 2)},
    }
    for policy in ("baseline", "candidate"):
        body = report["policies"][policy]
        expected = oracle["policies"][policy]
        assert close(body["event_probability_over_legal_deals"],
                     expected["event_probability_over_legal_deals"])
        assert close(body["event_raw_mass"], Fraction(1, 3))
        for row in body["hero_root_reach"]:
            combo_id = row["row_id"]
            assert close(row["conditional_weight"],
                         expected_conditional[policy][combo_id])
            assert close(row["conditional_weight"],
                         oracle["policies"][policy]["hero_conditional_weight"][combo_id])
            assert close(row["root_reach"], expected_reach[policy][combo_id])
            assert close(row["root_reach"], expected["hero_reach"][combo_id])
            assert close(
                row["root_opportunity_mass"],
                Fraction(1, 3) * expected["hero_reach"][combo_id] * 300,
            )
        for row in body["hero_action_ev"]:
            combo_id = row["row_id"]
            assert close(row["action_ev"]["fold"], Fraction(-5))
            expected_call_value = expected_call[policy][combo_id]
            if expected_call_value is None:
                assert row["reachable"] is False
                assert row["action_ev"]["call"] is None
            else:
                assert row["reachable"] is True
                assert close(row["action_ev"]["call"], expected_call_value)
                assert close(row["action_ev"]["call"],
                             expected["call_values"][combo_id])
        for entry in body["conditional_pair_masses"]:
            key = (entry["hero_row_id"], entry["opponent_combo_id"])
            fold_mass, naive_mass = expected["pair_masses"][key]
            assert close(entry["fold_conditioned_joint_mass"], fold_mass)
            assert close(entry["continuers_only_joint_mass"], naive_mass)
            assert close(entry["continuers_only_joint_mass"], Fraction(1, 6))
        for component in body["showdown_components"]:
            key = (component["hero_row_id"], "bb", component["other_combos"]["bb"])
            probability, hero_net = expected["components"][key]
            assert close(component["conditional_mass"], probability)
            assert close(component["hero_net_if_call"], hero_net)
        continuers = body["conditional_continuers"]
        assert len(continuers["btn"]) == 3
        for entry in continuers["btn"]:
            combo_id = entry["combo_id"]
            assert close(entry["conditional_weight"],
                         expected_conditional[policy][combo_id])
        assert [entry["conditional_weight"] for entry in continuers["bb"]] == [0.5, 0.5]

    # Independent exact showdown checks, including the 7-high straight tie.
    baseline_components = {
        (item["hero_row_id"], item["other_combos"]["bb"]):
        item["hero_net_if_call"]
        for item in report["policies"]["baseline"]["showdown_components"]
    }
    assert close(baseline_components[("AsKc", "KhKd")], Fraction(30))
    assert close(baseline_components[("AsKc", "6s7s")], Fraction(-20))
    assert close(baseline_components[("6hTh", "KhKd")], Fraction(30))
    assert close(baseline_components[("6hTh", "6s7s")], Fraction(-20))
    assert close(baseline_components[("6c7c", "KhKd")], Fraction(30))
    assert close(baseline_components[("6c7c", "6s7s")], Fraction(5))
    assert rank_seven(["As", "Kc"], ["2c", "3d", "4h", "5s", "9c"])[0] == 4
    assert rank_seven(["6c", "7c"], ["2c", "3d", "4h", "5s", "9c"]) == rank_seven(
        ["6s", "7s"], ["2c", "3d", "4h", "5s", "9c"],
    )

    # Side-pot layers and conservation: 10 dead folded, 20/20 contested, 10 refund.
    assert len(report["pot_layers"]) == 3
    assert close(report["pot_layers"][0]["amount"], Fraction(30))
    assert report["pot_layers"][0]["eligible_player_ids"] == ["btn", "bb"]
    assert close(report["pot_layers"][1]["amount"], Fraction(20))
    assert report["pot_layers"][1]["eligible_player_ids"] == ["btn", "bb"]
    assert close(report["pot_layers"][2]["amount"], Fraction(10))
    assert report["pot_layers"][2]["eligible_player_ids"] == ["bb"]

    root = report["root_comparison"]
    assert close(root["baseline_nominal_root_ev"], Fraction(-875))
    assert close(root["candidate_nominal_root_ev"], Fraction(1250))
    assert close(root["nominal_delta_root_ev"], Fraction(2125))
    assert close(root["baseline_root_opportunity_mass"], Fraction(175))
    assert close(root["candidate_root_opportunity_mass"], Fraction(125))
    rows = {row["row_id"]: row for row in root["rows"]}
    assert close(rows["AsKc"]["baseline_root_reach"], Fraction(1))
    assert close(rows["AsKc"]["candidate_root_reach"], ZERO)
    assert close(rows["6hTh"]["baseline_root_reach"], Fraction(1, 4))
    assert close(rows["6hTh"]["candidate_root_reach"], Fraction(3, 4))
    assert close(rows["6c7c"]["baseline_root_reach"], Fraction(1, 2))
    assert close(rows["6c7c"]["candidate_root_reach"], Fraction(1, 2))
    assert close(rows["6c7c"]["action_ev"]["call"], Fraction(35, 2))
    assert close(rows["6c7c"]["baseline_row_root_ev"], Fraction(-250))
    assert close(rows["6c7c"]["candidate_row_root_ev"], Fraction(875))


def check_domain_integration(report: dict) -> None:
    domain = report["domain_root_policy_comparison"]
    assert domain["schema"] == "pe-population-root-impact-rows-result/v1"
    assert domain["context_sha256"] == report["context_sha256"]
    assert domain["legal_actions_sha256"] == report["legal_actions_sha256"]
    assert close(domain["baseline_nominal_root_ev"], Fraction(-875))
    assert close(domain["candidate_nominal_root_ev"], Fraction(1250))
    assert close(domain["nominal_delta_root_ev"], Fraction(2125))
    assert close(domain["baseline_root_opportunity_mass"], Fraction(175))
    assert close(domain["candidate_root_opportunity_mass"], Fraction(125))
    assert domain["scope"]["finite_model_set_only"] is True
    assert domain["scope"]["global_strategy_improvement"] is False
    assert domain["scope"]["caller_supplied_row_policies"] is True


def expect_campaign_error(path: Path, fragment: str) -> None:
    try:
        run_campaign(path)
    except CampaignError as error:
        assert fragment in str(error), (fragment, str(error))
    else:
        raise AssertionError(f"campaign should fail closed with: {fragment}")


def check_rejections(tmp: Path) -> None:
    original = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def write(name: str, value: dict) -> Path:
        path = tmp / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    unequal = json.loads(json.dumps(original))
    unequal["folders"][0]["fold_policy"]["candidate"]["AsAh"] = 0.5
    expect_campaign_error(write("unequal.json", unequal), "equal declared aggregate fold")

    duplicated_board = json.loads(json.dumps(original))
    duplicated_board["board"][1] = duplicated_board["board"][0]
    expect_campaign_error(write("duplicated-board.json", duplicated_board),
                          "board cards must be distinct")

    board_overlap = json.loads(json.dumps(original))
    board_overlap["continuers"][0]["range"][0]["cards"][0] = "2c"
    expect_campaign_error(write("board-overlap.json", board_overlap),
                          "overlap the declared board")

    duplicate_card = json.loads(json.dumps(original))
    duplicate_card["continuers"][0]["range"][0]["cards"][1] = "As"
    expect_campaign_error(write("duplicate-card.json", duplicate_card),
                          "cards must be distinct")

    missing_policy_combo = json.loads(json.dumps(original))
    del missing_policy_combo["folders"][0]["fold_policy"]["baseline"]["ThTd"]
    expect_campaign_error(write("missing-policy-combo.json", missing_policy_combo),
                          "cover exactly the declared combos")

    non_normalized = json.loads(json.dumps(original))
    non_normalized["hero_decision_policies"]["baseline"]["6hTh"]["fold"] = 0.5
    expect_campaign_error(write("non-normalized.json", non_normalized),
                          "must be normalized")

    folder_too_deep = json.loads(json.dumps(original))
    folder_too_deep["folders"][0]["committed"] = 25
    expect_campaign_error(write("folder-too-deep.json", folder_too_deep),
                          "folded commitment")

    zero_event = json.loads(json.dumps(original))
    zero_event["folders"][0]["fold_policy"]["candidate"] = {
        "AsAh": 0.0, "ThTd": 0.0,
    }
    # Keep equal aggregate fold frequency by also setting baseline to zero.
    zero_event["folders"][0]["fold_policy"]["baseline"] = {
        "AsAh": 0.0, "ThTd": 0.0,
    }
    expect_campaign_error(write("zero-event.json", zero_event), "zero probability")

    wrong_actions = json.loads(json.dumps(original))
    wrong_actions["actions"] = ["call", "fold"]
    expect_campaign_error(write("wrong-actions.json", wrong_actions),
                          "actions must be exactly")


def main() -> int:
    if len(sys.argv) != 2:
        raise SystemExit(
            "usage: test_population_prestack_fold_reconstruction.py ROOT_POLICY_EVALUATOR"
        )
    evaluator = Path(sys.argv[1]).resolve()
    report = run_campaign(FIXTURE, evaluator)
    check_fixture_report(report)
    check_domain_integration(report)
    with tempfile.TemporaryDirectory(prefix="pe-prestack-fold-test-") as temporary:
        tmp = Path(temporary)
        check_rejections(tmp)
        output = tmp / "report.json"
        completed = subprocess.run(
            [sys.executable, str(SCRIPT), str(FIXTURE), "--root-policy-evaluator",
             str(evaluator), "--output", str(output)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        assert completed.returncode == 0, completed.stderr
        cli_report = json.loads(output.read_text(encoding="utf-8"))
        check_fixture_report(cli_report)
        assert "domain_root_policy_comparison" in cli_report
        overwrite = subprocess.run(
            [sys.executable, str(SCRIPT), str(FIXTURE), "--output", str(FIXTURE)],
            capture_output=True, text=True, timeout=60, check=False,
        )
        assert overwrite.returncode != 0
        assert "must not overwrite" in overwrite.stderr
    print("test_population_prestack_fold_reconstruction: OK")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
