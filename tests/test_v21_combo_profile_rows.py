from __future__ import annotations

import copy
import itertools
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import bind_v21_combo_profile_rows as binder


def _inputs() -> tuple[dict, dict, dict, dict]:
    fixture = json.loads(binder.FIXTURE_PATH.read_bytes())
    native = json.loads(binder.NATIVE_PATH.read_bytes())
    context = next(row for row in fixture["contexts"] if row["split"] == "development")
    native_context = next(row for row in native["contexts"]
                          if row["context_id"] == context["context_id"])
    range_identity = {
        "hero_seat": context["hero_seat"],
        "hero_range": context[f"range{context['hero_seat']}_rows"],
        "opponent_range": context[f"range{1 - context['hero_seat']}_rows"],
    }
    hand = context[f"range{context['hero_seat']}_rows"][0]["hand"]
    cards_mask = f"0x{binder._mask(hand):016x}"
    profile = {
        "schema": "pe-v21-combo-policy-source/v1",
        "context_id": context["context_id"],
        "source_profile_id": "test-source-policy-r1",
        "actor_seat": context["hero_seat"],
        "first_to_act": context["first_to_act"],
        "board": context["board"],
        "action_history_identity": context["action_history_identity"],
        "root_node_id": native_context["tree"]["root"],
        "tree_sha256": native_context["tree_sha256"],
        "action_map_sha256": native_context["action_map_sha256"],
        "range_identity_sha256": binder._canonical_sha(range_identity),
        "ordered_actions": [action["native_action_id"]
                            for action in native_context["action_map"]],
        "combo_columns": [{"cards_mask": cards_mask, "source_column": 0}],
        "action_probability_vectors": [[1.0, *([0.0] * (len(native_context["action_map"]) - 1))]],
    }
    return profile, fixture, native, native_context


def test_binds_explicit_combo_and_probability_column_to_context() -> None:
    profile, fixture, native, _ = _inputs()
    bound = binder.bind_profile_rows(profile, fixture, native, "a" * 64)
    assert bound["status"] == "BOUND_DEVELOPMENT_SOURCE_POLICY"
    assert bound["source_artifact_sha256"] == "a" * 64
    assert bound["ordered_actions"][0] == "CALL"
    context = next(row for row in fixture["contexts"]
                   if row["context_id"] == profile["context_id"])
    assert bound["context_sha256"] == binder._canonical_sha(context)
    row = bound["per_combo_root_policy"][0]
    assert row["cards_mask"] == profile["combo_columns"][0]["cards_mask"]
    assert row["source_column"] == 0
    assert row["action_probabilities"][0] == 1.0


