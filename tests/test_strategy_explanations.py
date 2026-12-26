from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research" / "strategy_generalization"))

import strategy_explanations
from strategy_explanations import (
    build_bundle,
    render_detail,
    render_summary,
    validate_bundle,
    verify_evidence,
)


def test_consumer_manifest_links_published_artifacts_and_preserves_historical_status():
    manifest = json.loads(
        (ROOT / "research/strategy_generalization/results/opponent-model-consumer-manifest-v1.json")
        .read_text(encoding="utf-8")
    )
    consumers = {item["pull_request"]: item for item in manifest["consumers"]}
    for number in (705, 706, 713):
        assert (ROOT / consumers[number]["artifact"]).is_file()
    assert consumers[705]["status"] == "NO_FINITE_OPPONENT_MODEL_REFERENCE_IN_CURRENT_ARTIFACT"
    assert consumers[706]["status"] == "NO_FINITE_OPPONENT_MODEL_REFERENCE_IN_CURRENT_ARTIFACT"
    for number in (712, 713):
        assert (ROOT / consumers[number]["supplemental_binding"]).is_file()
        assert consumers[number]["status"] == (
            "SUPPLEMENTAL_BINDING_CREATED_DOWNSTREAM_REPORT_NOT_REGENERATED"
        )


def test_bundle_rejects_non_normalized_action_probabilities():
    bundle = _checked_in_bundle()
    bundle["examples"][0]["target_argmax_probabilities"] = [
        0.0 for _ in bundle["examples"][0]["legal_actions"]
    ]
    with pytest.raises(ValueError, match="action probabilities do not normalize"):
        validate_bundle(bundle)


def test_explanation_bundle_is_deterministic_and_artifact_bound():
    research = ROOT / "research" / "strategy_generalization"
    first = build_bundle(research)
    second = build_bundle(research)
    assert first == second
    verify_evidence(research, first)
    assert render_summary(research, first) == render_summary(research, second)
    assert render_detail(research, first) == render_detail(research, second)
    board = first["context"]["board"].replace(",", "")
    assert {board[index:index + 2] for index in range(0, len(board), 2)} == {
        "Kd", "Ks", "Td", "8h", "3d"
    }
    assert len(first["examples"]) == 8
    assert first["attribution"]["pairwise_ev_audit_max_abs_delta"] == 0.0


def test_stale_context_and_unsupported_quantitative_claims_fail_closed():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    stale = copy.deepcopy(bundle)
    stale["context"]["tree_hash"] = "sha256:" + "0" * 64
    with pytest.raises(ValueError, match="tree hash mismatch"):
        validate_bundle(stale)
    unsupported = copy.deepcopy(bundle)
    unsupported["unsupported"][0]["value"] = 0.0
    with pytest.raises(ValueError, match="cannot carry"):
        validate_bundle(unsupported)


def test_verified_pattern_examples_cover_the_declared_scientific_claims():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    patterns = bundle["verified_patterns"]
    assert patterns["quads_check_then_bet_transfer"]["controlled_root_ev_loss_chips"] == pytest.approx(
        0.4331976069, abs=1e-10
    )
    call_evs = patterns["fold_to_call_counterexample"]["conditional_call_ev_chips"]
    assert all(value < 0 for value in call_evs.values())
    assert patterns["profitable_fixed_opponent_deviation"]["ev_delta_chips"] == pytest.approx(
        8.7118979192, abs=1e-10
    )
    tradeoff = patterns["nominal_ev_and_exploitability_tradeoff"]
    assert tradeoff["target_argmax_ev_chips"] > tradeoff["target_solver_ev_chips"]
    assert tradeoff["target_argmax_nashconv_chips"] > tradeoff["target_solver_nashconv_chips"]
    assert all(row["joint_reach_probability"] == 0.0
               for row in patterns["unreachable_opponent_decisions"]["nodes"])
    assert patterns["finite_constructed_opponent_set"]["population_inference"] is False
    reversal = patterns["node0_full_root_intervention"]
    assert reversal["model_id"] == "check_call_passive_seat0"
    assert reversal["ranking_reversal_verified"] is True
    assert reversal["root_ev_delta_chips"] == pytest.approx(1.55223880597, abs=1e-10)


