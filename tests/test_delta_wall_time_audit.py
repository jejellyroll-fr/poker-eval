"""Regression tests for the certified paired wall-time audit."""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "benchmarks/solver"))
from audit_delta_wall_time import audit, main


class WallTimeAuditTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = (ROOT / "benchmarks/baseline/pe_plo4_delta_time_to_target_certified_v2.json").read_bytes()
        cls.campaign = json.loads(cls.raw)

    def test_archived_report_is_reproducible(self):
        result = audit(self.campaign)
        result["campaign_sha256"] = hashlib.sha256(self.raw).hexdigest()
        stored = json.loads((ROOT / "benchmarks/baseline/pe_plo4_delta_wall_time_audit_v2.json").read_text())
        self.assertEqual(result, stored)
        self.assertEqual(len(result["targets"]), 18)
        self.assertFalse(any(row["process_gate_passed"] for row in result["targets"]))

    def test_cli_creates_parent_and_preserves_existing_output(self):
        campaign = ROOT / "benchmarks/baseline/pe_plo4_delta_time_to_target_certified_v2.json"
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "new" / "audit.json"
            with patch.object(sys, "argv", ["audit", str(campaign), "--output", str(output)]):
                main()
                original = output.read_bytes()
                self.assertEqual(json.loads(original)["campaign_sha256"], hashlib.sha256(self.raw).hexdigest())
                with self.assertRaises(FileExistsError):
                    main()
                self.assertEqual(output.read_bytes(), original)

    def test_rejects_tampered_hits_and_uncertified_quality(self):
        for change in ("hit", "certificate", "quality", "timing"):
            campaign = copy.deepcopy(self.campaign)
            case = campaign["cases"][0]
            if change == "hit":
                case["targets"][0]["exact"]["hits"][0] = None
            elif change == "certificate":
                case["targets"][0]["certified"] = False
            elif change == "quality":
                case["samples"][0]["exact"][0]["solver_exploitability_mbb_per_game"] = float("nan")
            else:
                case["samples"][0]["delta"][0]["process_seconds"] = 0
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit(campaign)

    def test_censored_pairs_cannot_pass_gate(self):
        campaign = copy.deepcopy(self.campaign)
        case = campaign["cases"][0]
        target = case["targets"][0]
        target["target_mbb_per_game"] = 1e-100
        for lane in ("exact", "delta"):
            target[lane]["hits"] = [None] * campaign["repeats"]
            target[lane]["reached"] = 0
        row = audit(campaign)["targets"][0]
        self.assertEqual(row["censored_pairs"], campaign["repeats"])
        self.assertIsNone(row["paired_speedups"]["process"])
        self.assertFalse(row["process_gate_passed"])

    def test_invalid_timing_schedule_and_flags_are_rejected(self):
        for change in ("timing", "iteration", "flag"):
            campaign = copy.deepcopy(self.campaign)
            if change == "timing":
                campaign["cases"][0]["samples"][0]["exact"][0]["solve_seconds"] = 1e6
            elif change == "iteration":
                campaign["checkpoints"][0] = 0
            else:
                campaign["cases"][0]["targets"][0]["certified"] = "false"
            with self.subTest(change=change), self.assertRaises(ValueError):
                audit(campaign)

    def test_zero_quality_and_br_time_are_valid(self):
        campaign = copy.deepcopy(self.campaign)
        case = campaign["cases"][0]
        for lane in ("exact", "delta"):
            run = case["samples"][0][lane][0]
            run["exploitability_mbb_per_game"] = 0
            run["solver_exploitability_mbb_per_game"] = 0
            run["best_response_seconds"] = 0
            for target in case["targets"]:
                target[lane]["hits"][0] = run
        self.assertEqual(len(audit(campaign)["targets"]), 18)
