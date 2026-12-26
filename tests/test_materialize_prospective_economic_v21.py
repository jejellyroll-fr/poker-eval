from __future__ import annotations

import copy
import hashlib
import json
import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import generate_prospective_economic_v21_fixture as fixture_generator
import materialize_prospective_economic_v21 as physical
import native_action_preflight_v21 as native_preflight
import prospective_economic_v21_design as design


def test_independent_oracle_uses_exact_plo4_selection_and_matches_ranker() -> None:
    hole = ("5c", "6c", "7d", "9h")
    board = ("2c", "3c", "4d", "8h", "Ks")
    rank = physical.independent_best_hand(hole, board)
    assert rank == physical.rows_export.omaha_best_value(hole, list(board))
    assert rank[0] == 4
    with pytest.raises(physical.MaterializationError, match="exactly four"):
        physical.independent_best_hand(hole[:3], board)


def test_generation_6_degeneracy_recorded_in_the_design_guide() -> None:
    """One hero combo per context; most positive contexts cannot lose."""
    contexts = json.loads(fixture_generator.OUTPUT.read_bytes())["contexts"]
    assert len(contexts) == 150
    wins = unbeaten = quads_wins = 0
    for row in contexts:
        seat = row["hero_seat"]
        assert [item["hand"] for item in row[f"range{seat}_rows"]] == [row["hero_hand"]]
        if row["stratum"] == "negative_abstention_control":
            continue
        board = tuple(row["board"][index:index + 2] for index in range(0, 10, 2))
        hero = tuple(row["hero_hand"][index:index + 2] for index in range(0, 8, 2))
        mine = physical.independent_best_hand(hero, board)
        theirs = []
        for item in row[f"range{1 - seat}_rows"]:
            hand = tuple(item["hand"][index:index + 2] for index in range(0, 8, 2))
            if float(item["weight"]) > 0 and not set(hand) & set(hero):
                theirs.append(physical.independent_best_hand(hand, board))
        assert theirs, row["context_id"]
        wins += max(theirs) < mine
        unbeaten += max(theirs) <= mine
        quads_wins += row["stratum"].startswith("quads_") and max(theirs) < mine
    assert (wins, unbeaten, quads_wins) == (78, 84, 24)


def test_standalone_five_card_evaluator_categories_and_tiebreaks(monkeypatch) -> None:
    hands = {
        0: ("2c", "5d", "8h", "Ts", "Kc"),
        1: ("2c", "2d", "5h", "9s", "Kc"),
        2: ("2c", "2d", "5h", "5s", "Kc"),
        3: ("2c", "2d", "2h", "9s", "Kc"),
        4: ("2c", "3d", "4h", "5s", "6c"),
        5: ("2c", "5c", "8c", "Tc", "Kc"),
        6: ("2c", "2d", "2h", "5s", "5c"),
        7: ("2c", "2d", "2h", "2s", "Kc"),
        8: ("2c", "3c", "4c", "5c", "6c"),
    }
    assert {category: physical.independent_five_card_value(cards)[0]
            for category, cards in hands.items()} == {category: category for category in hands}
    assert physical.independent_five_card_value(("2c", "3d", "4h", "5s", "Ac")) == (4, 3)
    assert physical.independent_five_card_value(("2c", "2d", "5h", "5s", "Kc")) == (
        2, 3, 0, 11
    )
    assert physical.independent_five_card_value(
        ("Kc", "Kd", "Kh", "As", "Ac")
    ) > physical.independent_five_card_value(("Qc", "Qd", "Qh", "As", "Ac"))
    monkeypatch.setattr(physical.rows_export, "_evaluate_five",
                        lambda _cards: (_ for _ in ()).throw(AssertionError("shared evaluator")))
    assert physical.independent_best_hand(
        ("5c", "6c", "7d", "9h"), ("2c", "3c", "4d", "8h", "Ks")
    )[0] == 4


