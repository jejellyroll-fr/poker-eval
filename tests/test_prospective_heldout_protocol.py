import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))

import freeze_prospective_heldout as freeze_protocol
import run_frozen_heldout_baselines as frozen_runner
from freeze_prospective_heldout import build_plan, validate_frozen_protocol
from run_frozen_heldout_baselines import _baseline, validate_frozen_plan
from solver_profiles import validate_certificate, validate_fixture


def test_frozen_plan_uses_new_suit_distinct_boards_and_zero_tuning():
    plan = build_plan()
    assert plan["freeze_before_solver_run_and_candidate_selection"] is True
    assert plan["candidate_generation"]["tuning_budget"] == 0
    assert [context["split"] for context in plan["contexts"]] == ["held_out", "held_out"]
    assert len({context["board_key"] for context in plan["contexts"]}) == 2
    assert len({context["tree_spec_sha256"] for context in plan["contexts"]}) == 2


def test_frozen_plan_rejects_reordered_equivalent_historical_ranges(tmp_path, monkeypatch):
    fixture_path = tmp_path / "fixtures" / "prospective.json"
    fixture_path.parent.mkdir()
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json").read_text())
    fixture_path.write_text(json.dumps(fixture))
    first_range = fixture["profiles"][0]["range0"]
    historical_range = []
    for entry in first_range.split(","):
        hand, weight = entry.split(":")
        historical_hand = "".join(hand[index:index + 2] for index in (6, 4, 2, 0))
        historical_range.append(f"{historical_hand}:{float(weight):.1f}")
    old_fixture = {
        "profiles": [{"board": "AcKdQhJs2c", "range0": ",".join(reversed(historical_range)),
                      "range1": "AsAhKsKh:1"}]
    }
    (fixture_path.parent / "historical.json").write_text(json.dumps(old_fixture))
    monkeypatch.setattr(freeze_protocol, "FIXTURE_PATH", fixture_path)
    monkeypatch.setattr(freeze_protocol, "RESEARCH", fixture_path.parent.parent)
    with pytest.raises(ValueError, match="prospective range"):
        build_plan()


