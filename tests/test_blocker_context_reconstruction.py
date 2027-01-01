from __future__ import annotations

import json
import math
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import blocker_context_reconstruction as reconstruction
from blocker_context_reconstruction import (
    _validate,
    conditional_opponent_actions,
    reconstruct,
)
from solver_profile_rows import omaha_best_value, parse_weighted_range
from solver_profiles import canonical_profile_hash


def test_blocker_context_reconstruction_matches_persisted_evidence():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    persisted = json.loads((ROOT / "research/strategy_generalization/results/blocker-context-reconstruction-plo4-v1.json").read_text())
    assert report == persisted
    assert report["decision_count"] == 20
    assert report["combo_reach_row_count"] == 80
    assert len(report["reach_audit"]) == 80
    assert report["reach_audit_max_abs_delta"] < 2e-15
    assert len(report["pairwise_ev_audit"]) == 80
    assert report["pairwise_ev_audit_max_abs_delta"] < 1e-12
    assert report["independent_profile_root_value_chips"] == pytest.approx(
        [42.686160611022295, 9.313839388977707], abs=1e-12
    )


def test_blocker_conditioned_action_masses_at_nodes_30_and_45():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    expected_fold = {
        (30, "5c5d4h2c"): 0.24396575844540389,
        (30, "QcQdJdJh"): 0.24396575844540389,
        (30, "AcAhKcKh"): 0.8400803718330884,
        (30, "9h9d7s7h"): 0.24396575844540389,
        (45, "5c5d4h2c"): 0.34314001120163456,
        (45, "QcQdJdJh"): 0.34314001120163456,
        (45, "AcAhKcKh"): 0.937088666504232,
        (45, "9h9d7s7h"): 0.34314001120163456,
    }
    rows = {(item["node"], item["hero_hand"]): item
            for item in report["hero_conditioned_opponent_actions"]}
    for key, fold in expected_fold.items():
        row = rows[key]
        assert row["compatible_count"] == (1 if key[1] == "AcAhKcKh" else 4)
        assert row["compatible_mass"] == pytest.approx(1.0 if key[1] == "AcAhKcKh" else 4.5)
        assert row["action_mass"]["fold"] == pytest.approx(fold, abs=1e-14)
        assert sum(row["action_mass"].values()) == pytest.approx(1.0, abs=1e-14)
        assert set(row["action_conditioned_opponent_ranges"]) == set(row["action_mass"])


def test_later_blocker_distributions_include_opponent_prior_action_reach():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    rows = {(item["node"], item["hero_hand"]): item
            for item in report["hero_conditioned_opponent_actions"]}
    expected = {
        (6, "5c5d4h2c"): 0.15360449813990554,
        (24, "7c7d5h4c"): 0.02525940825122715,
        (42, "9h9d7s7h"): 0.13808526269418853,
    }
    for key, fold_probability in expected.items():
        row = rows[key]
        assert row["action_mass"]["fold"] == pytest.approx(fold_probability, abs=1e-14)
        assert any(reach not in (0.0, 1.0)
                   for reach in row["opponent_path_reach_by_hand"].values())
        assert sum(row["action_mass"].values()) == pytest.approx(1.0, abs=1e-14)