def test_compatible_nuts_respects_hero_blockers_for_full_house() -> None:
    board = ("Ah", "As", "Kd", "7c", "2h")
    hero = ("Kc", "Ks", "Ac", "Qc")
    hero_rank = physical.independent_best_hand(hero, board)
    assert hero_rank == (6, 12, 11)  # aces full of kings
    assert physical.independent_absolute_nuts(board) == (7, 12, 11)
    compatible_nuts = physical.independent_compatible_nuts(board, hero)
    assert compatible_nuts == hero_rank
    tied_opponent = ("Ad", "Kh", "3c", "4c")
    assert physical.independent_best_hand(tied_opponent, board) == hero_rank
    assert len([card for card in physical.DECK if card not in board and card not in hero]) == 43
    family = physical._find_matched_pair("nut_full_house", 720200, 0, set())
    assert family["board"] == board
    assert family["high_hero"] == physical._canonical_cards(hero)
    assert family["rank"] == family["high_absolute_nuts_rank"]


def test_matched_contexts_share_non_blocker_identity_and_keep_native_actions_pending() -> None:
    board = ("2c", "3c", "4d", "8h", "Ks")
    high = ("5c", "6c", "7d", "9h")
    low = ("5c", "6c", "Td", "Jh")
    opponent = [("Ac", "Ad", "7d", "Qs"), ("9c", "9d", "Tc", "Th")]
    rank = physical.independent_best_hand(high, board)
    assert physical.independent_best_hand(low, board) == rank
    pair = {
        "board": board, "board_family_key": physical._board_key(board),
        "high_hero": high, "low_hero": low, "opponent": opponent, "rank": rank,
        "high_absolute_nuts_rank": physical.independent_compatible_nuts(board, high),
        "low_absolute_nuts_rank": physical.independent_compatible_nuts(board, low),
        "high_removed_range_mass": 2 / 3, "low_removed_range_mass": 0.0,
        "high_compatible_mass": 0.5, "low_compatible_mass": 1.5,
        "raw_removed_mass_status": "RANGE_CARD_COLLISION_ONLY; CALL_CLASS_PENDING_NATIVE_POLICY",
    }
    base = design.build_abstract_design()["contexts"][0]
    high_context = physical._context_from_pair(
        base, pair, variant="high_blocker", hero_seat=0,
        board_seed=123, range_seed=123, pot=60, stack=120,
    )
    low_context = physical._context_from_pair(
        base, pair, variant="low_blocker", hero_seat=0,
        board_seed=123, range_seed=123, pot=60, stack=120,
    )
    for field in ("board", "range_seed", "board_seed", "hero_seat", "pot", "stack",
                  "action_history_identity", "action_support"):
        assert high_context[field] == low_context[field]
    assert high_context["raw_removed_range_mass"] > low_context["raw_removed_range_mass"]
    assert all(value["status"] == "PENDING_NATIVE_TREE"
               for value in high_context["action_support"].values())
    physical._validate_context(high_context)
    physical._validate_context(low_context)


def test_fixture_bytes_are_canonical_and_outcome_blind() -> None:
    document = {
        "schema": "pe-555-prospective-economic-factorial-fixture/v2.1",
        "candidate_outcomes_read": False,
        "execution_status": "NOT EXECUTABLE: NATIVE TREES AND ACTION IDS NOT BOUND",
    }
    assert physical.fixture_bytes(document) == physical.fixture_bytes(document)


def test_targeted_board_proposals_are_seeded_legal_and_shape_constrained() -> None:
    trip_board = physical._candidate_board(
        "quads_high_call_removal", 4242, 0
    )
    assert len(trip_board) == 5
    assert max(sum(card[0] == rank for card in trip_board) for rank in physical.RANKS) == 3
    flush_board = physical._candidate_board("nut_flush", 4242, 0)
    assert max(sum(card[1] == suit for card in flush_board) for suit in physical.SUITS) >= 3
    assert physical._candidate_board(
        "quads_high_call_removal", 4242, 0
    ) == trip_board
    assert physical._candidate_board("quads_high_call_removal", 4242, 1) != trip_board


