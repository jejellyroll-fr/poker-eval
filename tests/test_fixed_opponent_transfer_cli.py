from __future__ import annotations

import copy
import hashlib
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
STRATEGY = ROOT / "research" / "strategy_generalization"
RESULTS = STRATEGY / "results"
BUNDLE = RESULTS / "fixed-opponent-plo4-v1"
sys.path.insert(0, str(STRATEGY))

import fixed_opponent_profile_eval as evaluator
import fixed_opponent_transfer_cli as cli
import solver_profile_rows as rows_export
from policy_artifacts import persist_policy_artifacts
from solver_profiles import SolverProfileError

SOURCE_REPORT = RESULTS / "solver-profile-rows-plo4-v4.json"
TARGET_REPORT = RESULTS / "solver-profile-rows-plo4-v3.json"
TARGET_FIXTURE = STRATEGY / "fixtures" / "solver-plo4-profile-rows-v3.json"
MANIFEST = BUNDLE / "plo4-solver-two-raise-1-tree-manifest.json"
TARGET_ID = "plo4-solver-two-raise-1"
SOURCE_ID = "plo4-solver-flush-quads-0"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def _arguments(output: Path, extra: list[str]) -> list[str]:
    return [
        "--certify", "/nonexistent",
        "--manifest", str(MANIFEST),
        "--target-profile", str(BUNDLE / "plo4-solver-two-raise-1-source-profile.json"),
        "--target-seat", "0", "--range0", "unused", "--range1", "unused",
        "--output-dir", str(output), "--label", "test",
        *extra,
    ]


def _transfer(strategy: str) -> list[str]:
    extra = [
        "--transfer-source-rows", str(SOURCE_REPORT),
        "--transfer-source-profile-id", SOURCE_ID,
        "--transfer-target-rows", str(TARGET_REPORT),
        "--transfer-target-profile-id", TARGET_ID,
        "--mapping-strategy", strategy,
    ]
    if strategy == "certified-decision-signature":
        extra += ["--mapping-plan",
                  str(STRATEGY / "fixtures" / "solver-complete-policy-transfer-v1.json")]
    return extra


@pytest.mark.parametrize(("extra", "generated", "committed"), [
    ([
        "--identity-source-rows", str(SOURCE_REPORT),
        "--identity-source-profile-id", SOURCE_ID,
        "--identity-target-rows", str(TARGET_REPORT),
        "--identity-target-profile-id", TARGET_ID,
    ], "identity-node-id-transfer-profile.json",
     "v4-profile0-to-v3-profile1-identity-identity_source_row_argmax-profile.json"),
    (_transfer("certified-decision-signature"),
     "certified-decision-signature-transfer-profile.json",
     "v4-profile0-to-v3-profile1-certified_transfer-profile.json"),
    ([
        "--target-fit-argmax-rows", str(TARGET_REPORT),
        "--target-fit-argmax-profile-id", TARGET_ID,
    ], "target-fit-made-category-argmax-profile.json",
     "target-fit-made-category-argmax-profile.json"),
])
def test_exported_reports_regenerate_the_committed_candidates(
        tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
        extra: list[str], generated: str, committed: str):
    # Certification needs the native binary; candidate generation does not.
    monkeypatch.setattr(evaluator, "evaluate_candidate", lambda **_: {})
    assert cli.main(_arguments(tmp_path, extra)) == 0
    assert _load(tmp_path / generated) == _load(BUNDLE / committed)


def test_evaluator_alone_still_rejects_reports_without_context(
        tmp_path: Path, capsys: pytest.CaptureFixture):
    extra = _transfer("certified-decision-signature")
    assert evaluator.main(_arguments(tmp_path, extra)) == 2
    assert "game_context_missing" in capsys.readouterr().err


def _reorder(profile: dict) -> None:
    node = profile["nodes"][0]
    node["rows"].reverse()
    text = rows_export.rows_csv_text(node["rows"]).encode()
    node["rows_csv_sha256"] = "sha256:" + hashlib.sha256(text).hexdigest()


@pytest.mark.parametrize(("mutate_report", "mutate_fixture", "message"), [
    (lambda p: p["nodes"][3]["rows"][0]["conditional_action_ev"].reverse(),
     None, "rows_csv_sha256"),
    (_reorder, None, "range combo order"),
    (None, lambda s: s.update(board="Ah9d7s5c2h"), "board differs"),
    (None, lambda s: s.update(pot=s["pot"] + 1), "tree manifest"),
    (None, lambda s: s.update(stack=s["stack"] + 1), "tree manifest"),
    (None, lambda s: s.update(range0=s["range0"].replace(":0.5", ":0.25")),
     "range0 differs"),
    (None, lambda s: s.update(range0=s["range0"].replace(":0.5", ":2")
                              .replace(":2,7c", ":0.5,7c")),
     "exported reach at r/"),
    (None, lambda s: s.update(range1=s["range1"].replace("KcKh:1", "KcKh:2")
                              .replace("JdJh:2", "JdJh:1")),
     "exported reach at r"),
])
def test_context_that_does_not_match_the_evidence_is_rejected(
        tmp_path: Path, mutate_report, mutate_fixture, message: str):
    report, fixture = _load(TARGET_REPORT), _load(TARGET_FIXTURE)
    for entries, mutate in ((report["profiles"], mutate_report),
                            (fixture["profiles"], mutate_fixture)):
        if mutate is not None:
            mutate(next(e for e in entries if e["profile_id"] == TARGET_ID))
    report_path, fixture_path = tmp_path / "rows.json", tmp_path / "fixture.json"
    report_path.write_text(json.dumps(report), encoding="utf-8")
    fixture_path.write_text(json.dumps(fixture), encoding="utf-8")
    with pytest.raises(SolverProfileError, match=message):
        cli.report_with_context(report_path, TARGET_ID, fixture_path, _load(MANIFEST))


def test_complete_policy_artifacts_reject_non_finite_numbers(tmp_path: Path):
    manifest = _load(MANIFEST)
    profile = copy.deepcopy(_load(BUNDLE / "plo4-solver-two-raise-1-source-profile.json"))
    profile["decisions"][0]["probabilities"][0][0] = float("nan")
    with pytest.raises(ValueError, match="JSON compliant"):
        persist_policy_artifacts(tmp_path, "nan", manifest=manifest,
                                 profiles={"source": profile})
    assert list(tmp_path.iterdir()) == []


def test_erratum_states_the_true_certified_transfer_hash():
    root_report = _load(BUNDLE / "fixed-opponent-root-ev-plo4-v2.json")
    matched = _load(RESULTS / "matched-fit-transfer-plo4-v1.json")
    certified = root_report["certified_transfer_policy_hash"]
    assert matched["certification_artifact"]["target_strategy_hash"] == certified
    erratum = (STRATEGY / "fixed-opponent-root-ev.md").read_text(encoding="utf-8")
    erratum = erratum.split("## Erratum", 1)[1]
    assert "complete_transfer_strategy_hash_matches" in erratum
    assert certified in erratum