def test_evidence_digest_tampering_is_rejected(tmp_path: Path):
    research = ROOT / "research" / "strategy_generalization"
    bundle = build_bundle(research)
    staged = tmp_path / "research" / "strategy_generalization"
    source_dir = research / "results" / "fixed-opponent-plo4-v1"
    destination = staged / "results" / "fixed-opponent-plo4-v1"
    destination.mkdir(parents=True)
    for evidence in bundle["evidence"].values():
        relative = Path(evidence["path"])
        source = (source_dir / relative).resolve()
        target = (destination / relative).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(source.read_bytes())
    tampered = next(iter(bundle["evidence"].values()))
    (destination / tampered["path"]).write_text("{}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="digest mismatch"):
        verify_evidence(staged, bundle)


def test_render_rejects_claim_mutation_even_with_valid_evidence():
    research = ROOT / "research" / "strategy_generalization"
    bundle = build_bundle(research)
    forged = copy.deepcopy(bundle)
    forged["attribution"]["root_ev_by_subset_seat1"]["both"] += 1.0
    with pytest.raises(ValueError, match="claims do not match"):
        render_summary(research, forged)


def test_candidate_reach_is_separate_from_baseline_rows():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    row = next(item for item in bundle["examples"]
               if item["node"] == 3 and item["combo"] == "AcAhKcKh")
    assert row["baseline_reach_policy"] == "target solver"
    assert row["candidate_history_reach_probability"]["transferred"] == 0.0
    assert row["candidate_conditional_action_ev_chips"]["transferred"] is None
    assert row["conditional_action_ev_policy"].startswith("target solver baseline rows only")
    assert row["candidate_conditional_action_ev_status"] == "UNAVAILABLE_BASELINE_ROWS_ONLY"
    assert row["candidate_history_reach_probability"]["target_argmax"] > 0.0


def test_explanation_does_not_label_baseline_action_evs_as_candidate_values():
    bundle = build_bundle(ROOT / "research" / "strategy_generalization")
    assert all(row["conditional_action_ev_policy"].startswith(
        "target solver baseline rows only"
    ) for row in bundle["examples"])
    assert all(row["candidate_conditional_action_ev_chips"] == {
        "target_argmax": None, "transferred": None,
    } for row in bundle["examples"])


RESEARCH = ROOT / "research" / "strategy_generalization"
RESULT_DIR = RESEARCH / "results" / "fixed-opponent-plo4-v1"


def _checked_in_bundle() -> dict:
    return json.loads((RESULT_DIR / "strategy-explanation-v1.json").read_text(encoding="utf-8"))


def _stage_evidence(tmp_path: Path, bundle: dict) -> tuple[Path, Path]:
    """Copy every referenced input, keeping its path relative to the results."""
    staged = tmp_path / "research" / "strategy_generalization"
    destination = staged / "results" / "fixed-opponent-plo4-v1"
    destination.mkdir(parents=True)
    for evidence in bundle["evidence"].values():
        target = (destination / evidence["path"]).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((RESULT_DIR / evidence["path"]).resolve().read_bytes())
    return staged, destination


def test_checked_in_bundle_verifies_against_the_committed_evidence():
    bundle = _checked_in_bundle()
    verify_evidence(RESEARCH, bundle)
    assert render_summary(RESEARCH, bundle).startswith(bundle["bundle_id"])
    committed = (RESULT_DIR / "strategy-explanation-v1.json").read_text(encoding="utf-8")
    assert render_detail(RESEARCH, bundle) == committed


def test_evidence_digests_accept_a_crlf_checkout(tmp_path: Path):
    bundle = _checked_in_bundle()
    staged, destination = _stage_evidence(tmp_path, bundle)
    for evidence in bundle["evidence"].values():
        path = (destination / evidence["path"]).resolve()
        path.write_bytes(path.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    verify_evidence(staged, bundle)


def test_combo_order_must_match_the_exported_rows(tmp_path: Path):
    bundle = _checked_in_bundle()
    staged, destination = _stage_evidence(tmp_path, bundle)
    path = destination / bundle["evidence"]["combo_attribution"]["path"]
    attribution = json.loads(path.read_text(encoding="utf-8"))
    attribution["combo_order_seat1"].reverse()
    path.write_text(json.dumps(attribution), encoding="utf-8")
    with pytest.raises(ValueError, match="combo order"):
        build_bundle(staged)


def test_a_claimed_action_that_the_policies_do_not_play_is_rejected():
    bundle = _checked_in_bundle()
    examples = copy.deepcopy(bundle["examples"])
    quads = next(row for row in examples
                 if row["node"] == 0 and row["combo"] == "AcAhKcKh")
    quads["transferred_probabilities"] = quads["target_argmax_probabilities"]
    with pytest.raises(ValueError, match="pattern is not supported"):
        strategy_explanations.require_claimed_actions(
            examples, 0, "AcAhKcKh", "check", "bet:0.5")


def _forge(tmp_path: Path, key: str, mutate) -> Path:
    bundle = _checked_in_bundle()
    staged, destination = _stage_evidence(tmp_path, bundle)
    path = (destination / bundle["evidence"][key]["path"]).resolve()
    document = json.loads(path.read_text(encoding="utf-8"))
    mutate(document)
    path.write_text(json.dumps(document), encoding="utf-8")
    return staged


def _foreign_root_reference(document):
    row = next(item for item in document["results"] if item["label"] == "target_solver-seat1")
    row["candidate_policy_hash"] = "sha256:" + "0" * 64


def _foreign_complete_reference(document):
    document["results"]["target_solver"]["policy_hash"] = "sha256:" + "0" * 64


def _foreign_blocker_row(seat, arm):
    def mutate(document):
        row = next(item for item in document["rows"]
                   if item["hero_seat"] == seat and item["arm"] == arm)
        row["strategy_hash"] = "sha256:" + "0" * 64
    return mutate


def _foreign_row_ranges(document):
    profile = next(item for item in document["profiles"]
                   if item["profile_id"] == "plo4-solver-two-raise-1")
    profile["ranges"].reverse()


def _foreign_row_source(document):
    profile = next(item for item in document["profiles"]
                   if item["profile_id"] == "plo4-solver-two-raise-1")
    profile["source_profile"]["strategy_hash"] = "sha256:" + "0" * 64


def _foreign_row_tree(document):
    profile = next(item for item in document["profiles"]
                   if item["profile_id"] == "plo4-solver-two-raise-1")
    profile["tree"]["hash"] = "sha256:" + "0" * 64


def _foreign_policy_content(document):
    decision = next(row for row in document["decisions"] if len(row["probabilities"]) > 1)
    decision["probabilities"][0][0] = 0.123456789


@pytest.mark.parametrize("key", ["reference", "target_argmax", "transfer"])
def test_policy_content_must_match_declared_hash(tmp_path: Path, key):
    with pytest.raises(ValueError, match="policy content hash mismatch"):
        build_bundle(_forge(tmp_path, key, _foreign_policy_content))


@pytest.mark.parametrize("key, mutate, message", [
    ("root_certificates", _foreign_root_reference, "root certificate policy provenance"),
    ("complete_profile_certificates", _foreign_complete_reference, "complete profile certificate"),
    ("blocker_certificates", _foreign_blocker_row(1, "A"), "blocker certificate policy"),
    ("blocker_certificates", _foreign_blocker_row(0, "D"), "blocker certificate policy"),
    ("rows", _foreign_row_ranges, "ordered ranges"),
    ("rows", _foreign_row_source, "row source strategy"),
    ("rows", _foreign_row_tree, "tree hashes"),
])
def test_bundle_rejects_evidence_about_another_policy(tmp_path: Path, key, mutate, message):
    with pytest.raises(ValueError, match=message):
        build_bundle(_forge(tmp_path, key, mutate))


def test_bundle_states_that_the_reference_is_not_an_equilibrium():
    bundle = _checked_in_bundle()
    tradeoff = bundle["verified_patterns"]["nominal_ev_and_exploitability_tradeoff"]
    assert tradeoff["target_solver_nashconv_chips"] > 1.0
    assert any("not an equilibrium" in line for line in bundle["validity_boundaries"])


def _foreign_passive_profile(document):
    profile = document["opponent_model_policy_documents"]["check_call_passive_seat0"]
    _foreign_policy_content(profile)


def _foreign_passive_certificate(field):
    def mutate(document):
        certificate = document["native_certification"]["profiles"][
            "target_category_argmax__vs__check_call_passive_seat0"
        ]
        certificate[field] = "sha256:" + "0" * 64
    return mutate


@pytest.mark.parametrize("mutate", [
    _foreign_passive_profile,
    _foreign_passive_certificate("candidate_policy_hash"),
    _foreign_passive_certificate("opponent_policy_hash"),
    _foreign_passive_certificate("combined_policy_hash"),
])
def test_passive_evidence_binds_actual_profile_and_native_certificate(tmp_path, mutate):
    staged = _forge(tmp_path, "opponent_robustness", mutate)
    with pytest.raises(ValueError, match="passive.*provenance"):
        build_bundle(staged)