def test_sha256_sampling_is_reproducible_and_domain_separated() -> None:
    first = physical._deterministic_sample(physical.DECK, 8, 177, "board/family-1")
    assert first == physical._deterministic_sample(physical.DECK, 8, 177, "board/family-1")
    assert first != physical._deterministic_sample(physical.DECK, 8, 177, "range/family-1")
    assert physical._opponent_range(tuple(first[:5]), 177) == physical._opponent_range(
        tuple(first[:5]), 177
    )


def test_generation_six_artifacts_bind_hashes_and_report_scope() -> None:
    fixture_path = (ROOT / "research/strategy_generalization/fixtures/"
                    "prospective-economic-factorial-v21-physical-generation-6.json")
    fixture_bytes = fixture_path.read_bytes()
    document = json.loads(fixture_bytes)
    expected_hash = fixture_path.with_suffix(fixture_path.suffix + ".sha256").read_text().split()[0]
    history_path = fixture_path.with_name(
        "prospective-economic-factorial-v21-physical-generation-history.json"
    )
    history_bytes = history_path.read_bytes()
    history = json.loads(history_bytes)
    history_hash = history_path.with_suffix(history_path.suffix + ".sha256").read_text().split()[0]
    assert hashlib.sha256(fixture_bytes).hexdigest() == expected_hash
    progress_path = fixture_path.with_name(
        "prospective-economic-factorial-v21-physical-generation-6-progress.json"
    )
    progress_bytes = progress_path.read_bytes()
    progress_hash = progress_path.with_suffix(progress_path.suffix + ".sha256").read_text().split()[0]
    assert hashlib.sha256(progress_bytes).hexdigest() == progress_hash
    progress = json.loads(progress_bytes)
    assert progress["matched_family_count"] == 72
    assert len(progress["completed_family_search_records"]) == 72
    assert hashlib.sha256(history_bytes).hexdigest() == history_hash
    previous_generation = next(item for item in history["generations"]
                               if item["generation"] == 5)
    assert previous_generation["artifact_sha256"] == document["supersedes_fixture_sha256"]
    assert document["materializer_sha256"] == hashlib.sha256(
        Path(physical.__file__).read_bytes()
    ).hexdigest()
    assert document["counts"]["planned_board_family_units"] == 72
    assert document["counts"]["materialized_board_family_units"] == 72
    assert document["scope_shortfall"] == {
        "unresolved_board_families": 0,
        "unresolved_positive_context_slots": 0,
        "fraction_of_board_families_unresolved": 0,
        "unresolved_strata": [],
    }
    witness = document["oracle_witnesses"]["nut_full_house"]
    assert witness["hero_rank"] == witness["best_compatible_opponent_rank"] == [6, 12, 11]
    assert witness["rank_tie_four_card_holdings_independent_audit"] == 820
    assert document["stratum_status"]["nut_full_house"].startswith("MATERIALIZED")
    assert document["execution_status"].startswith("NOT EXECUTABLE")
    assert document["candidate_outcomes_read"] is False
    assert len(document["board_search"]["family_search_records"]) == 72
    assert all(row["native_tree_sha256"] is None
               for row in document["contexts"]
               if row["design_slot"] == "positive_context_slot")
    assert all(support["status"] == "PENDING_NATIVE_TREE"
               for row in document["contexts"] for support in row["action_support"].values())
    assert all(not row["per_arm_coverage"][arm]["semantic_selector_scope"]
               for row in document["contexts"]
               if row["design_slot"] == "negative_abstention_control_slot"
               for arm in design.SELECTIVE_ARMS)
    full_house_contexts = [row for row in document["contexts"]
                           if row["stratum"] in {"nut_full_house", "non_nut_full_house"}]
    for pair_id in {row["matched_pair_id"] for row in full_house_contexts}:
        pair = [row for row in full_house_contexts if row["matched_pair_id"] == pair_id]
        assert len(pair) == 2
        assert pair[0]["full_house_range_strictly_beaten"] == pair[1][
            "full_house_range_strictly_beaten"
        ]
        expected_beaten = pair[0]["stratum"] == "non_nut_full_house"
        assert pair[0]["full_house_range_strictly_beaten"] is expected_beaten
        for row in pair:
            assert row["category_max_full_house_rank"] is not None
            assert row["board_wide_absolute_nuts_rank"]
            assert row["hero_compatible_best_opponent_rank"]
            assert row["weighted_range_effective_nuts_rank"]