def test_frozen_plan_rejects_suit_isomorphic_boards_within_fixture(tmp_path, monkeypatch):
    fixture_path = tmp_path / "fixtures" / "prospective.json"
    fixture_path.parent.mkdir()
    fixture = json.loads((ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json").read_text())
    fixture["profiles"][1]["board"] = "Ad8c6h4s2d"
    fixture_path.write_text(json.dumps(fixture))
    monkeypatch.setattr(freeze_protocol, "FIXTURE_PATH", fixture_path)
    monkeypatch.setattr(freeze_protocol, "RESEARCH", fixture_path.parent.parent)
    with pytest.raises(ValueError, match="suit-isomorphic"):
        build_plan()


@pytest.mark.parametrize("mutation", ["unfrozen", "candidate_status", "candidate_family", "context_spec"])
def test_runner_rejects_protocol_changes_before_tools_or_output(tmp_path, monkeypatch, mutation):
    protocol = copy.deepcopy(build_plan())
    if mutation == "unfrozen":
        protocol["freeze_before_solver_run_and_candidate_selection"] = False
    elif mutation == "candidate_status":
        protocol["candidate_generation"]["status"] = "RUN"
    elif mutation == "candidate_family":
        protocol["candidate_generation"]["candidate_families_frozen_before_run"] = ["argmax"]
    else:
        protocol["contexts"][0]["tree_spec_sha256"] = "0" * 64
    protocol_path = tmp_path / f"{mutation}.json"
    protocol_path.write_text(json.dumps(protocol))
    output_path = tmp_path / "must-not-be-created"

    def forbidden_tool_call(*args, **kwargs):
        raise AssertionError("runner invoked a native tool before rejecting the protocol")

    monkeypatch.setattr(frozen_runner, "_run_json", forbidden_tool_call)
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    with pytest.raises(ValueError, match="protocol|candidate|freeze"):
        frozen_runner.run(fixture_path, tmp_path / "lane", tmp_path / "certifier",
                          output_path, protocol_path)
    assert not output_path.exists()


def test_baseline_policies_do_not_depend_on_action_ev_or_solver_frequencies():
    profile = {
        "schema": "pe-plo4-frozen-strategy/v1",
        "tree_hash": "sha256:tree",
        "range_hashes": ["sha256:r0", "sha256:r1"],
        "board": ["As", "Kd", "Qc", "Jh", "2s"],
        "combo_width": 2,
        "averaging": "average_policy",
        "quantization": "float64",
        "decisions": [{
            "action_ids": ["check", "bet:0.5", "call", "fold"],
            "node": 0,
            "path": "r",
            "player": 0,
            "probabilities": [[0.2, 0.1], [0.7, 0.8], [0.05, 0.05], [0.05, 0.05]],
        }],
    }
    always_check = _baseline(profile, "always_check")
    bet_half = _baseline(profile, "bet_half_when_legal")
    assert always_check["decisions"][0]["probabilities"] == [[1.0, 1.0], [0.0, 0.0], [0.0, 0.0], [0.0, 0.0]]
    assert bet_half["decisions"][0]["probabilities"] == [[0.0, 0.0], [1.0, 1.0], [0.0, 0.0], [0.0, 0.0]]


def test_changed_frozen_plan_is_rejected_even_when_fixture_hash_is_unchanged():
    plan = build_plan()
    changed = json.loads(json.dumps(plan))
    changed["acceptance"]["require_exact_best_response_certificate"] = False
    assert changed["fixture_sha256"] == plan["fixture_sha256"]
    with pytest.raises(ValueError, match="differs from the plan rebuilt"):
        validate_frozen_plan(changed, ROOT / plan["fixture_path"])


@pytest.mark.parametrize("field", ["population_claim", "checkpoint_lineage_status", "unexpected_field"])
def test_runner_rejects_drift_in_fields_outside_the_explicit_checks(tmp_path, monkeypatch, field):
    protocol = copy.deepcopy(build_plan())
    protocol[field] = "changed after the freeze"
    protocol_path = tmp_path / "drifted.json"
    protocol_path.write_text(json.dumps(protocol))
    output_path = tmp_path / "must-not-be-created"

    def forbidden_tool_call(*args, **kwargs):
        raise AssertionError("runner invoked a native tool before rejecting the protocol")

    monkeypatch.setattr(frozen_runner, "_run_json", forbidden_tool_call)
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    with pytest.raises(ValueError, match="differs from the plan rebuilt"):
        frozen_runner.run(fixture_path, tmp_path / "lane", tmp_path / "certifier",
                          output_path, protocol_path)
    assert not output_path.exists()


def test_checked_in_protocol_is_reproduced_by_the_generator():
    protocol_path = ROOT / "research/strategy_generalization/results/heldout-prospective-protocol-v1.json"
    assert json.loads(protocol_path.read_text()) == build_plan()


@pytest.mark.parametrize("field,value", [("mode", "approximate"), ("guarantee", "heuristic")])
def test_certificate_validator_rejects_non_exact_mode_or_guarantee(field, value):
    certificate = {
        "schema": "pe-plo4-tree-certification/v1",
        "verdict": "certified",
        "converged": True,
        "mode": "exact",
        "guarantee": "nash",
        "tree_hash": "tree",
        "strategy_hash": "strategy",
        "range_hashes": ["range0", "range1"],
        "board": "AsKdQcJh2s",
        "exactness_scope": {
            "br_mode": "exact_best_response",
            "all_legal_deviations": True,
        },
        "nashconv": {"chips": 2.0},
        "exploitability": {"chips": 1.0},
        "br_gap": {"chips": [1.0, 1.0]},
    }
    certificate[field] = value
    with pytest.raises(ValueError, match="exact mode with Nash guarantee"):
        validate_certificate(
            certificate,
            expected_tree_hash="tree",
            expected_strategy_hash="strategy",
            expected_range_hashes=["range0", "range1"],
            board="AsKdQcJh2s",
            label="test certificate",
        )


def test_checked_in_report_has_fresh_certified_outputs_and_no_generalization_claim():
    report_path = ROOT / "research/strategy_generalization/results/prospective-heldout-v1/heldout-baseline-report-v1.json"
    report = json.loads(report_path.read_text())
    assert report["status"] == (
        "FIXED_POLICY_NUMERIC_EVIDENCE_SOLVER_CONVERGENCE_INCONCLUSIVE_CANDIDATE_GENERALIZATION_UNSUPPORTED"
    )
    assert "do not certify" in report["certificate_semantics"]
    assert len(report["profiles"]) == 2
    assert report["tool_sha256"]["pe_plo4_lane_a"]
    for profile in report["profiles"]:
        assert profile["split"] == "held_out"
        assert profile["source_certificate"]["converged"] is True
        assert profile["target_reached"] is False
        assert profile["solver_convergence_status"] == "INCONCLUSIVE"
        assert profile["source_policy_equilibrium_claim"] is False
        assert len(profile["source_certificate_sha256"]) == 64
        for result in profile["candidate_results"].values():
            assert result["certificate"]["converged"] is True
            assert result["equilibrium_claim"] is False
            assert result["assessment_scope"] == "exact_fixed_policy_best_response_and_nashconv"
            assert result["artifact_sha256"]
            assert len(result["certificate_sha256"]) == 64
    markdown = " ".join(report_path.with_suffix(".md").read_text().split())
    assert "No solver stopping target was configured" in markdown
    assert "it does not mean a configured target was attempted and missed" in markdown


def test_checked_in_protocol_matches_its_fixture_context_declarations():
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    protocol_path = ROOT / "research/strategy_generalization/results/heldout-prospective-protocol-v1.json"
    fixture_bytes = fixture_path.read_bytes()
    protocol = json.loads(protocol_path.read_text())
    validated = validate_frozen_protocol(
        protocol, json.loads(fixture_bytes), hashlib.sha256(fixture_bytes).hexdigest(),
        fixture_path.relative_to(ROOT).as_posix(),
    )
    assert validated is protocol


@pytest.mark.parametrize("key,message", [
    ("board", "board already appears in a historical fixture"),
    ("range0", "range text already appears in a historical fixture"),
])
def test_historical_overlap_check_reads_nested_fixture_layouts(tmp_path, monkeypatch, key, message):
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    reused = json.loads(fixture_path.read_text())["profiles"][0][key]
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "nested.json").write_text(
        json.dumps({"contexts": [{"source_campaign": {key: reused}}]}))
    monkeypatch.setattr(freeze_protocol, "RESEARCH", tmp_path)
    with pytest.raises(ValueError, match=message):
        build_plan(fixture_path)


@pytest.mark.parametrize("separator", [",", " ", ", "])
def test_board_identity_ignores_card_separators(separator):
    board = "3dTdKd8hKs"
    separated = separator.join(board[index:index + 2] for index in range(0, len(board), 2))
    assert freeze_protocol._board_key(separated) == freeze_protocol._board_key(board)


def test_historical_overlap_check_reads_separated_boards(tmp_path, monkeypatch):
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    board = json.loads(fixture_path.read_text())["profiles"][0]["board"]
    (tmp_path / "fixtures").mkdir()
    (tmp_path / "fixtures" / "separated.json").write_text(json.dumps(
        {"profiles": [{"board": ",".join(board[i:i + 2] for i in range(0, len(board), 2))}]}))
    monkeypatch.setattr(freeze_protocol, "RESEARCH", tmp_path)
    with pytest.raises(ValueError, match="board already appears in a historical fixture"):
        build_plan(fixture_path)


@pytest.mark.parametrize("profile_id", ["../outside", "/absolute", "a/b", r"a\b", ".."])
def test_fixture_rejects_profile_ids_that_escape_output_directory(profile_id):
    fixture_path = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    fixture = json.loads(fixture_path.read_text())
    fixture["profiles"][0]["profile_id"] = profile_id
    with pytest.raises(ValueError, match="profile_id"):
        validate_fixture(fixture)


def test_freeze_rejects_private_cards_on_board(tmp_path, monkeypatch):
    original = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    fixture = json.loads(original.read_text())
    fixture["profiles"][0]["range0"] = "AcAsKsQs:1"
    fixture_path = tmp_path / "fixtures" / "prospective.json"
    fixture_path.parent.mkdir()
    fixture_path.write_text(json.dumps(fixture))
    monkeypatch.setattr(freeze_protocol, "RESEARCH", tmp_path)
    with pytest.raises(ValueError, match="board"):
        build_plan(fixture_path)


@pytest.mark.parametrize("range0,range1", [
    ("AsKsQsJs:0", "AdKdQdJd:1"),
    ("AsKsQsJs:1", "AsKdQdJd:1"),
])
def test_freeze_rejects_zero_compatible_joint_mass(tmp_path, monkeypatch, range0, range1):
    original = ROOT / "research/strategy_generalization/fixtures/prospective-heldout-plo4-v1.json"
    fixture = json.loads(original.read_text())
    fixture["profiles"][0].update(range0=range0, range1=range1)
    fixture_path = tmp_path / "fixtures" / "prospective.json"
    fixture_path.parent.mkdir()
    fixture_path.write_text(json.dumps(fixture))
    monkeypatch.setattr(freeze_protocol, "RESEARCH", tmp_path)
    with pytest.raises(ValueError, match="positive joint mass"):
        build_plan(fixture_path)