def test_all_80_conditioned_distributions_match_independent_path_reach_traversal():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    ranges = [parse_weighted_range(value, f"range{seat}")
              for seat, value in enumerate(fixture["weighted_ranges"])]
    profile = fixture["profile"]
    decisions = {int(item["node"]): item for item in profile["decisions"]}
    by_path = {item["path"]: item for item in profile["decisions"]}
    board_text = fixture["manifest"]["board"]
    board = board_text.split(",") if "," in board_text else [
        board_text[index:index + 2] for index in range(0, len(board_text), 2)
    ]
    board_mask = sum(1 << ("23456789TJQKA".index(card[0]) +
                           13 * "cdhs".index(card[1])) for card in board)
    checked = 0
    maximum_delta = 0.0
    dropped_prior_reach_mismatches = 0
    dropped_prior_reach_max_delta = 0.0
    for row in report["hero_conditioned_opponent_actions"]:
        node = decisions[row["node"]]
        opponent_seat = int(node["player"])
        hero_seat = 1 - opponent_seat
        hero_combo = next(
            index for index, combo in enumerate(ranges[hero_seat])
            if combo["label"] == row["hero_hand"]
        )
        hero_mask = ranges[hero_seat][hero_combo]["mask"]
        compatible_mass = 0.0
        initial_compatible_mass = 0.0
        action_mass = {action: 0.0 for action in node["action_ids"]}
        initial_action_mass = {action: 0.0 for action in node["action_ids"]}
        for opponent_combo, hand in enumerate(ranges[opponent_seat]):
            if hand["mask"] & (hero_mask | board_mask):
                continue
            prior_reach = 1.0
            parent_path = "r"
            for action_id in node["path"].split("/")[1:]:
                parent = by_path[parent_path]
                if int(parent["player"]) == opponent_seat:
                    parent_action = parent["action_ids"].index(action_id)
                    prior_reach *= float(parent["probabilities"][parent_action][opponent_combo])
                parent_path += "/" + action_id
            mass = float(hand["weight"]) * prior_reach
            compatible_mass += mass
            initial_mass = float(hand["weight"])
            initial_compatible_mass += initial_mass
            for action_index, action_id in enumerate(node["action_ids"]):
                action_probability = float(node["probabilities"][action_index][opponent_combo])
                action_mass[action_id] += mass * action_probability
                initial_action_mass[action_id] += initial_mass * action_probability
        assert row["compatible_mass"] == pytest.approx(compatible_mass, abs=1e-14)
        if compatible_mass <= 0.0:
            assert row["status"] == "UNSUPPORTED_ZERO_COMPATIBLE_MASS"
        else:
            for action_id, mass in action_mass.items():
                expected = mass / compatible_mass
                delta = abs(row["action_mass"][action_id] - expected)
                maximum_delta = max(maximum_delta, delta)
                assert delta <= 1e-14
            naive_fold = initial_action_mass.get("fold", 0.0) / initial_compatible_mass
            dropped_delta = abs(row["action_mass"].get("fold", 0.0) - naive_fold)
            if dropped_delta > 1e-12:
                dropped_prior_reach_mismatches += 1
            dropped_prior_reach_max_delta = max(dropped_prior_reach_max_delta, dropped_delta)
        checked += 1
    assert checked == 80
    assert maximum_delta <= 1e-14
    assert dropped_prior_reach_mismatches == 57
    assert dropped_prior_reach_max_delta == pytest.approx(0.3298980369, abs=1e-10)


def test_pairwise_values_are_reconstructed_not_copied_from_aggregate_evs():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    assert all(combo["conditional_action_ev_pairwise"] is not None
               for node in report["decisions"] for combo in node["combos"])
    assert report["pairwise_ev_audit_max_abs_delta"] < 1e-12
    assert report["independent_profile_root_value_chips"] == pytest.approx(
        [42.686160611022295, 9.313839388977707], abs=1e-12
    )


def test_public_conditional_opponent_actions_api_reproduces_blocker_mass():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    result = conditional_opponent_actions(
        fixture["manifest"], fixture["profile"], fixture["weighted_ranges"], 1, 30, 0
    )
    assert result["status"] == "SUPPORTED"
    assert result["action_ids"] == ["fold", "call", "raise:0.5", "raise:1"]
    assert result["compatible_mass"] == pytest.approx(4.5)
    assert result["probabilities"] == pytest.approx([
        0.24396575844540389, 0.20705512631939926,
        0.13418672030699974, 0.4147923949281971,
    ], abs=1e-14)
    assert result["action_conditioned_continuation"]
    assert all(len(action["compatible_pairs"]) == 4
               for action in result["action_conditioned_continuation"])


