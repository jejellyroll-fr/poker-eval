import hashlib
import json
import os
import subprocess
from pathlib import Path

import pytest

LANE = os.environ.get("PE_PLO4_LANE_A")
pytestmark = pytest.mark.skipif(not LANE, reason="native lane binary not configured")


def test_native_turn_average_policy_rows_are_exported(tmp_path: Path):
    output = tmp_path / "turn-policy.json"
    completed = subprocess.run(
        [
            LANE,
            "--board", "Ac8s6d4h",
            "--combos", "32",
            "--iterations", "2",
            "--exploitability-interval", "2",
            "--seed", "9201",
            "--turn-policy-export", str(output),
            "--output", str(tmp_path / "lane-report.json"),
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 0, completed.stderr

    export = json.loads(output.read_text())
    assert export["schema"] == "pe-plo4-turn-average-policy-rows/v1"
    assert export["producer_status"] == "native_solver_export"
    assert export["scope"] == "fixed_bet_turn_state_check_bet_fold_call"
    assert export["board"] == "Ac8s6d4h"
    assert export["solver_seed"] == 9201
    assert export["iteration_budget"] == 2
    assert export["solver_progress"]["iterations"] == 2
    assert export["chance_semantics"] == "uniform_legal_river_per_compatible_hand_pair"
    assert len(export["ranges"]) == 2
    assert len(export["rows"]) == 4

    rows_by_key = {row["infoset_key"]: row for row in export["rows"]}
    assert set(rows_by_key) == {0, 1, 2, 3}
    for key, row in rows_by_key.items():
        assert row["actor"] == key >> 1
        assert row["facing_bet"] is bool(key & 1)
        assert row["ordered_actions"] == (["fold", "call"] if key & 1 else ["check", "bet"])
        assert len(row["combo_policy_rows"]) == len(export["ranges"][row["actor"]]["combos"])
        for combo_row in row["combo_policy_rows"]:
            probabilities = combo_row["action_probabilities"]
            assert len(probabilities) == 2
            assert all(0.0 <= probability <= 1.0 for probability in probabilities)
            assert sum(probabilities) == pytest.approx(1.0, abs=1e-10)


def test_turn_policy_export_rejects_river_board(tmp_path: Path):
    completed = subprocess.run(
        [LANE, "--board", "Ks9d4c2hTs", "--turn-policy-export", str(tmp_path / "x.json")],
        check=False,
        capture_output=True,
        text=True,
    )
    assert completed.returncode == 2
    assert "requires a four-card turn board" in completed.stderr


def test_checked_in_native_turn_export_matches_provenance_manifest():
    root = Path(__file__).resolve().parents[1]
    manifest_path = root / "research/strategy_generalization/results/native-turn-average-policy-demo-v1.manifest.json"
    manifest = json.loads(manifest_path.read_text())
    artifact_path = root / manifest["export"]
    assert hashlib.sha256(artifact_path.read_bytes()).hexdigest() == manifest["export_sha256"]
    export = json.loads(artifact_path.read_text())
    assert export["schema"] == "pe-plo4-turn-average-policy-rows/v1"
    assert export["solver_progress"] == manifest["solver_progress"]
    assert len(export["rows"]) == manifest["policy_rows"]
