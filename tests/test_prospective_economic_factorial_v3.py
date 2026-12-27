from __future__ import annotations

import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import development_action_profile_eval as evaluator
from generate_prospective_economic_v3_factorial import (
    build_fixture,
    independent_omaha_category,
)
from summarize_prospective_economic_v3_development import build_summary


def _hands(range_text: str) -> list[tuple[str, ...]]:
    return [tuple(item.split(":", 1)[0][index:index + 2]
                  for index in range(0, 8, 2))
            for item in range_text.split(",")]


def test_fixture_uses_independent_exact_omaha_category_cross_checks():
    fixture = build_fixture()
    for context in fixture["contexts"]:
        board = [context["board"][index:index + 2] for index in range(0, 10, 2)]
        hero = tuple(context["hero_hand"][index:index + 2] for index in range(0, 8, 2))
        assert independent_omaha_category(hero, board) == context["exact_omaha_category"]
        opponent = _hands(context["opponent_range"])
        assert [independent_omaha_category(hand, board) for hand in opponent] == \
            context["opponent_omaha_categories"]


def test_matched_pairs_share_seed_and_neutral_controls_are_compatible():
    fixture = build_fixture()
    by_id = {row["context_id"]: row for row in fixture["contexts"]}
    for pair in fixture["matched_pairs"]:
        high = by_id[pair["high_removal_context_id"]]
        low = by_id[pair["low_removal_context_id"]]
        assert high["seed"] == low["seed"]
        assert high["opponent_range"] == low["opponent_range"]
        high_hero = {high["hero_hand"][index:index + 2] for index in range(0, 8, 2)}
        low_hero = {low["hero_hand"][index:index + 2] for index in range(0, 8, 2)}
        neutral = [hand for hand in _hands(high["opponent_range"])
                   if hand[0][0] != "T"]
        assert len(neutral) == 3
        assert all(not (set(hand) & high_hero) and not (set(hand) & low_hero)
                   for hand in neutral)


def test_weighted_opponent_range_rank_families_are_disjoint_across_splits():
    fixture = build_fixture()
    signatures: dict[str, set[tuple[str, ...]]] = {}
    for context in fixture["contexts"]:
        split = context["split"]
        signatures.setdefault(split, set()).update(
            tuple(sorted(card[0] for card in hand))
            for hand in _hands(context["opponent_range"])
        )
    splits = list(signatures)
    for index, left in enumerate(splits):
        for right in splits[index + 1:]:
            assert signatures[left].isdisjoint(signatures[right])


def test_frozen_execution_runner_and_native_artifact_hashes_match_protocol():
    result_dir = ROOT / "research" / "strategy_generalization" / "results"
    protocol_path = result_dir / "prospective-economic-factorial-protocol-v3.json"
    run_path = result_dir / "prospective-economic-factorial-v3-native-manifest-v4.json"
    runner_path = ROOT / "research" / "strategy_generalization" / \
        "run_prospective_economic_v3_development_evaluation.py"
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    native_run = json.loads(run_path.read_text(encoding="utf-8"))
    plan = protocol["economic_execution_plan"]
    assert protocol["execution_status"] == "NOT EXECUTED"
    assert plan["runner_source_sha256"] == hashlib.sha256(runner_path.read_bytes()).hexdigest()
    assert plan["development_context_count"] == 5
    assert plan["root_action_ids"] == ["check", "bet:0.5", "bet:1"]
    assert plan["protocol_before_native_references_sha256"] == \
        native_run["protocol_before_native_references_sha256"]
    assert set(protocol["native_artifacts"]) == set(native_run["contexts"])
    for context_id, record in native_run["contexts"].items():
        assert protocol["native_artifacts"][context_id] == {
            "manifest_sha256": record["manifest_sha256"],
            "target_profile_sha256": record["target_profile_sha256"],
        }


def test_development_summary_reproduces_frozen_policy_and_matched_contrasts():
    result_dir = ROOT / "research" / "strategy_generalization" / "results"
    protocol = json.loads((result_dir / "prospective-economic-factorial-protocol-v3.json")
                          .read_text(encoding="utf-8"))
    fixture = json.loads((ROOT / "research" / "strategy_generalization" / "fixtures" /
                          "prospective-economic-factorial-v3.json").read_text(encoding="utf-8"))
    result = json.loads((result_dir /
                         "prospective-economic-factorial-v3-development-evaluation-v1.json")
                        .read_text(encoding="utf-8"))
    summary = build_summary(protocol, fixture, result)
    assert len(summary["detail_rows"]) == 15
    assert len(summary["matched_rows"]) == 6
    assert len(summary["policy_rows"]) == 16
    assert all(abs(float(row["high_minus_low_ev_chips"])) <= 1e-10
               for row in summary["matched_rows"])
    assert all(float(row["high_removal_eligible_mass"]) <
               float(row["low_removal_eligible_mass"])
               for row in summary["matched_rows"])
    policies = {row["policy"]: float(row["equal_context_weighted_mean_ev_chips"])
                for row in summary["policy_summary_rows"]}
    assert policies["strength_only"] == policies["blocker_blind"]
    assert policies["blocker_aware"] > policies["strength_only"]
    assert policies["all_check_reference"] > policies["blocker_aware"]