def test_conditional_opponent_combos_exclude_hero_cards():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    hero_range = parse_weighted_range(fixture["weighted_ranges"][1], "1")
    checked = 0
    for node in fixture["profile"]["decisions"]:
        if node["player"] == 1 or node["node"] not in (30, 45):
            continue
        for index, hero in enumerate(hero_range):
            result = conditional_opponent_actions(
                fixture["manifest"], fixture["profile"], fixture["weighted_ranges"],
                1, node["node"], index,
            )
            for opponent in result["compatible_opponent_combos"]:
                checked += 1
                assert not set(hero["cards"]) & set(opponent["hand"])
    assert checked > 0


def test_zero_hero_history_reach_is_explicitly_unsupported():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    profile = json.loads(json.dumps(fixture["profile"]))
    root = next(row for row in profile["decisions"] if row["node"] == 0)
    root["probabilities"][0][0] = 1.0
    root["probabilities"][1][0] = 0.0
    root["probabilities"][2][0] = 0.0
    profile["strategy_hash"] = canonical_profile_hash(profile)
    result = conditional_opponent_actions(
        fixture["manifest"], profile, fixture["weighted_ranges"], 1, 30, 0
    )
    assert result["status"] == "UNSUPPORTED_ZERO_HERO_REACH"


def test_reconstruction_abstains_when_hero_history_has_zero_reach(monkeypatch):
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    original = reconstruction._opponent_path_reach

    def zero_one_hero_history(by_path, path, seat, hand):
        if (path, seat, hand) == ("r/bet:0.5", 1, "5c5d4h2c"):
            return 0.0
        return original(by_path, path, seat, hand)

    monkeypatch.setattr(reconstruction, "_opponent_path_reach", zero_one_hero_history)
    report = reconstruct(fixture)
    conditioned = next(row for row in report["hero_conditioned_opponent_actions"]
                       if row["node"] == 30 and row["hero_hand"] == "5c5d4h2c")
    assert conditioned["status"] == "UNSUPPORTED_ZERO_HERO_REACH"
    assert conditioned["action_mass"] is None
    blocker = next(row for row in report["blocker_contexts"]
                   if row["node"] == 30 and row["hero_hand"] == "5c5d4h2c")
    assert blocker["compatible_mass_status"] == "UNSUPPORTED_ZERO_HERO_REACH"
    assert blocker["opponent_action_mass"] is None


@pytest.mark.parametrize(("field", "message"), [
    ("strategy_hash", "certificate and profile strategy hashes differ"),
    ("tree_hash", "certificate and profile tree hashes differ"),
    ("range_hashes", "certificate and profile range hashes differ"),
])
def test_certificate_is_bound_to_the_reconstructed_profile(field, message):
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    fixture["rows"]["source_profile"]["certificate"][field] = "stale"
    with pytest.raises(ValueError, match=message):
        _validate(fixture)


def test_row_profile_id_must_match_bundle():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    fixture["rows"]["profile_id"] = "stale"
    with pytest.raises(ValueError, match="different profile IDs"):
        _validate(fixture)


def test_joint_mass_and_conditioned_action_normalization_are_reconstructed():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    report = reconstruct(fixture)
    ranges = [
        {entry.split(":", 1)[0]: float(entry.split(":", 1)[1])
         for entry in source.split(",")}
        for source in fixture["weighted_ranges"]
    ]
    masks = [
        {row["hand"]: int(row["hand_mask"])
         for row in next(node for node in fixture["rows"]["nodes"] if node["player"] == seat)["rows"]}
        for seat in (0, 1)
    ]
    expected_joint = sum(
        w0 * w1 for hand0, w0 in ranges[0].items()
        for hand1, w1 in ranges[1].items()
        if not (masks[0][hand0] & masks[1][hand1])
    )
    assert report["joint_mass"] == pytest.approx(expected_joint, abs=1e-14)
    assert all(row["compatible_mass_status"] == "SUPPORTED"
               for row in report["blocker_contexts"])
    for row in report["blocker_contexts"]:
        assert sum(row["opponent_action_mass"].values()) == pytest.approx(1.0, abs=1e-14)
    api = conditional_opponent_actions(
        fixture["manifest"], fixture["profile"], fixture["weighted_ranges"], 1, 30, 0
    )
    assert sum(item["mass"] for item in api["compatible_opponent_combos"]) == pytest.approx(
        api["compatible_mass"], abs=1e-14
    )
    assert sum(api["probabilities"]) == pytest.approx(1.0, abs=1e-14)