def test_native_action_preflight_binds_exact_tree_actions_and_parent() -> None:
    fixture_path = (ROOT / "research/strategy_generalization/fixtures/"
                    "prospective-economic-factorial-v21-physical-generation-6.json")
    fixture_bytes = fixture_path.read_bytes()
    output_path = (ROOT / "research/strategy_generalization/fixtures/"
                   "prospective-economic-factorial-v21-native-action-preflight-1.json")
    output_bytes = output_path.read_bytes()
    document = json.loads(output_bytes)
    attestation_path = output_path.with_name(
        "prospective-economic-factorial-v21-native-action-preflight-1-parser-attestation.json")
    attestation_bytes = attestation_path.read_bytes()
    attestation = json.loads(attestation_bytes)
    attestation_hash = attestation_path.with_suffix(
        attestation_path.suffix + ".sha256").read_text().split()[0]
    assert hashlib.sha256(attestation_bytes).hexdigest() == attestation_hash
    output_hash = output_path.with_suffix(output_path.suffix + ".sha256").read_text().split()[0]
    assert hashlib.sha256(output_bytes).hexdigest() == output_hash
    assert document["parent_fixture_sha256"] == hashlib.sha256(fixture_bytes).hexdigest()
    assert document["native_parser_attestation_sha256"] == native_preflight.sha256(attestation)
    assert attestation["result"] == "PASSED"
    assert attestation["validated_tree_count"] == 150
    assert len(attestation["native_parser_binary_sha256"]) == 64
    assert attestation["original_binary"]["retained"] is False
    assert attestation["original_binary"]["sha256"] != attestation[
        "independent_source_replay"]["binary_sha256"]
    stdout_path = output_path.with_name(attestation["validation_stdout_artifact_id"])
    assert hashlib.sha256(stdout_path.read_bytes()).hexdigest() == attestation[
        "validation_stdout_sha256"]
    expected_source_hashes = {
        **native_preflight.native_source_hashes(),
        **native_preflight.implementation_source_hashes(),
    }
    assert attestation["source_sha256"] == expected_source_hashes
    changed_source_attestation = copy.deepcopy(attestation)
    changed_source_attestation["source_sha256"][
        "research/strategy_generalization/native_action_preflight_v21.py"] = "0" * 64
    with pytest.raises(ValueError, match="source hashes do not match current bytes"):
        native_preflight.build_preflight(json.loads(fixture_bytes), changed_source_attestation)
    assert native_preflight.canonical_bytes(native_preflight.build_preflight(
        json.loads(fixture_bytes), attestation)) == output_bytes
    for source_path, source_hash in document["native_tree_source_sha256"].items():
        assert hashlib.sha256((ROOT / source_path).read_bytes()).hexdigest() == source_hash
    assert document["context_count"] == document["supported_context_count"] == 150
    assert document["emitted_tree_count"] == attestation["validated_tree_count"] == 150
    assert document["candidate_outcomes_read"] is False
    assert document["parser_validation_status"].startswith("PASSED")
    assert attestation["mpf_tree_source_sha256"] == document[
        "native_tree_source_sha256"]["src/engine/solvers/cfr/mpf_tree.c"]
    assert attestation["mpf_tree_header_sha256"] == document[
        "native_tree_source_sha256"]["include/poker_eval/engine/solvers/cfr/mpf_tree.h"]
    assert document["native_parser_attestation_sha256"] == native_preflight.sha256(attestation)
    assert document["execution_status"].startswith("NOT EXECUTABLE")
    for row in document["contexts"]:
        tree = row["tree"]
        assert native_preflight.sha256(tree) == row["tree_sha256"]
        assert native_preflight.sha256(row["action_map"]) == row["action_map_sha256"]
        assert [action["semantic_action_id"] for action in row["action_map"]] == [
            "CHECK", "RAISE_25", "RAISE_33", "RAISE_50", "RAISE_75", "RAISE_100"
        ]
        assert row["support"]["CHECK"]["native_label"] == "CALL"
        assert len(tree["betProfiles"][0]["sizes"]) == 5
        assert tree["betProfiles"][0]["pot_sizing"] is True
        for action in row["action_map"][1:]:
            assert action["exact"] is True
            assert action["native_label"] == action["semantic_action_id"]
            fraction = action["fraction_of_pot_exact_rational"]
            assert fraction["source"] == (
                "frozen v2.1 semantic sizing ID; no nearest-size substitution")
            assert fraction["numerator"] / fraction["denominator"] == action[
                "fraction_of_unopened_pot"]
        for support in row["support"].values():
            assert support["status"] == "SUPPORTED_STRUCTURAL_PREFLIGHT"
            assert support["native_tree_sha256"] == row["tree_sha256"]
    for split in ("development", "validation", "final_test"):
        for stratum in design.STRATA:
            gate = document["per_split_stratum_sizing_support_gate"][stratum][split]
            assert set(gate) == set(native_preflight.SEMANTIC_ACTIONS)
            assert all(value["supported_context_count"] == 4 for value in gate.values())
            assert all(value["expected_context_count"] == 4 and
                       value["unsupported_context_ids"] == [] and
                       value["status"] == "SUPPORTED_STRUCTURAL_PREFLIGHT"
                       for value in gate.values())


