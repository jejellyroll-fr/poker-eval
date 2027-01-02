from dataclasses import replace
import unittest

from research.runout_strategy_reports.paired import DecisionKey, Evidence, Study, paired_report


class PairedReportTests(unittest.TestCase):
    def setUp(self):
        prefix = ((0, "check"), (1, "check")) * 2 + ((0, "check"), (1, "bet:pot"))
        self.a = DecisionKey(prefix, 0, (0, 1, 2, 3, 4), ("fold", "call", "raise:pot"))
        self.b = replace(self.a, board=(0, 1, 2, 3, 5))
        self.x = Evidence(self.a, .2, .5, 1, (.4, .6, 0), (0, 1, 2), "enforced")
        self.y = Evidence(self.b, .8, .5, 1, (.9, .1, 0), (0, 2, 3), "enforced")
        self.base = Study("tree", "base", "plo4-high-hu", "bb", "own-reach", (self.x, self.y))
        self.scenario = replace(self.base, generation="scenario")

    def test_exposure_weights_and_independent_root_values(self):
        report = paired_report(self.base, self.scenario, [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .8)
        self.assertIsNone(report["scenario"]["root_ev"])
        self.assertAlmostEqual(report["scenario"]["enforced_lock_exposure"], .5)
        equal = (replace(self.x, chance=.5), replace(self.y, chance=.5))
        study = replace(self.base, rows=equal, root_ev=12., root_ev_source="independent solve")
        report = paired_report(study, study, [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .65)
        self.assertEqual(report["scenario"]["root_ev"], 12.)

    def test_composition_zero_exposure_and_selection(self):
        sibling = replace(self.a, board=(0, 1, 2, 3, 6))
        reverse = replace(self.a, board=(0, 1, 2, 4, 3))
        rows = (replace(self.x, reach=0), replace(self.y, reach=1, lock="excluded", reason="blocked"),
                replace(self.x, key=sibling), replace(self.x, key=reverse))
        report = paired_report(self.base, replace(self.scenario, rows=rows), [self.a, self.b])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .9)
        self.assertEqual(report["scenario"]["enforced_lock_exposure"], 0)
        self.assertAlmostEqual(report["scenario"]["excluded_lock_exposure"], .8)
        self.assertEqual(len(report["scenario"]["excluded_locks"]), 3)
        self.assertEqual(report["missing_pairs"], [])

    def test_missing_and_incompatible_evidence(self):
        missing = replace(self.scenario, rows=(replace(self.x, frequencies=None, ev=None),))
        report = paired_report(self.base, missing, [self.a, self.b])
        self.assertEqual(report["missing_pairs"], [self.b])
        self.assertIsNone(report["scenario"]["frequencies"])
        self.assertIsNone(report["scenario"]["conditional_action_ev"])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, utility="chips"), [self.a])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, rows=(replace(self.x, chance=.3),)), [self.a])
        with self.assertRaises(ValueError):
            paired_report(self.base, replace(self.scenario, rows=(self.x, replace(self.x, reach=.1))), [self.a])
        with self.assertRaises(ValueError):
            replace(self.base, root_ev=1.)

    def test_rare_board_chance_cannot_match_zero_or_different_mass(self):
        tiny = replace(self.x, chance=1e-20)
        base = replace(self.base, rows=(tiny,))
        for chance in (0., 2e-20):
            with self.subTest(chance=chance):
                scenario = replace(self.scenario, rows=(replace(tiny, chance=chance),))
                with self.assertRaisesRegex(ValueError, "chance weights differ"):
                    paired_report(base, scenario, [self.a])
        close = replace(self.scenario, rows=(replace(tiny, chance=1e-20 * (1 + 1e-11)),))
        paired_report(base, close, [self.a])

    def test_tiny_exposure_and_conditional_values(self):
        tiny = replace(self.x, chance=1e-300, reach=1, frequencies=(1e-30, 1, 0),
                       ev=(1e200, -1e200, 0))
        study = replace(self.base, rows=(tiny,))
        result = paired_report(study, study, [self.a], reference="baseline")
        for summary in (result["baseline"], result["scenario"]):
            self.assertEqual(summary["frequencies"], (1e-30, 1, 0))
            self.assertEqual(summary["conditional_action_ev"], (1e200, -1e200, 0))
        self.assertEqual(result["common_reference"]["baseline"]["frequencies"], (1e-30, 1, 0))
        invalid = replace(tiny, reach=1e-100)
        study = replace(study, rows=(invalid,))
        with self.assertRaisesRegex(ValueError, "underflow"):
            paired_report(study, study, [self.a])

    def test_order_and_retries(self):
        shuffled = replace(self.scenario, rows=(self.y, self.x, self.y))
        self.assertEqual(paired_report(self.base, self.scenario, [self.a, self.b]),
                         paired_report(self.base, shuffled, [self.b, self.a]))

    def test_policy_coverage_and_missing_ev_are_not_certified(self):
        rows = (replace(self.x, sampled=False), replace(self.y, sampled=True, ev=None))
        scenario = replace(self.scenario, rows=rows)
        report = paired_report(self.base, scenario, [self.a, self.b])
        summary = report["scenario"]
        self.assertFalse(report["certified"])
        self.assertAlmostEqual(summary["policy_coverage_exposure"]["exhaustive"], .1)
        self.assertAlmostEqual(summary["policy_coverage_exposure"]["sampled"], .4)
        self.assertIn("sampled_policy_coverage", summary["warnings"])
        self.assertIn("missing_ev", summary["warnings"])
        self.assertIsNone(summary["conditional_action_ev"])
        missing = replace(self.y, frequencies=None, ev=None)
        summary = paired_report(self.base, replace(scenario, rows=(rows[0], missing)),
                                [self.a, self.b])["scenario"]
        self.assertAlmostEqual(summary["policy_coverage_exposure"]["missing_policy"], .4)
        self.assertIn("missing_policy", summary["warnings"])
        self.assertAlmostEqual(summary["frequencies"][0], .4)
        with self.assertRaisesRegex(ValueError, "coverage"):
            replace(self.x, sampled=1)

    def test_zero_exposure_does_not_warn_about_missing_ev(self):
        rows = (replace(self.x, sampled=False), replace(self.y, reach=0, ev=None, sampled=True))
        summary = paired_report(self.base, replace(self.scenario, rows=rows),
                                [self.a, self.b])["scenario"]
        self.assertNotIn("missing_ev", summary["warnings"])
        self.assertNotIn("sampled_policy_coverage", summary["warnings"])
        self.assertIsNotNone(summary["conditional_action_ev"])

    def test_common_reference_separates_policy_from_composition(self):
        scenario = replace(self.scenario, rows=(replace(self.x, reach=1),
                                                replace(self.y, reach=.25)))
        report = paired_report(self.base, scenario, [self.a, self.b], reference="baseline")
        common = report["common_reference"]
        self.assertTrue(common["complete"])
        self.assertAlmostEqual(report["scenario"]["frequencies"][0], .65)
        self.assertAlmostEqual(common["baseline"]["frequencies"][0], .8)
        self.assertEqual(common["baseline"], common["scenario"])
        alternate = paired_report(self.base, scenario, [self.b, self.a], reference="scenario")
        self.assertAlmostEqual(alternate["common_reference"]["baseline"]["frequencies"][0], .65)
        self.assertIsNone(paired_report(self.base, scenario, [self.a])["common_reference"])

    def test_common_reference_missing_and_zero_evidence(self):
        scenario = replace(self.scenario, rows=(replace(self.x, frequencies=None, ev=None), self.y))
        common = paired_report(self.base, scenario, [self.a, self.b], reference="baseline")["common_reference"]
        self.assertFalse(common["complete"])
        self.assertAlmostEqual(common["reference_exposure"], .5)
        self.assertAlmostEqual(common["matched_exposure"], .4)
        self.assertAlmostEqual(common["baseline"]["frequencies"][0], .9)
        empty = replace(self.base, rows=(replace(self.x, reach=0),))
        common = paired_report(empty, empty, [self.a, self.b], reference="baseline")["common_reference"]
        self.assertFalse(common["complete"])
        self.assertIsNone(common["baseline"]["frequencies"])
        with self.assertRaises(ValueError):
            paired_report(self.base, self.scenario, [self.a], reference="unknown")
        with self.assertRaises(ValueError):
            paired_report(replace(self.base, rows=(replace(self.x, chance=0),)),
                          replace(self.scenario, rows=(replace(self.x, chance=1e-20),)), [self.a])


if __name__ == "__main__":
    unittest.main()