def test_stale_tree_and_range_hashes_are_rejected():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    manifest = json.loads(json.dumps(fixture["manifest"]))
    manifest["tree_hash"] = "stale-tree"
    with pytest.raises(ValueError, match="tree hashes differ"):
        conditional_opponent_actions(
            manifest, fixture["profile"], fixture["weighted_ranges"], 1, 30, 0
        )
    profile = json.loads(json.dumps(fixture["profile"]))
    profile["range_hashes"][0] = "stale-range"
    profile["strategy_hash"] = canonical_profile_hash(profile)
    with pytest.raises(ValueError, match="range hashes differ"):
        conditional_opponent_actions(
            fixture["manifest"], profile, fixture["weighted_ranges"], 1, 30, 0
        )


def test_same_count_and_total_weight_swap_is_rejected_by_range_provenance():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    ranges = list(fixture["weighted_ranges"])
    entries = ranges[0].split(",")
    first_hand, first_weight = entries[0].split(":", 1)
    second_hand, second_weight = entries[1].split(":", 1)
    entries[0] = f"{first_hand}:{second_weight}"
    entries[1] = f"{second_hand}:{first_weight}"
    ranges[0] = ",".join(entries)
    assert len(entries) == len(fixture["weighted_ranges"][0].split(","))
    assert sum(float(item.split(":", 1)[1]) for item in entries) == pytest.approx(
        sum(float(item.split(":", 1)[1]) for item in fixture["weighted_ranges"][0].split(","))
    )
    with pytest.raises(ValueError, match="supplied weighted ranges differ"):
        conditional_opponent_actions(
            fixture["manifest"], fixture["profile"], ranges, 1, 30, 0
        )


def test_seat_one_opponent_showdown_win_probability_is_not_seat_zero_win():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    result = conditional_opponent_actions(
        fixture["manifest"], fixture["profile"], fixture["weighted_ranges"], 0, 3, 0
    )
    assert result["status"] == "SUPPORTED"
    ranges = [parse_weighted_range(source, f"range{seat}")
              for seat, source in enumerate(fixture["weighted_ranges"])]
    board = fixture["manifest"]["board"].split(",")
    hero_rank = omaha_best_value(ranges[0][0]["cards"], board)
    actor_rank = [omaha_best_value(hand["cards"], board) for hand in ranges[1]]
    for action in result["action_conditioned_continuation"]:
        for pair in action["compatible_pairs"]:
            expected = pair["showdown_probability"] * float(
                actor_rank[pair["opponent_combo_index"]] > hero_rank
            )
            assert pair["win_probability"] == pytest.approx(expected)
            if expected:
                assert pair["tie_probability"] == 0.0


def _fixture():
    return json.loads((ROOT / "research/strategy_generalization/fixtures/"
                       "plo4-target-v3-blocker-dependency-v1.json").read_text())


@pytest.mark.parametrize("field, label", [
    ("reach_weight", "reach"),
    ("conditional_action_ev", "conditional EV"),
])
def test_reconstruction_fails_closed_when_an_exported_value_disagrees(field, label):
    bundle = _fixture()
    row = bundle["rows"]["nodes"][1]["rows"][0]
    if field == "reach_weight":
        row[field] += 1e-6
    else:
        row[field] = [value + 1e-6 for value in row[field]]
    with pytest.raises(ValueError, match=f"{label} audit"):
        reconstruct(bundle)