def test_rejects_missing_or_incomplete_combo_identity() -> None:
    profile, fixture, native, _ = _inputs()
    profile.pop("combo_columns")
    with pytest.raises(binder.ComboProfileError, match="explicit combo columns"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    profile["combo_columns"][0]["source_column"] = 1
    with pytest.raises(binder.ComboProfileError, match="complete permutation"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_rejects_wrong_actor_actions_root_and_probability_vectors() -> None:
    profile, fixture, native, native_context = _inputs()
    profile["actor_seat"] = 1 - profile["actor_seat"]
    with pytest.raises(binder.ComboProfileError, match="actor must match"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    profile["actor_seat"] = float(profile["actor_seat"])
    with pytest.raises(binder.ComboProfileError, match="actor must match"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    profile["ordered_actions"][0] = "RAISE_25"
    with pytest.raises(binder.ComboProfileError, match="action order"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, native_context = _inputs()
    profile["root_node_id"] = "wrong-root"
    with pytest.raises(binder.ComboProfileError, match="root node"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    profile["action_history_identity"] = "wrong-history"
    with pytest.raises(binder.ComboProfileError, match="board or action history"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, native_context = _inputs()
    profile["action_probability_vectors"][0] = [0.2] * len(native_context["action_map"])
    with pytest.raises(binder.ComboProfileError, match="sum to one"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_rejects_duplicate_combo_columns_and_outcome_split() -> None:
    profile, fixture, native, _ = _inputs()
    profile["combo_columns"].append(copy.deepcopy(profile["combo_columns"][0]))
    profile["action_probability_vectors"].append(profile["action_probability_vectors"][0])
    with pytest.raises(binder.ComboProfileError, match="cover every"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    fixture["contexts"][0]["split"] = "validation"
    with pytest.raises(binder.ComboProfileError, match="development contexts"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_reconstructs_native_tree_and_action_map_instead_of_trusting_hash_fields() -> None:
    profile, fixture, native, _ = _inputs()
    native = copy.deepcopy(native)
    row = next(item for item in native["contexts"]
               if item["context_id"] == profile["context_id"])
    row["tree"]["nodes"][0]["round_contrib"] = [0, 0]
    with pytest.raises(binder.ComboProfileError, match="reconstructed context"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    native = copy.deepcopy(native)
    row = next(item for item in native["contexts"]
               if item["context_id"] == profile["context_id"])
    row["tree_sha256"] = "0" * 64
    row["action_map_sha256"] = "1" * 64
    profile["tree_sha256"] = "0" * 64
    profile["action_map_sha256"] = "1" * 64
    with pytest.raises(binder.ComboProfileError, match="reconstructed context"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)

    profile, fixture, native, _ = _inputs()
    native = copy.deepcopy(native)
    row = next(item for item in native["contexts"]
               if item["context_id"] == profile["context_id"])
    action = next(item for item in row["action_map"]
                  if item["semantic_action_id"] == "RAISE_25")
    action["native_action_id"] = "RAISE_33"
    profile["ordered_actions"][1] = "RAISE_33"
    with pytest.raises(binder.ComboProfileError, match="reconstructed context"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_rejects_first_actor_mismatch_with_reconstructed_root() -> None:
    profile, fixture, native, _ = _inputs()
    profile["first_to_act"] = 1 - profile["first_to_act"]
    with pytest.raises(binder.ComboProfileError, match="first-to-act"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_reversed_explicit_source_columns_keep_their_combo_probabilities() -> None:
    profile, fixture, native, _ = _inputs()
    context = copy.deepcopy(next(row for row in fixture["contexts"]
                                 if row["context_id"] == profile["context_id"]))
    board_cards = {context["board"][offset:offset + 2] for offset in range(0, 10, 2)}
    hero_key = f"range{context['hero_seat']}_rows"
    first_hand = context[hero_key][0]["hand"]
    first_cards = {first_hand[offset:offset + 2] for offset in range(0, 8, 2)}
    deck = [rank + suit for suit in binder.SUITS for rank in binder.RANKS]
    second_hand = "".join(next(itertools.combinations(
        [card for card in deck if card not in board_cards | first_cards], 4
    )))
    context[hero_key].append({"hand": second_hand, "weight": "1"})
    fixture = {**fixture, "contexts": [context]}
    tree = binder.preflight.build_native_tree(context)
    native_parts = binder.preflight.build_action_map(context, tree)
    native_context = {
        "context_id": context["context_id"],
        "split": context["split"],
        "stratum": context["stratum"],
        "board_family_id": context["board_family_id"],
        "status": "SUPPORTED_STRUCTURAL_PREFLIGHT",
        **native_parts,
    }
    native = {
        "parent_fixture_sha256": binder.preflight.sha256(fixture),
        "contexts": [native_context],
    }
    first_mask = binder._mask(first_hand)
    second_mask = binder._mask(second_hand)
    profile.update({
        "board": context["board"],
        "action_history_identity": context["action_history_identity"],
        "first_to_act": context["first_to_act"],
        "root_node_id": tree["root"],
        "tree_sha256": native_parts["tree_sha256"],
        "action_map_sha256": native_parts["action_map_sha256"],
        "range_identity_sha256": binder._canonical_sha({
            "hero_seat": context["hero_seat"],
            "hero_range": context[hero_key],
            "opponent_range": context[f"range{1 - context['hero_seat']}_rows"],
        }),
        "ordered_actions": [action["native_action_id"]
                            for action in native_parts["action_map"]],
        "combo_columns": [
            {"cards_mask": f"0x{second_mask:016x}", "source_column": 0},
            {"cards_mask": f"0x{first_mask:016x}", "source_column": 1},
        ],
        "action_probability_vectors": [
            [0.0, 1.0, 0.0, 0.0, 0.0, 0.0],
            [1.0, 0.0, 0.0, 0.0, 0.0, 0.0],
        ],
    })
    bound = binder.bind_profile_rows(profile, fixture, native, "b" * 64)
    rows_by_mask = {int(row["cards_mask"], 16): row
                    for row in bound["per_combo_root_policy"]}
    assert rows_by_mask[first_mask]["source_column"] == 1
    assert rows_by_mask[first_mask]["action_probabilities"] == [1, 0, 0, 0, 0, 0]
    assert rows_by_mask[second_mask]["source_column"] == 0
    assert rows_by_mask[second_mask]["action_probabilities"] == [0, 1, 0, 0, 0, 0]

    profile, fixture, native, _ = _inputs()
    fixture = copy.deepcopy(fixture)
    native = copy.deepcopy(native)
    context = next(row for row in fixture["contexts"]
                   if row["context_id"] == profile["context_id"])
    context["first_to_act"] = 1 - context["first_to_act"]
    native["parent_fixture_sha256"] = binder.preflight.sha256(fixture)
    with pytest.raises(binder.ComboProfileError, match="first-to-act"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)


def test_oversized_numeric_values_raise_adapter_error() -> None:
    profile, fixture, native, _ = _inputs()
    profile["action_probability_vectors"][0][0] = 10 ** 400
    with pytest.raises(binder.ComboProfileError, match="representable"):
        binder.bind_profile_rows(profile, fixture, native, "a" * 64)