def _read_native_preflight_fixture() -> dict:
    fixture_path = (ROOT / "research/strategy_generalization/fixtures/"
                    "prospective-economic-factorial-v21-physical-generation-6.json")
    return json.loads(fixture_path.read_bytes())


def test_native_support_gate_retains_mixed_and_wholly_unsupported_contexts() -> None:
    fixture = _read_native_preflight_fixture()
    split = "development"
    stratum = design.STRATA[0]
    rows = [row for row in fixture["contexts"]
            if row["split"] == split and row["stratum"] == stratum]
    assert len(rows) == 4
    unsupported_id = rows[0]["context_id"]
    rows[0]["materialization_status"] = "UNSUPPORTED"
    rows[0]["unsupported_reason"] = "mutation: missing exact context identity"
    mixed = native_preflight.build_preflight(fixture)
    gate = mixed["per_split_stratum_sizing_support_gate"][stratum][split]["CHECK"]
    assert gate["status"] == "UNSUPPORTED"
    assert gate["expected_context_count"] == 4
    assert gate["supported_context_count"] == 3
    assert gate["unsupported_context_ids"] == [unsupported_id]
    assert gate["exact_native_tree_action_hashes_present"] is False
    assert mixed["context_count"] == 150
    assert mixed["emitted_tree_count"] == mixed["supported_context_count"] == 149

    fixture = _read_native_preflight_fixture()
    rows = [row for row in fixture["contexts"]
            if row["split"] == split and row["stratum"] == stratum]
    unsupported_ids = sorted(row["context_id"] for row in rows)
    for row in rows:
        row["materialization_status"] = "UNSUPPORTED"
        row["unsupported_reason"] = "mutation: wholly unsupported stratum split"
    unsupported = native_preflight.build_preflight(fixture)
    for action in native_preflight.SEMANTIC_ACTIONS:
        gate = unsupported["per_split_stratum_sizing_support_gate"][stratum][split][action]
        assert gate["status"] == "UNSUPPORTED"
        assert gate["expected_context_count"] == 4
        assert gate["supported_context_count"] == 0
        assert gate["unsupported_context_ids"] == unsupported_ids
        assert gate["exact_native_tree_action_hashes_present"] is False