def test_zero_reach_hero_context_keeps_the_supported_result_keys():
    bundle = _fixture()
    profile = bundle["profile"]
    root = next(item for item in profile["decisions"] if item["path"] == "r")
    hero_seat = root["player"]
    first_bet = next(index for index, action in enumerate(root["action_ids"])
                     if action != "check")
    for index, row in enumerate(root["probabilities"]):
        row[0] = 1.0 if index == 0 else 0.0
    assert first_bet != 0
    profile["strategy_hash"] = canonical_profile_hash(profile)
    child = next(item for item in profile["decisions"]
                 if item["path"] == f"r/{root['action_ids'][first_bet]}")
    context = conditional_opponent_actions(
        bundle["manifest"], profile, bundle["weighted_ranges"], hero_seat, child["node"], 0)
    assert context["status"] == "UNSUPPORTED_ZERO_HERO_REACH"
    assert context["probabilities"] is None
    assert context["action_conditioned_continuation"] is None
    assert context["actor_combo_continuation_ev"] is None


@pytest.mark.parametrize("mutation", ["negative_probability", "wrong_action", "wrong_board", "duplicate_node"])
def test_conditional_rejects_resealed_invalid_profile(mutation):
    bundle = _fixture()
    profile = bundle["profile"]
    root = next(row for row in profile["decisions"] if row["node"] == 0)
    if mutation == "negative_probability":
        root["probabilities"][0][0] = -1.0
        root["probabilities"][1][0] = 2.0
        root["probabilities"][2][0] = 0.0
    elif mutation == "wrong_action":
        root["action_ids"][0] = "illegal"
    elif mutation == "wrong_board":
        profile["board"][0] = "2c"
    else:
        profile["decisions"][1]["node"] = root["node"]
    profile["strategy_hash"] = canonical_profile_hash(profile)
    with pytest.raises(ValueError):
        conditional_opponent_actions(
            bundle["manifest"], profile, bundle["weighted_ranges"], 1, 30, 0
        )


@pytest.mark.parametrize("mutation", ["mask", "probability", "nan_ev", "nan_reach"])
def test_reconstruction_rejects_malformed_export_rows(mutation):
    bundle = _fixture()
    row = bundle["rows"]["nodes"][0]["rows"][0]
    if mutation == "mask":
        row["hand_mask"] ^= 1
    elif mutation == "probability":
        row["action_probabilities"][0] += 0.1
    elif mutation == "nan_ev":
        row["conditional_action_ev"][-1] = float("nan")
    else:
        row["reach_weight"] = float("nan")
    with pytest.raises(ValueError):
        reconstruct(bundle)


def test_reconstruction_uses_canonical_parsed_range_weights():
    bundle = _fixture()
    baseline = reconstruct(bundle)
    bundle["weighted_ranges"][0] = bundle["weighted_ranges"][0].replace(
        "AsAhQsQh:1", " AsAhQsQh "
    )
    assert reconstruct(bundle) == baseline


def test_supplied_range_rejects_board_collision_even_with_matching_hashes():
    from blocker_context_reconstruction import (
        _validate_supplied_ranges,
        _weighted_range_hash,
    )

    ranges = ["AcAdKhKs:1", "2c3d4h5s:1"]
    manifest = {
        "board": "Ac,7c,8c,9c,Tc",
        "ranges": [{"hash": _weighted_range_hash(value, f"range{seat}")}
                   for seat, value in enumerate(ranges)],
    }
    with pytest.raises(ValueError, match="weighted range contains a board card"):
        _validate_supplied_ranges(manifest, ranges)


def test_resealed_rows_cannot_permute_physical_combo_order():
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text())
    rows = next(node["rows"] for node in fixture["rows"]["nodes"] if len(node["rows"]) >= 2)
    rows[0], rows[1] = rows[1], rows[0]
    with pytest.raises(ValueError, match="combo ordering differs"):
        reconstruct(fixture)


