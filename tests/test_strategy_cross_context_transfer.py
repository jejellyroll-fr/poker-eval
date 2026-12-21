#!/usr/bin/env python3
"""Exercise explicit action-mapped held-out context transfer for #555."""

from __future__ import annotations

import copy
import hashlib
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from fractions import Fraction
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from candidate_replay import CandidateError, UnsupportedTransferError
from cross_context_transfer import (
    REPORT_SCHEMA,
    TransferError,
    canonical_action_mapping_hash,
    evaluate_cross_context_fixture,
    evaluate_heldout_transfer,
    main,
    validate_transfer_manifest,
)

FIXTURE = ROOT / "research/strategy_generalization/fixtures/cross-context-transfer-v1.json"


def independent_mapping_hash(mapping: dict[str, int]) -> str:
    payload = json.dumps(mapping, sort_keys=True, separators=(",", ":"))
    return "sha256:" + hashlib.sha256(payload.encode("utf-8")).hexdigest()


def independent_metrics(rows: list[dict], *, legal_actions: list[int],
                        mapping: dict[int, int] | None) -> tuple[Fraction, Fraction, Fraction, Fraction]:
    total = covered = Fraction(0)
    regret = delta = tv = Fraction(0)
    for row in rows:
        weight = Fraction(str(row["reach_weight"]))
        total += weight
        score = row["features"]["made_hand_score"]
        if score >= 5:
            action = 0
        elif score <= 1:
            action = 1
        else:
            continue
        if mapping is not None:
            action = mapping[action]
        ev = {int(key): Fraction(str(value))
              for key, value in row["conditional_action_ev"].items()}
        source = {int(key): Fraction(str(value))
                  for key, value in row["source_probabilities"].items()}
        candidate_ev = ev[action]
        source_ev = sum(source[index] * ev[index] for index in legal_actions)
        best_ev = max(ev[index] for index in legal_actions)
        covered += weight
        regret += weight * (best_ev - candidate_ev)
        delta += weight * (candidate_ev - source_ev)
        tv += weight * (1 - source[action])
    return covered / total, regret / covered, delta / covered, tv / covered


class CrossContextTransferTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def report(self, fixture: dict | None = None) -> dict:
        return evaluate_cross_context_fixture(
            self.fixture if fixture is None else fixture
        )

    def transfer(self, fixture: dict | None = None) -> dict:
        source = self.fixture if fixture is None else fixture
        return evaluate_heldout_transfer(
            source["candidate"], source["transfer"], source["target_rows"],
            allowed_features=set(source["allowed_features"]))

    def test_fixture_mapping_hash_is_independently_bound(self) -> None:
        mapping = self.fixture["transfer"]["action_mapping"]
        self.assertEqual(self.fixture["transfer"]["action_mapping_hash"],
                         independent_mapping_hash(mapping))
        self.assertEqual(canonical_action_mapping_hash(mapping),
                         independent_mapping_hash(mapping))

    def test_in_domain_and_heldout_metrics_match_independent_oracle(self) -> None:
        report = self.report()
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["contexts"]["changed_families"],
                         ["board_family", "range_family", "tree_family"])
        source_cov, source_regret, source_delta, source_tv = independent_metrics(
            self.fixture["source_rows"],
            legal_actions=[0, 1],
            mapping=None,
        )
        target_cov, target_regret, target_delta, target_tv = independent_metrics(
            self.fixture["target_rows"],
            legal_actions=[0, 1, 2],
            mapping={0: 2, 1: 0},
        )
        self.assertEqual((source_cov, source_regret, source_delta, source_tv),
                         (Fraction(3, 4), Fraction(0), Fraction(5, 2), Fraction(5, 12)))
        self.assertEqual((target_cov, target_regret, target_delta, target_tv),
                         (Fraction(5, 6), Fraction(8, 5), Fraction(-11, 25), Fraction(14, 25)))
        domain = report["in_domain"]
        heldout = report["held_out_context"]
        self.assertAlmostEqual(domain["coverage"], float(source_cov), places=12)
        self.assertAlmostEqual(domain["mean_local_regret_when_covered"], float(source_regret), places=12)
        self.assertAlmostEqual(domain["signed_ev_delta_vs_source_when_covered"],
                               float(source_delta), places=12)
        self.assertAlmostEqual(domain["mean_total_variation_vs_source_when_covered"],
                               float(source_tv), places=12)
        self.assertAlmostEqual(heldout["coverage"], float(target_cov), places=12)
        self.assertAlmostEqual(heldout["mean_local_regret_when_covered"],
                               float(target_regret), places=12)
        self.assertAlmostEqual(heldout["signed_ev_delta_vs_source_when_covered"],
                               float(target_delta), places=12)
        self.assertAlmostEqual(heldout["mean_total_variation_vs_source_when_covered"],
                               float(target_tv), places=12)
        self.assertAlmostEqual(heldout["mean_transfer_loss_vs_target_baseline_when_covered"],
                               float(-target_delta), places=12)
        degradation = report["degradation"]
        self.assertAlmostEqual(degradation["local_regret_heldout_minus_in_domain"],
                               float(target_regret - source_regret), places=12)
        self.assertAlmostEqual(degradation["coverage_heldout_minus_in_domain"],
                               float(target_cov - source_cov), places=12)
        self.assertAlmostEqual(degradation["signed_ev_delta_heldout_minus_in_domain"],
                               float(target_delta - source_delta), places=12)
        self.assertAlmostEqual(degradation["mean_total_variation_heldout_minus_in_domain"],
                               float(target_tv - source_tv), places=12)

    def test_claims_are_hashed_and_recomputed_on_target_context(self) -> None:
        report = self.report()
        domain = report["in_domain"]
        heldout = report["held_out_context"]
        self.assertEqual(domain["false_claims"], [])
        self.assertEqual(domain["unsupported_claims"], ["nash_conv"])
        self.assertEqual(heldout["false_claims"],
                         ["coverage", "mean_local_regret_when_covered"])
        self.assertEqual(heldout["unsupported_claims"], ["nash_conv"])
        self.assertFalse(domain["claims_verified"])
        self.assertFalse(heldout["claims_verified"])
        self.assertFalse(domain["numerical_claims_trusted"])
        self.assertFalse(heldout["numerical_claims_trusted"])
        self.assertEqual(domain["certificate"], "none")
        self.assertEqual(heldout["independent_best_response"], "unsupported")
        self.assertNotEqual(heldout["source_claims_sha256"], "9.0")

    def test_manifest_requires_mapping_for_every_source_action(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        del malformed["transfer"]["action_mapping"]["1"]
        with self.assertRaisesRegex(TransferError, "map every source legal action"):
            self.transfer(malformed)

    def test_manifest_rejects_illegal_target_action(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["transfer"]["action_mapping"]["0"] = 3
        malformed["transfer"]["action_mapping_hash"] = canonical_action_mapping_hash(
            malformed["transfer"]["action_mapping"])
        with self.assertRaisesRegex(TransferError, "illegal target action"):
            self.transfer(malformed)

    def test_manifest_rejects_mapping_hash_mismatch(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["transfer"]["action_mapping_hash"] = "sha256:" + "0" * 64
        with self.assertRaisesRegex(TransferError, "action_mapping_hash"):
            self.transfer(malformed)

    def test_manifest_rejects_identical_source_and_target_context(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["transfer"]["target"]["context_sha256"] = (
            malformed["transfer"]["source"]["context_sha256"])
        with self.assertRaisesRegex(TransferError, "distinct source and target contexts"):
            validate_transfer_manifest(malformed["transfer"])

    def test_manifest_rejects_incompatible_game_actor_or_street(self) -> None:
        for field, value in (("variant_id", 5), ("street", "turn"),
                             ("acting_seat", 0), ("seat_count", 6)):
            with self.subTest(field=field):
                malformed = copy.deepcopy(self.fixture)
                malformed["transfer"]["target"][field] = value
                with self.assertRaisesRegex(UnsupportedTransferError, field):
                    validate_transfer_manifest(malformed["transfer"])

    def test_manifest_requires_a_changed_context_family(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        for field in ("board_family", "range_family", "tree_family"):
            malformed["transfer"]["target"][field] = malformed["transfer"]["source"][field]
        with self.assertRaisesRegex(TransferError, "change at least one declared context family"):
            validate_transfer_manifest(malformed["transfer"])

    def test_manifest_rejects_unknown_fields(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["transfer"]["unexpected"] = True
        with self.assertRaisesRegex(TransferError, "missing or unsupported fields"):
            validate_transfer_manifest(malformed["transfer"])

    def test_many_to_one_mapping_is_allowed_when_hash_bound(self) -> None:
        changed = copy.deepcopy(self.fixture)
        changed["transfer"]["action_mapping"] = {"0": 0, "1": 0}
        changed["transfer"]["action_mapping_hash"] = canonical_action_mapping_hash(
            changed["transfer"]["action_mapping"])
        report = self.transfer(changed)
        self.assertEqual(report["action_mapping"], {"0": 0, "1": 0})
        self.assertEqual(report["target_legal_actions"], [0, 1, 2])

    def test_target_row_uses_declared_target_context(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["target_rows"][0]["context_sha256"] = malformed["source_rows"][0]["context_sha256"]
        with self.assertRaisesRegex(UnsupportedTransferError, "target row context"):
            self.transfer(malformed)

    def test_target_row_action_support_must_match_target(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["target_rows"][0]["legal_actions"] = [0, 1]
        with self.assertRaisesRegex(TransferError, "legal action support"):
            self.transfer(malformed)

    def test_target_rows_cannot_abstain_on_all_positive_reach(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        for row in malformed["target_rows"]:
            row["features"]["made_hand_score"] = 3
        with self.assertRaisesRegex(TransferError, "abstained on all positive-reach"):
            self.transfer(malformed)

    def test_target_rows_reject_missing_feature_used_by_rule(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        del malformed["target_rows"][0]["features"]["made_hand_score"]
        with self.assertRaisesRegex(CandidateError, "missing finite feature"):
            self.transfer(malformed)

    def test_fixture_requires_deterministic_serializable_report(self) -> None:
        first = self.report()
        second = self.report()
        self.assertEqual(first, second)
        json.dumps(first, sort_keys=True, allow_nan=False)
        self.assertEqual(first["held_out_context"]["baseline_definition"],
                         "row source_probabilities on the held-out target context")
        self.assertEqual(first["uncertainty"], "not_estimated_for_finite_fixture")

    def test_cli_writes_report_and_rejects_malformed_fixture(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "report.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([str(FIXTURE), "--output", str(output)])
            self.assertEqual(status, 0)
            written = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(written, json.loads(stdout.getvalue()))
            malformed_path = Path(directory) / "malformed.json"
            malformed = copy.deepcopy(self.fixture)
            malformed["transfer"]["action_mapping_hash"] = "sha256:" + "0" * 64
            malformed_path.write_text(json.dumps(malformed), encoding="utf-8")
            stderr = io.StringIO()
            with redirect_stderr(stderr):
                status = main([str(malformed_path)])
            self.assertEqual(status, 2)
            self.assertRegex(stderr.getvalue(), "action_mapping_hash")


if __name__ == "__main__":
    unittest.main()