def test_evaluator_hardening_supersedes_v3_without_editing_frozen_artifacts():
    result_dir = ROOT / "research" / "strategy_generalization" / "results"
    record = json.loads((result_dir /
                         "prospective-economic-factorial-protocol-v3-supersession-1.json")
                        .read_text(encoding="utf-8"))
    protocol_path = ROOT / record["protocol_path"]
    result_path = ROOT / record["development_evaluation_path"]
    assert hashlib.sha256(protocol_path.read_bytes()).hexdigest() == record["protocol_sha256"]
    assert hashlib.sha256(result_path.read_bytes()).hexdigest() == \
        record["development_evaluation_sha256"]
    protocol = json.loads(protocol_path.read_text(encoding="utf-8"))
    superseded = record["superseded_evaluator_source_sha256"]
    assert protocol["evaluation_source_sha256"]["evaluator_source"] == superseded
    result = json.loads(result_path.read_text(encoding="utf-8"))
    assert {row["identities"]["source_sha256"]["evaluator_source"]
            for row in result["results"]} == {superseded}
    current = hashlib.sha256(Path(evaluator.__file__).read_bytes()).hexdigest()
    assert record["replacement_evaluator_source_sha256"] == current != superseded
    assert record["executed_with_replacement_evaluator"] is False
    assert record["status"].startswith("NOT EXECUTABLE")


def test_frozen_v3_development_games_satisfy_the_hardened_context_check():
    strategy_dir = ROOT / "research" / "strategy_generalization"
    protocol = json.loads((strategy_dir / "results" /
                           "prospective-economic-factorial-protocol-v3.json")
                          .read_text(encoding="utf-8"))
    native_run = json.loads((strategy_dir / "results" /
                             "prospective-economic-factorial-v3-native-manifest-v4.json")
                            .read_text(encoding="utf-8"))
    fixture = json.loads((strategy_dir / "fixtures" /
                          "prospective-economic-factorial-v3.json")
                         .read_text(encoding="utf-8"))
    contexts = {row["context_id"]: row for row in fixture["contexts"]}
    assert len(native_run["contexts"]) == 5
    for context_id, record in native_run["contexts"].items():
        manifest_path = ROOT / record["manifest_path"]
        assert hashlib.sha256(manifest_path.read_bytes()).hexdigest() == \
            record["manifest_sha256"]
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        evaluator._validate_context_game(
            contexts[context_id], manifest, record["ranges"], protocol["action_mapping"]
        )


def test_positive_contexts_cannot_reveal_a_blocker_effect():
    positives = [context for context in build_fixture()["contexts"]
                 if not context["context_id"].endswith("-negative")]
    assert len(positives) == 12
    for context in positives:
        board = [context["board"][index:index + 2] for index in range(0, 10, 2)]
        hero_range = _hands(context[f"range{context['hero_seat']}"])
        assert len(hero_range) == 1
        compatible = [hand for hand in _hands(context[f"range{context['opponent_seat']}"])
                      if not set(hand) & set(hero_range[0])]
        assert compatible
        hero_category = independent_omaha_category(hero_range[0], board)
        # Every compatible opponent hand loses, so card removal cannot move showdown value.
        assert all(independent_omaha_category(hand, board) < hero_category
                   for hand in compatible)


def test_development_summary_reports_the_blocker_contrast_as_uninformative():
    results = ROOT / "research/strategy_generalization/results"
    directory = results / "prospective-economic-factorial-v3-development-summary-v1"
    summary = (directory / "development-summary.md").read_bytes()
    manifest = json.loads((directory / "summary-manifest.json").read_bytes())

    assert b"do not support an economic blocker effect" not in summary
    assert b"two independent development board families" not in summary
    assert b"cannot detect a blocker effect" in summary
    assert hashlib.sha256(summary).hexdigest() == manifest["outputs"]["development-summary.md"]
    generator = (ROOT / "research/strategy_generalization/"
                 "summarize_prospective_economic_v3_development.py")
    assert hashlib.sha256(generator.read_bytes()).hexdigest() == manifest["summary_source_sha256"]