# Independently enumerated legal hands, public reaches and forced-action EVs.
_CONDITIONAL_ORACLE_CASES = [[3,
  0,
  3.501501396079361,
  [0.36099881234679054, 0.3920712088783521, 0.1471687464562494, 0.09976123231860794],
  [0, 64.86382142386059, 83.3737284573899, 82.94410750184947]],
 [6,
  0,
  1.196138472719761,
  [0.15360449813990554, 0.06536065019018351, 0.7810348516699109],
  [-26, 130, 130.5821235779956]],
 [24,
  1,
  0.04147226358447138,
  [0.44230402858545764, 0.5576959714145423],
  [-130, 62.55716788223845]],
 [30,
  2,
  1,
  [0.8400803718330884, 0.07562901132419783, 0.020189794950911565, 0.06410082189180233],
  [0, -26, -90.64418296396406, -130.61209486273574]],
 [42,
  1,
  1.8665657771768869,
  [0.13808526269418853, 0.8619147373058116],
  [-130, 149.52213491965736]],
 [45,
  2,
  1,
  [0.937088666504232, 0.01875757812092882, 0.021058151119831434, 0.023095604255007854],
  [0, -52, -139.36861482541764, -168.7053701175967]]]

@pytest.mark.parametrize("node,combo,mass,probabilities,evs", _CONDITIONAL_ORACLE_CASES)
def test_conditional_mass_and_forced_action_values_against_oracle(
    node, combo, mass, probabilities, evs
):
    bundle = json.loads(
        (ROOT / "research/strategy_generalization/fixtures/plo4-target-v3-blocker-dependency-v1.json").read_text()
    )
    actor = next(row["player"] for row in bundle["profile"]["decisions"] if row["node"] == node)
    result = conditional_opponent_actions(
        bundle["manifest"], bundle["profile"], bundle["weighted_ranges"], 1 - actor, node, combo
    )
    assert result["status"] == "SUPPORTED"
    assert result["compatible_mass"] == pytest.approx(mass, rel=1e-12, abs=1e-12)
    assert result["probabilities"] == pytest.approx(probabilities, rel=1e-12, abs=1e-12)
    assert [
        row["continuation_ev_chips"] for row in result["action_conditioned_continuation"]
    ] == pytest.approx(evs, rel=1e-12, abs=1e-12)


def test_conditional_actions_reject_actor_and_zero_compatible_mass(monkeypatch):
    import blocker_context_reconstruction as reconstruction

    bundle = _fixture()
    root = next(row for row in bundle["profile"]["decisions"] if row["node"] == 0)
    with pytest.raises(ValueError, match="opponent decision"):
        conditional_opponent_actions(
            bundle["manifest"], bundle["profile"], bundle["weighted_ranges"], root["player"], 0, 0
        )
    ranges = [
        parse_weighted_range(spec, str(seat))
        for seat, spec in enumerate(bundle["weighted_ranges"])
    ]
    for seat in ranges:
        for hand in seat:
            hand["mask"] = 1
    monkeypatch.setattr(reconstruction, "_validate_supplied_ranges", lambda *_: ranges)
    result = conditional_opponent_actions(
        bundle["manifest"], bundle["profile"], bundle["weighted_ranges"], 1 - root["player"], 0, 0
    )
    assert result["status"] == "UNSUPPORTED_ZERO_MASS"


def test_plo4_duplicate_cards_and_exactly_two_hole_cards():
    with pytest.raises(ValueError, match="repeats a card"):
        parse_weighted_range("AcAcKdKh:1", "range")
    rank = omaha_best_value(("Ac", "Ad", "Ah", "As"), ["Kc", "Kd", "Kh", "2s", "3s"])
    assert rank[0] == 6


def test_conditional_mass_uses_stable_weighted_sum():
    bundle = _fixture()
    node = next(row for row in bundle["profile"]["decisions"] if row["node"] == 3)
    result = conditional_opponent_actions(
        bundle["manifest"], bundle["profile"], bundle["weighted_ranges"],
        1 - node["player"], 3, 0,
    )
    assert result["status"] == "SUPPORTED"
    compatible = result["compatible_opponent_combos"]
    mass = math.fsum(row["mass"] for row in compatible)
    assert result["compatible_mass"] == mass
    assert result["probabilities"] == [
        math.fsum(row["mass"] * node["probabilities"][action][row["combo_index"]]
                  for row in compatible) / mass
        for action in range(len(node["action_ids"]))
    ]
