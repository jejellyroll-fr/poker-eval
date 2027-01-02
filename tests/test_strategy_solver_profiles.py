#!/usr/bin/env python3
"""Exercise solver-resolved PLO4 profiles on a multi-size raise tree (#555)."""

from __future__ import annotations

import copy
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "research/strategy_generalization"))
from solver_profiles import (
    LEGACY_TREE_FAMILY,
    REPORT_SCHEMA,
    SolverProfileError,
    canonical_profile_hash,
    evaluate_solver_profiles,
    main,
    simplify_profile_argmax,
    summarize_profiles,
    validate_fixture,
)

FIXTURE = ROOT / "research/strategy_generalization/fixtures/solver-plo4-profiles-v1.json"
LANE_A = os.environ.get("PE_PLO4_LANE_A")
CERTIFY = os.environ.get("PE_PLO4_CERTIFY")


def tiny_profile() -> dict:
    return {
        "schema": "pe-plo4-frozen-strategy/v1",
        "game": "plo4_river_tree",
        "tree_hash": "sha256:" + "1" * 64,
        "range_hashes": ["sha256:" + "2" * 64, "sha256:" + "3" * 64],
        "board": ["2c", "6c", "3d", "4h", "5s"],
        "combo_width": 1,
        "averaging": "average_policy",
        "quantization": "float64",
        "strategy_hash": "sha256:" + "0" * 64,
        "decisions": [
            {
                "node": 0,
                "path": "r",
                "player": 0,
                "action_ids": ["check", "bet"],
                "probabilities": [[0.25], [0.75]],
            },
            {
                "node": 3,
                "path": "r/check/bet",
                "player": 1,
                "action_ids": ["fold", "call", "raise:1"],
                "probabilities": [[0.5], [0.25], [0.25]],
            },
        ],
    }


class SolverProfileValidationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_fixture_declares_two_distinct_multi_size_raise_profiles(self) -> None:
        parsed = validate_fixture(self.fixture)
        self.assertEqual(parsed["tree_family"], "plo4-river-multi-size-raise-v1")
        self.assertNotEqual(parsed["tree_family"], LEGACY_TREE_FAMILY)
        self.assertEqual(len(parsed["profiles"]), 2)
        self.assertEqual(len({p["board"] for p in parsed["profiles"]}), 2)
        self.assertEqual(len({(p["range0"], p["range1"]) for p in parsed["profiles"]}), 2)
        for profile in parsed["profiles"]:
            self.assertGreaterEqual(len(profile["bet_fractions"]), 2)
            self.assertGreaterEqual(len(profile["raise_fractions"]), 1)

    def test_training_priors_are_explicit_and_validated(self) -> None:
        fresh = copy.deepcopy(self.fixture)
        fresh.pop("training_priors", None)
        self.assertEqual(validate_fixture(fresh)["training_priors"], "weighted")
        fresh["training_priors"] = "legacy-unweighted"
        self.assertEqual(validate_fixture(fresh)["profiles"][0]["training_priors"], "legacy-unweighted")
        fresh["training_priors"] = "unknown"
        with self.assertRaisesRegex(SolverProfileError, "training_priors"):
            validate_fixture(fresh)

    def test_fixture_rejects_legacy_tree_family(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["tree_family"] = LEGACY_TREE_FAMILY
        with self.assertRaisesRegex(SolverProfileError, "must differ from legacy"):
            validate_fixture(malformed)

    def test_fixture_requires_at_least_two_profiles(self) -> None:
        malformed = copy.deepcopy(self.fixture)
        malformed["profiles"] = malformed["profiles"][:1]
        with self.assertRaisesRegex(SolverProfileError, "at least two"):
            validate_fixture(malformed)

    def test_fixture_rejects_duplicate_profile_board_or_range_identity(self) -> None:
        for field, values, pattern in (
            ("profile_id", ["plo4-solver-multi-size-0"], "profile_id"),
            ("board", ["Ks9d4c2hTs"], "boards must be distinct"),
            ("ranges", [
                "AsAhKdQd:2,AsKhQcJc:0.5,QcQdJcJd:0,KcKd7h6h:1.5",
                "AhAcQdJd:1,KhQhJhTh:2,AcAd7c6c:1,9s9h8s7s:1",
            ], "range pairs"),
        ):
            with self.subTest(field=field):
                malformed = copy.deepcopy(self.fixture)
                if field == "ranges":
                    malformed["profiles"][1]["range0"] = values[0]
                    malformed["profiles"][1]["range1"] = values[1]
                else:
                    malformed["profiles"][1][field] = values[0]
                with self.assertRaisesRegex(SolverProfileError, pattern):
                    validate_fixture(malformed)

    def test_fixture_rejects_invalid_shape_and_values(self) -> None:
        cases = [
            ("schema", "bad-schema", "schema"),
            ("unknown", True, "unsupported fields"),
        ]
        for field, value, pattern in cases:
            with self.subTest(root_field=field):
                malformed = copy.deepcopy(self.fixture)
                malformed[field] = value
                with self.assertRaisesRegex(SolverProfileError, pattern):
                    validate_fixture(malformed)
        profiles = [
            ("iterations", 0, "positive integer"),
            ("bet_fractions", [1.0], "two to four"),
            ("raise_fractions", [], "one to four"),
            ("stack", 0, "positive"),
            ("board", "KsKs4c2hTs", "distinct cards"),
        ]
        for field, value, pattern in profiles:
            with self.subTest(profile_field=field):
                malformed = copy.deepcopy(self.fixture)
                malformed["profiles"][0][field] = value
                with self.assertRaisesRegex(SolverProfileError, pattern):
                    validate_fixture(malformed)

    def test_canonical_profile_hash_is_content_addressed(self) -> None:
        profile = tiny_profile()
        profile["board"] = sorted(profile["board"], key=lambda card: (
            "23456789TJQKA".index(card[0]) + 13 * "cdhs".index(card[1])
        ))
        first = canonical_profile_hash(profile)
        self.assertRegex(first, r"^sha256:[0-9a-f]{64}$")
        reordered = copy.deepcopy(profile)
        reordered["decisions"] = list(reversed(reordered["decisions"]))
        self.assertEqual(canonical_profile_hash(reordered), first)
        changed = copy.deepcopy(profile)
        changed["decisions"][0]["probabilities"][0][0] = 0.26
        changed["decisions"][0]["probabilities"][1][0] = 0.74
        self.assertNotEqual(canonical_profile_hash(changed), first)

    def test_argmax_simplification_uses_lowest_action_on_tie(self) -> None:
        profile = tiny_profile()
        simplified, mixed = simplify_profile_argmax(profile)
        self.assertEqual(mixed, 2)
        self.assertEqual(simplified["decisions"][0]["probabilities"],
                         [[0.0], [1.0]])
        self.assertEqual(simplified["decisions"][1]["probabilities"],
                         [[1.0], [0.0], [0.0]])
        self.assertEqual(simplified["strategy_hash"],
                         canonical_profile_hash(simplified))
        self.assertNotEqual(simplified["strategy_hash"], profile["strategy_hash"])
        self.assertEqual(profile["decisions"][0]["probabilities"],
                         [[0.25], [0.75]])

    def test_summary_reports_descriptive_dispersion_and_directions(self) -> None:
        def entry(source: float, simplified: float) -> dict:
            delta = simplified - source
            return {
                "board": f"board-{source}",
                "context": {"tree_hash": f"tree-{source}",
                            "range_hashes": [f"r0-{source}", f"r1-{source}"]},
                "source_profile": {"certificate": {
                    "nashconv_chips": source, "verdict": "certified",
                    "converged": True}},
                "simplified_profile": {"certificate": {
                    "nashconv_chips": simplified, "verdict": "certified",
                    "converged": True}},
                "paired_delta_simplified_minus_source": {
                    "nash_conv_chips": delta,
                },
                "solve_certificate_nash_conv_abs_diff_chips": 0.0,
            }

        summary = summarize_profiles([
            entry(1.0, 2.0), entry(2.0, 1.0), entry(3.0, 3.0),
        ])
        self.assertEqual(summary["profile_count"], 3)
        self.assertEqual(summary["source_nash_conv_chips"],
                         {"minimum": 1.0, "maximum": 3.0, "mean": 2.0})
        self.assertEqual(summary["simplified_nash_conv_chips"],
                         {"minimum": 1.0, "maximum": 3.0, "mean": 2.0})
        self.assertEqual(summary["paired_delta_simplified_minus_source_nash_conv_chips"],
                         {"minimum": -1.0, "maximum": 1.0, "mean": 0.0})
        self.assertEqual(summary["profiles_where_simplified_is_worse"], 1)
        self.assertEqual(summary["profiles_where_simplified_is_better"], 1)
        self.assertEqual(summary["profiles_tied"], 1)
        self.assertTrue(summary["all_source_profiles_certified"])
        self.assertTrue(summary["all_simplified_profiles_certified"])
        with self.assertRaisesRegex(SolverProfileError, "at least two"):
            summarize_profiles([entry(1.0, 2.0)])


@unittest.skipUnless(
    LANE_A and CERTIFY and Path(LANE_A).is_file() and Path(CERTIFY).is_file(),
    "pe-plo4-lane-a and pe-plo4-certify paths are not configured",
)
class SolverProfileIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.fixture = json.loads(FIXTURE.read_text(encoding="utf-8"))
        cls.report = evaluate_solver_profiles(
            cls.fixture, Path(LANE_A), Path(CERTIFY)
        )

    def test_two_solver_profiles_are_exact_certified_on_raise_tree(self) -> None:
        report = self.report
        self.assertEqual(report["schema"], REPORT_SCHEMA)
        self.assertEqual(report["tree_family"], "plo4-river-multi-size-raise-v1")
        self.assertEqual(report["legacy_tree_family"], LEGACY_TREE_FAMILY)
        self.assertTrue(report["distinct_from_legacy_tree_family"])
        self.assertEqual(len(report["profiles"]), 2)
        for entry in report["profiles"]:
            tree = entry["tree"]
            self.assertEqual(tree["family"], report["tree_family"])
            self.assertTrue(tree["distinct_from_legacy_fold_call"])
            self.assertTrue(tree["pot_limit"])
            self.assertGreaterEqual(tree["max_actions"], 3)
            self.assertGreaterEqual(len(tree["bet_fractions"]), 2)
            self.assertGreaterEqual(len(tree["raise_fractions"]), 1)
            self.assertIn("raise", tree["action_kinds"])
            self.assertIn("bet", tree["action_kinds"])
            self.assertGreaterEqual(len(tree["bet_action_ids"]), 2)
            self.assertEqual(len(tree["bet_action_ids"]), 2)
            for side in ("source_profile", "simplified_profile"):
                certificate = entry[side]["certificate"]
                self.assertEqual(certificate["verdict"], "certified")
                self.assertTrue(certificate["converged"])
                self.assertEqual(certificate["tree_hash"], entry["context"]["tree_hash"])
                self.assertEqual(certificate["range_hashes"],
                                 entry["context"]["range_hashes"])
                self.assertAlmostEqual(certificate["exploitability_chips"],
                                       certificate["nashconv_chips"] * 0.5,
                                       places=9)
                self.assertAlmostEqual(sum(certificate["br_gap_chips"]),
                                       certificate["nashconv_chips"], places=9)
            delta = entry["paired_delta_simplified_minus_source"]["nash_conv_chips"]
            self.assertAlmostEqual(
                delta,
                entry["simplified_profile"]["certificate"]["nashconv_chips"] -
                entry["source_profile"]["certificate"]["nashconv_chips"],
                places=12,
            )
            expected_direction = "worse" if delta > 0 else ("better" if delta < 0 else "tied")
            self.assertEqual(
                entry["paired_delta_simplified_minus_source"]["direction"],
                expected_direction,
            )
            self.assertLessEqual(
                entry["solve_certificate_nash_conv_abs_diff_chips"], 1e-6
            )
        summary = report["summary"]
        self.assertEqual(summary["profile_count"], 2)
        self.assertEqual(summary["distinct_boards"], 2)
        self.assertEqual(summary["distinct_range_pairs"], 2)
        self.assertEqual(summary["distinct_contexts"], 2)
        self.assertTrue(summary["all_source_profiles_certified"])
        self.assertTrue(summary["all_simplified_profiles_certified"])
        self.assertEqual(summary["profiles_where_simplified_is_worse"] +
                         summary["profiles_where_simplified_is_better"] +
                         summary["profiles_tied"], 2)

    def test_cli_matches_direct_report(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / "solver-profiles.json"
            stdout = io.StringIO()
            with redirect_stdout(stdout):
                status = main([
                    str(FIXTURE), "--lane-a", LANE_A, "--certify", CERTIFY,
                    "--output", str(output),
                ])
            self.assertEqual(status, 0)
            self.assertEqual(json.loads(output.read_text(encoding="utf-8")),
                             self.report)
            self.assertEqual(json.loads(stdout.getvalue()), self.report)


if __name__ == "__main__":
    unittest.main()