def test_native_parser_attestation_count_binds_emitted_trees() -> None:
    fixture = _read_native_preflight_fixture()
    attestation_path = (ROOT / "research/strategy_generalization/fixtures/"
                        "prospective-economic-factorial-v21-native-action-preflight-1-parser-attestation.json")
    attestation = json.loads(attestation_path.read_bytes())
    attestation["validated_tree_count"] -= 1
    with pytest.raises(ValueError, match="count does not match emitted trees"):
        native_preflight.build_preflight(fixture, attestation)


def test_native_action_preflight_rejects_nearest_size_substitution() -> None:
    fixture_path = (ROOT / "research/strategy_generalization/fixtures/"
                    "prospective-economic-factorial-v21-physical-generation-5.json")
    fixture = json.loads(fixture_path.read_bytes())
    context = fixture["contexts"][0]
    context["stack"] = context["pot"] - 1
    with pytest.raises(ValueError, match="effective stack must exceed the pot"):
        native_preflight.build_native_tree(context)



def test_native_card_ids_follow_the_mpf_adapter_suit_order() -> None:
    """MPF reads snapshot boards as modern card-mask ids (c, d, h, s).

    ``pe_deck_string_to_card`` orders suits h, d, c, s, so following it would
    swap clubs and hearts in every native tree.
    """
    header = (ROOT / "include/poker_eval/core/modern_cardmask.h").read_text()
    suits = {name: int(value) for name, value in re.findall(
        r"#define MODERN_SUIT_(CLUBS|DIAMONDS|HEARTS|SPADES)\s+(\d)", header)}
    assert len(suits) == 4
    for suit, name in zip("cdhs", ("CLUBS", "DIAMONDS", "HEARTS", "SPADES")):
        assert native_preflight.native_card_id("2" + suit) == 13 * suits[name]
        assert native_preflight.native_card_id("A" + suit) == 13 * suits[name] + 12


def test_generation_history_points_at_the_generation_the_generator_writes() -> None:
    fixtures = ROOT / "research/strategy_generalization/fixtures"
    history_path = fixtures / (
        "prospective-economic-factorial-v21-physical-generation-history.json"
    )
    history = json.loads(history_path.read_bytes())
    generations = history["generations"]
    assert [item["generation"] for item in generations] == list(
        range(1, len(generations) + 1)
    )
    current = generations[-1]
    output = fixture_generator.OUTPUT
    assert history["current_generation"] == current["generation"]
    assert history["current_artifact_id"] == current["artifact_id"] == output.name
    assert current["artifact_sha256"] == hashlib.sha256(output.read_bytes()).hexdigest()
    assert "supersession_reason" not in current
    assert all(item.get("supersession_reason") for item in generations[:-1])
    detached = history_path.with_suffix(history_path.suffix + ".sha256").read_text().split()
    assert detached == [hashlib.sha256(history_path.read_bytes()).hexdigest(),
                        history_path.name]


def test_committed_nut_labels_hold_against_hero_compatible_opponents() -> None:
    """Non-nut gates compare against board-wide nuts, so check the committed rows.

    A hero blocking every stronger holding would be labelled non-nut although
    no compatible opponent can beat it.
    """
    document = json.loads(fixture_generator.OUTPUT.read_bytes())
    nut_strata = {"nut_flush", "nut_straight", "straight_flush"}
    non_nut_strata = {"non_nut_flush", "non_nut_straight", "strong_non_nut"}
    checked = 0
    for row in document["contexts"]:
        if row["stratum"] not in nut_strata | non_nut_strata:
            continue
        board = tuple(row["board"][index:index + 2] for index in range(0, 10, 2))
        hero = tuple(row["hero_hand"][index:index + 2] for index in range(0, 8, 2))
        unbeaten = (physical.independent_best_hand(hero, board) >=
                    physical.independent_compatible_nuts(board, hero))
        assert unbeaten is (row["stratum"] in nut_strata), row["context_id"]
        checked += 1
    assert checked == 72
